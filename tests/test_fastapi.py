import pytest

pytest.importorskip("fastapi")

from fastapi import APIRouter, FastAPI, Header, HTTPException
from pydantic import BaseModel
from starlette.testclient import TestClient

from fastbridge import hidden, tool
from fastbridge.fastapi import bridge


# ---------------------------------------------------------------- helpers
def rpc(client, method, params=None, id=1, **kw):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}, **kw)
    return r.json()


def tool_by_name(manual, name):
    return next(t for t in manual["tools"] if t["name"] == name)


# ---------------------------------------------------------------- fixtures
class NewItem(BaseModel):
    title: str
    price: float = 0


def make_fastapi():
    app = FastAPI()

    @app.get("/items/{item_id}")
    def get_item(item_id: int, q: str | None = None):
        """Fetch an item."""
        return {"id": item_id, "q": q}

    @app.post("/items")
    def create_item(item: NewItem):
        return {"created": item.title, "price": item.price}

    @app.get("/secret")
    def secret(authorization: str = Header(...)):
        if authorization != "Bearer ok":
            raise HTTPException(403, "nope")
        return {"secret": 42}

    return bridge(app)


# ------------------------------------------------------------------ UTCP
def test_utcp_manual_fastapi():
    c = TestClient(make_fastapi())
    m = c.get("/utcp").json()
    names = {t["name"] for t in m["tools"]}
    assert names == {"get_item", "create_item", "secret"}  # no /utcp, /mcp, /docs, /openapi.json
    t = tool_by_name(m, "get_item")
    assert t["description"] == "Fetch an item."
    assert set(t["inputs"]["properties"]) == {"item_id", "q"}
    assert t["inputs"]["required"] == ["item_id"]
    assert t["tool_call_template"] == {
        "call_template_type": "http",
        "http_method": "GET",
        "url": "http://testserver/items/{item_id}",
    }


def test_utcp_body_stays_nested_with_resolved_refs():
    m = TestClient(make_fastapi()).get("/utcp").json()
    t = tool_by_name(m, "create_item")
    assert t["tool_call_template"]["body_field"] == "body"
    body = t["inputs"]["properties"]["body"]
    assert "$ref" not in str(body) and set(body["properties"]) == {"title", "price"}


