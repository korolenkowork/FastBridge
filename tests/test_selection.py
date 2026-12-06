"""mode / include / exclude, across the frameworks."""

import pytest

from fastbridge.ir import ToolSpec
from fastbridge.selection import matches, select

# ------------------------------------------------------------------ unit ----


def spec(name, method, path, marked=False):
    return ToolSpec(name, "", method, path, marked=marked)


def test_pattern_forms():
    t = spec("get_item", "GET", "/items/{item_id}")
    assert matches(t, "get_item")
    assert matches(t, "get_*")
    assert matches(t, "/items/*")
    assert matches(t, "/items/{item_id}")
    assert matches(t, "GET /items/*")
    assert matches(t, "GET *")
    assert not matches(t, "POST *")
    assert not matches(t, "/other/*")
    assert not matches(t, "item")  # whole-string match, not substring


def test_a_prefix_glob_also_covers_the_prefix_itself():
    assert matches(spec("x", "GET", "/internal"), "/internal/*")
    assert not matches(spec("x", "GET", "/internals"), "/internal/*")


def test_select_all_mode_is_everything_minus_exclude():
    ts = [spec("a", "GET", "/a"), spec("b", "DELETE", "/b")]
    assert [t.name for t in select(ts)] == ["a", "b"]
    assert [t.name for t in select(ts, exclude=["DELETE *"])] == ["a"]


def test_select_opt_in_needs_a_marker_or_include_and_exclude_still_wins():
    ts = [spec("a", "GET", "/a", marked=True), spec("b", "GET", "/b"), spec("c", "GET", "/c")]
    assert [t.name for t in select(ts, mode="opt-in")] == ["a"]
    assert [t.name for t in select(ts, mode="opt-in", include=["/b"])] == ["a", "b"]
    assert [t.name for t in select(ts, mode="opt-in", include=["/b"], exclude=["a", "b"])] == []
    assert [t.name for t in select(ts, include=["/b"])] == ["a", "b", "c"]  # include is moot in "all" mode


# --------------------------------------------------------------- FastAPI ----
fastapi = pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from fastbridge import hidden, tool  # noqa: E402
from fastbridge.fastapi import bridge  # noqa: E402


def make_app():
    app = FastAPI()

    @app.get("/items/{item_id}")
    @tool
    def get_item(item_id: int):
        return {"id": item_id}

    @app.delete("/items/{item_id}")
    def delete_item(item_id: int):
        return {"deleted": item_id}

    @app.get("/internal/stats")
    def stats():
        return {}

    @app.get("/never")
    @hidden
    def never():
        return {}

    return app


def names(app, **kw):
    return {t["name"] for t in TestClient(bridge(app, **kw)).get("/utcp").json()["tools"]}


def mcp_names(app, **kw):
    r = TestClient(bridge(app, **kw)).post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    return {t["name"] for t in r.json()["result"]["tools"]}


def test_all_mode_with_exclude_by_name_path_and_method():
    assert names(make_app()) == {"get_item", "delete_item", "stats"}
    assert names(make_app(), exclude="delete_item") == {"get_item", "stats"}  # a single string works
    assert names(make_app(), exclude=["/internal/*"]) == {"get_item", "delete_item"}
    assert names(make_app(), exclude=["DELETE *", "stats"]) == {"get_item"}


def test_exclude_applies_to_mcp_too_and_to_calls():
    app = make_app()
    assert mcp_names(app, exclude=["delete_item"]) == {"get_item", "stats"}
    c = TestClient(bridge(make_app(), exclude=["delete_item"]))
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "delete_item"}})
    assert r.json()["error"]["code"] == -32602  # not just unlisted: not callable


def test_opt_in_mode_with_include_and_exclude():
    assert names(make_app(), mode="opt-in") == {"get_item"}  # @tool only
    assert names(make_app(), mode="opt-in", include=["/internal/*"]) == {"get_item", "stats"}
    assert names(make_app(), mode="opt-in", include=["*"], exclude=["DELETE *"]) == {"get_item", "stats"}
    assert names(make_app(), mode="opt-in", exclude=["get_item"]) == set()  # exclude beats @tool


def test_hidden_beats_include():
    assert names(make_app(), mode="opt-in", include=["*"]) == {"get_item", "delete_item", "stats"}  # not "never"


# ------------------------------------------------------------- Starlette ----
def test_starlette_accepts_the_same_options():
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    from fastbridge.starlette import bridge as sbridge

    async def a(request):
        return JSONResponse({})

    async def b(request):
        return JSONResponse({})

    app = sbridge(Starlette(routes=[Route("/a", a, name="a"), Route("/b", b, name="b")]), exclude=["b"])
    assert {t["name"] for t in TestClient(app).get("/utcp").json()["tools"]} == {"a"}
    app = sbridge(Starlette(routes=[Route("/a", a, name="a"), Route("/b", b, name="b")]), mode="opt-in", include="/b")
    assert {t["name"] for t in TestClient(app).get("/utcp").json()["tools"]} == {"b"}


def test_bad_options_are_rejected():
    with pytest.raises(ValueError, match="mode"):
        bridge(FastAPI(), mode="nope")
    for bad in ("yes", 1, None, "ONLY"):
        with pytest.raises(ValueError, match="code_mode"):
            bridge(FastAPI(), code_mode=bad)


# --------------------------------------------------------------- Litestar ----
def test_litestar_include_and_exclude():
    pytest.importorskip("litestar")
    from litestar import Litestar, get
    from litestar.testing import TestClient as LTestClient

    @get("/a")
    async def a() -> dict:
        return {}

    @get("/b")
    async def b() -> dict:
        return {}

    with LTestClient(bridge_litestar(Litestar([a, b]), exclude=["b"])) as c:
        assert {t["name"] for t in c.get("/utcp").json()["tools"]} == {"a"}
    with LTestClient(bridge_litestar(Litestar([a, b]), mode="opt-in", include=["/b"])) as c:
        assert {t["name"] for t in c.get("/utcp").json()["tools"]} == {"b"}


def bridge_litestar(app, **kw):
    from fastbridge.litestar import bridge as lbridge

    return lbridge(app, **kw)


# ----------------------------------------------------------------- Django ----
def test_django_settings():
    pytest.importorskip("django")
    from django.test import Client, override_settings

    import test_django  # noqa: F401  (configures settings)

    def utcp_names():
        return {t["name"] for t in Client().get("/utcp").json()["tools"]}

    with override_settings(FASTBRIDGE={"exclude": ["secret", "/page/"]}):
        assert {"secret", "page"}.isdisjoint(utcp_names())
        assert "get_item" in utcp_names()
    with override_settings(FASTBRIDGE={"mode": "opt-in", "include": ["get_item"]}):
        assert utcp_names() == {"get_item", "marked", "marked_cbv"}
    with override_settings(FASTBRIDGE={"mode": "opt-in", "include": "get_item", "exclude": ["marked*"]}):
        assert utcp_names() == {"get_item"}
