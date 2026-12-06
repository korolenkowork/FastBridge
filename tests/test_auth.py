"""Authentication of /mcp and /utcp: TokenAuth, custom Auth classes, per-caller tools."""

import json

import pytest

from fastbridge import Auth, AuthError, Token, TokenAuth
from fastbridge.auth import AuthRequest

pytest.importorskip("fastapi")

from fastapi import FastAPI, Header
from starlette.testclient import TestClient

from fastbridge.fastapi import bridge


def make_app(**kw):
    app = FastAPI()

    @app.get("/items")
    def list_items():
        return [1, 2]

    @app.delete("/items/{item_id}")
    def delete_item(item_id: int):
        return {"deleted": item_id}

    @app.get("/whoami")
    def whoami(authorization: str | None = Header(None), x_user: str | None = Header(None)):
        return {"authorization": authorization, "x_user": x_user}

    return bridge(app, **kw)


def rpc(c, method, params=None, token=None, **kw):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return c.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=headers, **kw
    )


def listed(c, token=None):
    return {t["name"] for t in rpc(c, "tools/list", token=token).json()["result"]["tools"]}


# ------------------------------------------------------------ TokenAuth ----
def test_no_auth_means_open_as_before():
    assert listed(TestClient(make_app())) == {"list_items", "delete_item", "whoami"}


def test_missing_or_wrong_token_is_401_on_both_paths():
    c = TestClient(make_app(auth=TokenAuth("s3cret")))
    for r in (
        rpc(c, "tools/list"),
        rpc(c, "tools/list", token="nope"),
        c.get("/utcp"),
        c.get("/utcp", headers={"X-API-Key": "x"}),
    ):
        assert r.status_code == 401
        assert r.headers["www-authenticate"] == "Bearer"
        assert r.json() == {"error": "Unauthorized"}


def test_the_token_is_accepted_as_bearer_or_api_key_header():
    c = TestClient(make_app(auth=TokenAuth("s3cret")))
    assert rpc(c, "tools/list", token="s3cret").status_code == 200
    assert c.get("/utcp", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert c.get("/utcp", headers={"X-API-Key": "s3cret"}).status_code == 200
    assert c.get("/utcp", headers={"Authorization": "Basic s3cret"}).status_code == 401  # wrong scheme


def test_many_tokens_in_a_list_or_a_mapping():
    c = TestClient(make_app(auth=TokenAuth(["a", "b"])))
    assert all(rpc(c, "tools/list", token=t).status_code == 200 for t in ("a", "b"))
    assert rpc(c, "tools/list", token="c").status_code == 401
    c = TestClient(make_app(auth=TokenAuth({"k1": "alice", "k2": "bob"})))
    assert rpc(c, "tools/list", token="k2").status_code == 200


def test_each_token_can_have_its_own_tools():
    auth = TokenAuth(
        {
            "admin-key": "admin",
            "reader-key": Token("reader", allow=["GET *"], deny=["whoami"]),
        }
    )
    c = TestClient(make_app(auth=auth))
    assert listed(c, "admin-key") == {"list_items", "delete_item", "whoami"}
    assert listed(c, "reader-key") == {"list_items"}
    manual = c.get("/utcp", headers={"X-API-Key": "reader-key"}).json()
    assert [t["name"] for t in manual["tools"]] == ["list_items"]
    call = rpc(c, "tools/call", {"name": "delete_item", "arguments": {"item_id": 1}}, token="reader-key").json()
    assert call["error"]["code"] == -32602  # not just hidden: not callable
    ok = rpc(c, "tools/call", {"name": "delete_item", "arguments": {"item_id": 1}}, token="admin-key").json()
    assert ok["result"]["structuredContent"] == {"deleted": 1}


def test_code_mode_scripts_only_see_what_the_caller_may_use():
    auth = TokenAuth({"admin-key": "admin", "reader-key": Token("reader", deny=["DELETE *"])})
    c = TestClient(make_app(auth=auth, code_mode="only"))

    def run(token, code):
        r = rpc(c, "tools/call", {"name": "fastbridge_run_code", "arguments": {"code": code}}, token=token)
        return r.json()["result"]

    assert run("admin-key", "delete_item(item_id=3)")["structuredContent"]["result"] == {"deleted": 3}
    denied = run("reader-key", "delete_item(item_id=3)")
    assert denied["isError"] and "not defined" in denied["content"][0]["text"]


def test_empty_or_bad_token_config_is_rejected():
    for bad in ([], "", {}, [""]):
        with pytest.raises(ValueError, match="token"):
            TokenAuth(bad)
    with pytest.raises(TypeError, match="instance"):
        bridge(FastAPI(), auth=TokenAuth)  # the class, not an instance
    with pytest.raises(TypeError):
        bridge(FastAPI(), auth="secret")


# ----------------------------------------------------------- custom Auth ----
def test_a_custom_class_can_be_async_and_see_headers_and_client():
    seen = {}

    class MyAuth(Auth):
        async def authenticate(self, request):
            seen["client"], seen["path"], seen["method"] = request.client, request.path, request.method
            return {"user": "ann"} if request.headers.get("x-session") == "ok" else None

    c = TestClient(make_app(auth=MyAuth()))
    assert c.get("/utcp").status_code == 401
    assert c.get("/utcp", headers={"X-Session": "ok"}).status_code == 200
    assert seen == {"client": "testclient", "path": "/utcp", "method": "GET"}


def test_a_custom_class_can_refuse_with_its_own_status():
    class Closed(Auth):
        def authenticate(self, request):
            raise AuthError("read-only hours", 403)

    r = TestClient(make_app(auth=Closed())).get("/utcp")
    assert r.status_code == 403 and r.json() == {"error": "read-only hours"}
    assert "www-authenticate" not in r.headers


def test_allows_decides_per_principal_and_tool():
    class ByRole(Auth):
        def authenticate(self, request):
            return request.headers.get("x-role")

        def allows(self, principal, tool):
            return principal == "admin" or tool.method == "GET"

    c = TestClient(make_app(auth=ByRole()))

    def names(role):
        r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers={"X-Role": role})
        return {t["name"] for t in r.json()["result"]["tools"]}

    assert names("admin") == {"list_items", "delete_item", "whoami"}
    assert names("viewer") == {"list_items", "whoami"}