# ------------------------------------------------------------------- MCP
def test_mcp_handshake_and_list():
    c = TestClient(make_fastapi())
    init = rpc(c, "initialize", {"protocolVersion": "2025-06-18"})
    assert init["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    tools = rpc(c, "tools/list")["result"]["tools"]
    create = next(t for t in tools if t["name"] == "create_item")
    assert set(create["inputSchema"]["properties"]) == {"title", "price"}  # flattened for MCP
    assert create["inputSchema"]["required"] == ["title"]


def test_mcp_call_path_query_and_flat_body():
    c = TestClient(make_fastapi())
    r = rpc(c, "tools/call", {"name": "get_item", "arguments": {"item_id": 3, "q": "x"}})["result"]
    assert r["isError"] is False and r["structuredContent"] == {"id": 3, "q": "x"}
    r = rpc(c, "tools/call", {"name": "create_item", "arguments": {"title": "pen", "price": 2.5}})["result"]
    assert r["structuredContent"] == {"created": "pen", "price": 2.5}


def test_mcp_tool_errors_are_results_not_protocol_errors():
    c = TestClient(make_fastapi())
    r = rpc(c, "tools/call", {"name": "get_item", "arguments": {"item_id": "abc"}})["result"]
    assert r["isError"] is True
    assert '"status": 422' in r["content"][0]["text"]


def test_mcp_protocol_errors():
    c = TestClient(make_fastapi())
    assert rpc(c, "tools/call", {"name": "nope"})["error"]["code"] == -32602
    assert rpc(c, "bogus")["error"]["code"] == -32601
    assert c.post("/mcp", content=b"{not json", headers={"content-type": "application/json"}).status_code == 400
    assert rpc(c, "ping")["result"] == {}


def test_mcp_requires_json_content_type():
    c = TestClient(make_fastapi())
    assert c.post("/mcp", content=b"{}", headers={"content-type": "text/plain"}).status_code == 415


def test_auth_headers_are_forwarded_to_the_real_stack():
    c = TestClient(make_fastapi())
    denied = rpc(c, "tools/call", {"name": "secret"})["result"]
    assert denied["isError"] is True
    ok = rpc(c, "tools/call", {"name": "secret"}, headers={"Authorization": "Bearer ok"})["result"]
    assert ok["structuredContent"] == {"secret": 42}


# ------------------------------------------------------------ modes/markers
def test_opt_in_mode_only_exposes_marked_endpoints():
    app = FastAPI()

    @app.get("/a")
    @tool
    def a():
        return 1

    @app.get("/b")
    def b():
        return 2

    names = {t["name"] for t in TestClient(bridge(app, mode="opt-in")).get("/utcp").json()["tools"]}
    assert names == {"a"}


def test_hidden_is_never_exposed_and_all_mode_is_default():
    app = FastAPI()

    @app.get("/a")
    def a():
        return 1

    @app.get("/h")
    @hidden
    def h():
        return 2

    names = {t["name"] for t in TestClient(bridge(app)).get("/utcp").json()["tools"]}
    assert names == {"a"}


def test_routes_added_after_bridge_are_discovered():
    app = bridge(FastAPI())

    @app.get("/late")
    def late():
        return "x"

    names = {t["name"] for t in TestClient(app).get("/utcp").json()["tools"]}
    assert names == {"late"}


def test_bad_mode_rejected():
    with pytest.raises(ValueError):
        bridge(FastAPI(), mode="nope")


def test_router_prefix_is_part_of_the_tool_path():
    router = APIRouter(prefix="/v1")

    @router.get("/ping")
    def ping():
        return {"pong": True}

    app = FastAPI()
    app.include_router(router)
    bridge(app)
    c = TestClient(app)
    assert by_name_url(c.get("/utcp").json(), "ping").endswith("/v1/ping")
    assert rpc(c, "tools/call", {"name": "ping"})["result"]["structuredContent"] == {"pong": True}


def test_nested_routers_with_prefixes_are_discovered():
    inner = APIRouter(prefix="/in")

    @inner.get("/ping/{n}")
    def ping(n: int):
        return {"n": n}

    outer = APIRouter(prefix="/v1")
    outer.include_router(inner)
    app = FastAPI()
    app.include_router(outer, prefix="/api")
    bridge(app)
    c = TestClient(app)
    t = tool_by_name(c.get("/utcp").json(), "ping")
    assert t["tool_call_template"]["url"].endswith("/api/v1/in/ping/{n}")
    assert t["inputs"]["properties"]["n"]["type"] == "integer"
    assert rpc(c, "tools/call", {"name": "ping", "arguments": {"n": 3}})["result"]["structuredContent"] == {"n": 3}


def by_name_url(manual, name):
    return tool_by_name(manual, name)["tool_call_template"]["url"]


def test_the_starlette_adapter_on_a_fastapi_app_infers_instead_of_reading_openapi():
    """The two adapters differ exactly where the docs say: declared vs inferred inputs."""
    from fastbridge.starlette import bridge as starlette_bridge

    def build(bridge_fn):
        app = FastAPI()

        @app.get("/items/{item_id}")
        def get_item(item_id: int, verbose: bool = False):
            """Fetch an item."""
            return {"id": item_id}

        return TestClient(bridge_fn(app))

    declared = tool_by_name(build(bridge).get("/utcp").json(), "get_item")["inputs"]["properties"]
    inferred = tool_by_name(build(starlette_bridge).get("/utcp").json(), "get_item")["inputs"]["properties"]
    assert declared["item_id"]["type"] == "integer"
    assert "verbose" in declared  # read from OpenAPI
    assert "verbose" not in inferred  # not knowable from the route alone
