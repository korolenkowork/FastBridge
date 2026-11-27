import asyncio
import json

import pytest

pytest.importorskip("django")

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        DEBUG=False,
        SECRET_KEY="test",
        ALLOWED_HOSTS=["testserver"],
        ROOT_URLCONF="django_project",
        INSTALLED_APPS=["django.contrib.contenttypes", "django.contrib.auth", "fastbridge.django"],
        MIDDLEWARE=[
            "django.middleware.common.CommonMiddleware",
            "django.middleware.csrf.CsrfViewMiddleware",
        ],
        DATABASES={},
    )
    django.setup()

from django.test import AsyncClient, Client, override_settings


def rpc(client, method, params=None, **kw):
    r = client.post(
        "/mcp",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}),
        content_type="application/json",
        **kw,
    )
    return r.json()


def by_name(manual, name):
    return next(t for t in manual["tools"] if t["name"] == name)


def test_level0_only_installed_apps_inserts_middleware():
    assert settings.MIDDLEWARE[0] == "fastbridge.django.middleware.BridgeMiddleware"


def test_utcp_manual_walks_url_patterns():
    m = Client().get("/utcp").json()
    names = {t["name"] for t in m["tools"]}
    # admin namespace, @hidden view and the bridge's own routes are excluded
    # things_post is MCP-only: UTCP would call it directly and Django's CSRF check would reject it
    assert names == {"get_item", "things_get", "legacy", "secret", "page", "marked", "marked_cbv", "ping"}
    t = by_name(m, "get_item")
    assert t["description"] == "Fetch an item."
    assert t["inputs"]["properties"] == {"pk": {"type": "integer"}}  # no free-form query in UTCP
    assert t["tool_call_template"]["url"] == "http://testserver/items/{pk}/"
    assert by_name(m, "ping")["tool_call_template"]["url"] == "http://testserver/api/v{ver}/ping/"  # nested include
    assert by_name(m, "ping")["inputs"]["properties"]["ver"] == {"type": "integer"}
    assert by_name(m, "legacy")["tool_call_template"]["url"] == "http://testserver/legacy/{slug}/"  # re_path
    assert by_name(m, "things_get")["description"] == "List things."  # not Django's inherited View docstring


def test_mcp_list_exposes_free_query_and_body():
    tools = {t["name"]: t for t in rpc(Client(), "tools/list")["result"]["tools"]}
    assert "query" in tools["get_item"]["inputSchema"]["properties"]
    assert "body" in tools["things_post"]["inputSchema"]["properties"]
    assert "body" not in tools["things_get"]["inputSchema"]["properties"]


def test_call_function_view_with_path_and_query():
    r = rpc(Client(), "tools/call", {"name": "get_item", "arguments": {"pk": 5, "query": {"q": "hi"}}})["result"]
    assert r["isError"] is False and r["structuredContent"] == {"pk": 5, "q": "hi"}


def test_call_post_cbv_bypasses_csrf_and_sends_json_body():
    r = rpc(Client(), "tools/call", {"name": "things_post", "arguments": {"body": {"a": 1}}})["result"]
    assert r["isError"] is False and r["structuredContent"] == {"created": {"a": 1}}


def test_call_re_path_and_html_view():
    c = Client()
    assert rpc(c, "tools/call", {"name": "legacy", "arguments": {"slug": "a-b"}})["result"]["structuredContent"] == {
        "slug": "a-b"
    }
    page = rpc(c, "tools/call", {"name": "page"})["result"]
    assert page["content"][0]["text"] == "<h1>hi</h1>" and "structuredContent" not in page


def test_auth_header_is_forwarded_through_the_chain():
    c = Client()
    assert rpc(c, "tools/call", {"name": "secret"})["result"]["isError"] is True
    ok = rpc(c, "tools/call", {"name": "secret"}, headers={"Authorization": "Bearer ok"})["result"]
    assert ok["structuredContent"] == {"secret": 42}


def test_non_bridge_requests_pass_through():
    assert Client().get("/items/9/").json() == {"pk": 9, "q": None}


def test_protocol_errors_and_guards():
    c = Client()
    assert rpc(c, "tools/call", {"name": "nope"})["error"]["code"] == -32602
    assert c.post("/mcp", data="{}", content_type="text/plain").status_code == 415  # CSRF-safety guard
    assert c.post("/mcp", data="{bad", content_type="application/json").status_code == 400
    assert c.get("/mcp").status_code == 405
    assert (
        c.post(
            "/mcp",
            data=json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            content_type="application/json",
        ).status_code
        == 202
    )


@override_settings(FASTBRIDGE={"mode": "opt-in"})
def test_opt_in_mode():
    names = {t["name"] for t in Client().get("/utcp").json()["tools"]}
    assert names == {"marked", "marked_cbv"}  # @tool works on a function and on a class


def test_works_under_async_handler():
    async def go():
        c = AsyncClient()
        r = await c.post(
            "/mcp",
            data=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "get_item", "arguments": {"pk": 2}},
                }
            ),
            content_type="application/json",
        )
        return r.json()["result"]["structuredContent"]

    assert asyncio.run(go()) == {"pk": 2, "q": None}
