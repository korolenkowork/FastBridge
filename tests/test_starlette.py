import pytest

pytest.importorskip("starlette")

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.testclient import TestClient

from fastbridge.starlette import bridge


def rpc(client, method, params=None, id=1, **kw):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}, **kw)
    return r.json()


def tool_by_name(manual, name):
    return next(t for t in manual["tools"] if t["name"] == name)


def make_starlette():
    async def hello(request):
        """Say hello to a user."""
        return JSONResponse({"hi": request.path_params["name"]})

    async def echo(request):
        return JSONResponse(await request.json())

    async def get_num(request):
        return JSONResponse({"n": request.path_params["n"]})

    sub = Starlette(routes=[Route("/ping", hello, name="ping")])
    app = Starlette(
        routes=[
            Route("/hello/{name}", hello, name="hello"),
            Route("/echo", echo, methods=["POST"], name="echo"),
            Route("/num/{n:int}", get_num, name="num"),
            Mount("/api", app=sub),
        ]
    )
    return bridge(app)


def test_utcp_starlette_infers_from_routes():
    m = TestClient(make_starlette()).get("/utcp").json()
    assert {t["name"] for t in m["tools"]} == {"hello", "echo", "num", "ping"}
    assert tool_by_name(m, "hello")["description"] == "Say hello to a user."
    assert tool_by_name(m, "num")["inputs"]["properties"]["n"] == {"type": "integer"}
    assert tool_by_name(m, "ping")["tool_call_template"]["url"] == "http://testserver/api/ping"  # Mount prefix
    assert "body" in tool_by_name(m, "echo")["inputs"]["properties"]


def test_mcp_call_plain_starlette():
    c = TestClient(make_starlette())
    assert rpc(c, "tools/call", {"name": "hello", "arguments": {"name": "bob"}})["result"]["structuredContent"] == {
        "hi": "bob"
    }
    assert rpc(c, "tools/call", {"name": "echo", "arguments": {"body": {"a": 1}}})["result"]["structuredContent"] == {
        "a": 1
    }


def test_plain_starlette_accepts_free_form_query():
    async def search(request):
        return JSONResponse({"q": request.query_params.get("q")})

    c = TestClient(bridge(Starlette(routes=[Route("/search", search, name="search")])))
    assert "query" in rpc(c, "tools/list")["result"]["tools"][0]["inputSchema"]["properties"]
    r = rpc(c, "tools/call", {"name": "search", "arguments": {"query": {"q": "hi"}}})["result"]
    assert r["structuredContent"] == {"q": "hi"}


def test_the_fastapi_entry_point_still_works_on_plain_starlette():
    """0.1.0 documented ``fastbridge.fastapi.bridge`` for Starlette too; that must keep working,
    and without FastAPI installed."""
    from fastbridge.fastapi import bridge as fastapi_bridge

    async def ping(request):
        """Ping."""
        return JSONResponse({"pong": True})

    c = TestClient(fastapi_bridge(Starlette(routes=[Route("/ping", ping, name="ping")])))
    assert [t["name"] for t in c.get("/utcp").json()["tools"]] == ["ping"]
    assert rpc(c, "tools/call", {"name": "ping"})["result"]["structuredContent"] == {"pong": True}
