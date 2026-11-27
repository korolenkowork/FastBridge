from dataclasses import dataclass

import pytest

pytest.importorskip("litestar")

from litestar import Controller, Litestar, Router, get, post
from litestar.exceptions import NotFoundException
from litestar.testing import TestClient

from fastbridge import hidden, tool
from fastbridge.litestar import bridge


@dataclass
class NewItem:
    title: str
    price: float = 0


def rpc(client, method, params=None, **kw):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, **kw)
    return r.json()


def by_name(manual, name):
    return next(t for t in manual["tools"] if t["name"] == name)


class Shop(Controller):
    path = "/shop"

    @get("/ping")
    async def ping(self) -> dict:
        """Ping the shop."""
        return {"pong": True}


@get("/items/{item_id:int}")
async def get_item(item_id: int, q: str | None = None) -> dict:
    """Fetch an item."""
    return {"id": item_id, "q": q}


@post("/items", status_code=200)
async def create_item(data: NewItem) -> dict:
    return {"created": data.title, "price": data.price}


@get("/missing")
async def missing() -> dict:
    raise NotFoundException("gone")


@get("/secret")
async def secret(headers: dict) -> dict:
    return {"secret": 42}


def make_app():
    return bridge(Litestar([get_item, create_item, missing, Router("/v1", route_handlers=[Shop])]))


def client(app=None):
    return TestClient(app or make_app())


def test_utcp_manual_excludes_bridge_and_schema_routes():
    with client() as c:
        m = c.get("/utcp").json()
    assert {t["name"] for t in m["tools"]} == {"get_item", "create_item", "missing", "ping"}
    t = by_name(m, "get_item")
    assert t["description"] == "Fetch an item."
    assert set(t["inputs"]["properties"]) == {"item_id", "q"}
    assert t["inputs"]["required"] == ["item_id"]
    assert t["tool_call_template"]["url"].endswith("/items/{item_id}")  # converter stripped
    assert by_name(m, "ping")["tool_call_template"]["url"].endswith("/v1/shop/ping")  # Router + Controller prefix


def test_utcp_body_nested_and_refs_resolved():
    with client() as c:
        t = by_name(c.get("/utcp").json(), "create_item")
    assert t["tool_call_template"]["body_field"] == "body"
    body = t["inputs"]["properties"]["body"]
    assert "$ref" not in str(body) and set(body["properties"]) == {"title", "price"}


def test_mcp_handshake_list_and_calls():
    with client() as c:
        assert rpc(c, "initialize", {"protocolVersion": "2025-06-18"})["result"]["serverInfo"]["name"] == "fastbridge"
        tools = {t["name"]: t for t in rpc(c, "tools/list")["result"]["tools"]}
        assert set(tools["create_item"]["inputSchema"]["properties"]) == {"title", "price"}  # flattened
        r = rpc(c, "tools/call", {"name": "get_item", "arguments": {"item_id": 3, "q": "x"}})["result"]
        assert r["isError"] is False and r["structuredContent"] == {"id": 3, "q": "x"}
        r = rpc(c, "tools/call", {"name": "create_item", "arguments": {"title": "pen", "price": 2.5}})["result"]
        assert r["structuredContent"] == {"created": "pen", "price": 2.5}
        assert rpc(c, "tools/call", {"name": "ping"})["result"]["structuredContent"] == {"pong": True}


def test_tool_errors_and_protocol_errors():
    with client() as c:
        r = rpc(c, "tools/call", {"name": "missing"})["result"]
        assert r["isError"] is True and '"status": 404' in r["content"][0]["text"]
        assert rpc(c, "tools/call", {"name": "nope"})["error"]["code"] == -32602
        assert rpc(c, "bogus")["error"]["code"] == -32601
        assert c.post("/mcp", content=b"{bad", headers={"content-type": "application/json"}).status_code == 400
        assert c.post("/mcp", content=b"{}", headers={"content-type": "text/plain"}).status_code == 415
        assert c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202


def test_auth_header_forwarded():
    @get("/me")
    async def me(request: "Request") -> dict:  # noqa: F821
        from litestar.exceptions import PermissionDeniedException

        if request.headers.get("authorization") != "Bearer ok":
            raise PermissionDeniedException("nope")
        return {"me": 1}

    app = bridge(Litestar([me]))
    with client(app) as c:
        assert rpc(c, "tools/call", {"name": "me"})["result"]["isError"] is True
        ok = rpc(c, "tools/call", {"name": "me"}, headers={"Authorization": "Bearer ok"})["result"]
        assert ok["structuredContent"] == {"me": 1}


def test_opt_in_and_hidden():
    @get("/a")
    @tool
    async def a() -> dict:
        return {}

    @get("/b")
    async def b() -> dict:
        return {}

    @get("/h")
    @hidden
    async def h() -> dict:
        return {}

    with client(bridge(Litestar([a, b, h]), mode="opt-in")) as c:
        assert {t["name"] for t in c.get("/utcp").json()["tools"]} == {"a"}
    with client(bridge(Litestar([a, b, h]))) as c:
        assert {t["name"] for t in c.get("/utcp").json()["tools"]} == {"a", "b"}


def test_handlers_registered_after_bridge_are_discovered():
    app = bridge(Litestar([]))

    @get("/late")
    async def late() -> dict:
        return {}

    app.register(late)
    with client(app) as c:
        assert {t["name"] for t in c.get("/utcp").json()["tools"]} == {"late"}


def test_bad_mode_rejected():
    with pytest.raises(ValueError):
        bridge(Litestar([]), mode="nope")