def credentials_seen_by_endpoint(auth, token="k"):
    c = TestClient(make_app(auth=auth))
    r = rpc(c, "tools/call", {"name": "whoami"}, token=token)
    return r.json()["result"]["structuredContent"]


def test_the_callers_credentials_reach_endpoints_by_default():
    assert credentials_seen_by_endpoint(TokenAuth("k"))["authorization"] == "Bearer k"


def test_credentials_can_be_withheld_and_replaced_for_the_endpoint():
    class Swap(TokenAuth):
        forward_credentials = False

        def upstream_headers(self, principal):
            return {"X-User": principal, "Authorization": "Bearer internal"}

    seen = credentials_seen_by_endpoint(Swap({"k": "ann"}))
    assert seen == {"authorization": "Bearer internal", "x_user": "ann"}

    seen = credentials_seen_by_endpoint(TokenAuth("k", forward_credentials=False))
    assert seen == {"authorization": None, "x_user": None}


def test_auth_runs_before_the_content_type_check():
    c = TestClient(make_app(auth=TokenAuth("k")))
    assert c.post("/mcp", content="x", headers={"Content-Type": "text/plain"}).status_code == 401


def test_bearer_helper_and_base_class():
    assert AuthRequest({"authorization": "bearer abc"}).bearer() == "abc"
    assert AuthRequest({"authorization": "Bearer "}).bearer() is None
    assert AuthRequest({}).bearer() is None
    with pytest.raises(NotImplementedError):
        Auth().authenticate(AuthRequest({}))


# ------------------------------------------------------------- Starlette ----
def test_starlette_adapter():
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    from fastbridge.starlette import bridge as sbridge

    async def ping(request):
        return JSONResponse({"pong": True})

    c = TestClient(sbridge(Starlette(routes=[Route("/ping", ping, name="ping")]), auth=TokenAuth("k")))
    assert c.get("/utcp").status_code == 401
    assert c.get("/utcp", headers={"X-API-Key": "k"}).status_code == 200


# --------------------------------------------------------------- Litestar ----
def test_litestar_adapter():
    pytest.importorskip("litestar")
    from litestar import Litestar, get
    from litestar.testing import TestClient as LTestClient

    from fastbridge.litestar import bridge as lbridge

    @get("/a")
    async def a() -> dict:
        return {}

    @get("/b")
    async def b() -> dict:
        return {}

    auth = TokenAuth({"k1": "all", "k2": Token("some", deny=["b"])})
    with LTestClient(lbridge(Litestar([a, b]), auth=auth)) as c:
        assert c.get("/utcp").status_code == 401
        assert c.get("/utcp").headers["www-authenticate"] == "Bearer"
        assert {t["name"] for t in c.get("/utcp", headers={"X-API-Key": "k1"}).json()["tools"]} == {"a", "b"}
        assert {t["name"] for t in c.get("/utcp", headers={"X-API-Key": "k2"}).json()["tools"]} == {"a"}
        r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert r.status_code == 401
        r = c.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers={"Authorization": "Bearer k2"}
        )
        assert {t["name"] for t in r.json()["result"]["tools"]} == {"a"}


# ----------------------------------------------------------------- Django ----
class DjangoHeaderAuth(Auth):
    """Referred to by dotted path from settings."""

    def authenticate(self, request):
        return "ok" if request.headers.get("x-key") == "dj" else None


def test_django_settings_accept_an_instance_a_class_path_and_tokens():
    pytest.importorskip("django")
    from django.test import Client, override_settings

    import test_django  # noqa: F401  (configures settings)

    for setting in (
        TokenAuth({"dj": "x"}),
        "test_auth.DjangoHeaderAuth",
    ):
        with override_settings(FASTBRIDGE={"auth": setting}):
            c = Client()
            assert c.get("/utcp").status_code == 401
            assert c.get("/utcp").headers["WWW-Authenticate"] == "Bearer"
            assert c.get("/utcp", headers={"X-Key": "dj", "X-API-Key": "dj"}).status_code == 200
            r = c.post(
                "/mcp",
                data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
                content_type="application/json",
                headers={"X-Key": "dj", "X-API-Key": "dj"},
            )
            assert r.status_code == 200 and r.json()["result"]["tools"]
    with override_settings(FASTBRIDGE={"auth": TokenAuth({"dj": Token("limited", deny=["secret", "page"])})}):
        names = {t["name"] for t in Client().get("/utcp", headers={"X-API-Key": "dj"}).json()["tools"]}
        assert {"secret", "page"}.isdisjoint(names) and "get_item" in names
    with override_settings(FASTBRIDGE={"auth": "secret"}), pytest.raises((TypeError, ImportError)):
        Client().get("/utcp")
