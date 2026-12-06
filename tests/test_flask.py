import json

import pytest

pytest.importorskip("flask")

from flask import Blueprint, Flask, abort, jsonify, request
from flask.views import MethodView

from fastbridge import Token, TokenAuth, hidden, tool
from fastbridge.flask import bridge


def rpc(client, method, params=None, **kw):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, **kw)
    return r.get_json()


def by_name(manual, name):
    return next(t for t in manual["tools"] if t["name"] == name)


def make_flask(**kw):
    app = Flask(__name__)

    @app.get("/items/<int:item_id>")
    def get_item(item_id):
        """Fetch an item."""
        if item_id > 9:
            abort(404, "no such item")
        return {"id": item_id, "q": request.args.get("q")}

    @app.post("/items")
    def create_item():
        return jsonify(created=request.get_json()["title"])

    @app.get("/secret")
    def secret():
        if request.headers.get("Authorization") != "Bearer ok":
            return {"detail": "nope"}, 403
        return {"secret": 42}

    @app.get("/page")
    def page():
        return "<h1>hi</h1>"

    @app.get("/hidden")
    @hidden
    def hidden_view():
        return {}

    @app.route("/both", methods=["GET", "DELETE"])
    def both():
        return {"m": request.method}

    class Things(MethodView):
        """Things collection."""

        def get(self):
            """List things."""
            return {"things": []}

    app.add_url_rule("/things", view_func=Things.as_view("things"))

    api = Blueprint("api", __name__, url_prefix="/api")

    @api.get("/v<int:ver>/ping")
    def ping(ver):
        return {"ver": ver}

    app.register_blueprint(api)
    return bridge(app, **kw)


def test_utcp_manual_walks_the_url_map():
    m = make_flask().test_client().get("/utcp").get_json()
    names = {t["name"] for t in m["tools"]}
    assert names == {"get_item", "create_item", "secret", "page", "both_get", "both_delete", "things", "api_ping"}
    t = by_name(m, "get_item")
    assert t["description"] == "Fetch an item."
    assert t["inputs"]["properties"] == {"item_id": {"type": "integer"}}
    assert t["tool_call_template"]["url"] == "http://localhost/items/{item_id}"
    assert by_name(m, "api_ping")["tool_call_template"]["url"] == "http://localhost/api/v{ver}/ping"
    assert by_name(m, "things")["description"] == "List things."
    assert "body" in by_name(m, "create_item")["inputs"]["properties"]


def test_mcp_calls_run_through_the_app():
    c = make_flask().test_client()
    assert rpc(c, "tools/call", {"name": "get_item", "arguments": {"item_id": 3, "query": {"q": "x"}}})["result"][
        "structuredContent"
    ] == {"id": 3, "q": "x"}
    assert rpc(c, "tools/call", {"name": "create_item", "arguments": {"body": {"title": "t"}}})["result"][
        "structuredContent"
    ] == {"created": "t"}
    assert rpc(c, "tools/call", {"name": "api_ping", "arguments": {"ver": 2}})["result"]["structuredContent"] == {
        "ver": 2
    }
    page = rpc(c, "tools/call", {"name": "page"})["result"]
    assert page["content"][0]["text"] == "<h1>hi</h1>" and "structuredContent" not in page


def test_http_errors_and_forwarded_credentials():
    c = make_flask().test_client()
    r = rpc(c, "tools/call", {"name": "get_item", "arguments": {"item_id": 99}})["result"]
    assert r["isError"] is True and json.loads(r["content"][0]["text"])["status"] == 404
    assert rpc(c, "tools/call", {"name": "secret"})["result"]["isError"] is True
    ok = rpc(c, "tools/call", {"name": "secret"}, headers={"Authorization": "Bearer ok"})["result"]
    assert ok["structuredContent"] == {"secret": 42}


def test_an_unhandled_exception_is_a_tool_error_even_when_propagating():
    app = Flask(__name__)
    app.config["PROPAGATE_EXCEPTIONS"] = True

    @app.get("/boom")
    def boom():
        raise RuntimeError("kaput")

    r = rpc(bridge(app).test_client(), "tools/call", {"name": "boom"})["result"]
    assert r["isError"] is True and "kaput" in r["content"][0]["text"]


def test_protocol_guards():
    c = make_flask().test_client()
    assert rpc(c, "tools/call", {"name": "nope"})["error"]["code"] == -32602
    assert c.post("/mcp", data="{}", content_type="text/plain").status_code == 415
    assert c.post("/mcp", data="{bad", content_type="application/json").status_code == 400
    assert c.get("/mcp").status_code == 405
    note = c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert note.status_code == 202


def test_modes_markers_include_and_exclude():
    def names(**kw):
        return {t["name"] for t in make_flask(**kw).test_client().get("/utcp").get_json()["tools"]}

    assert "hidden_view" not in names()
    assert {"get_item", "secret"}.isdisjoint(names(exclude=["get_item", "/secret"]))
    assert "both_delete" not in names(exclude="DELETE *")
    assert names(mode="opt-in") == set()
    assert names(mode="opt-in", include=["get_item", "GET /page"]) == {"get_item", "page"}


def test_tool_marker_in_opt_in_mode():
    app = Flask(__name__)

    @app.get("/a")
    @tool
    def a():
        return {}

    @app.get("/b")
    def b():
        return {}

    names = {t["name"] for t in bridge(app, mode="opt-in").test_client().get("/utcp").get_json()["tools"]}
    assert names == {"a"}


def test_routes_added_after_bridge_are_discovered():
    app = bridge(Flask(__name__))

    @app.get("/late")
    def late():
        return {}

    assert [t["name"] for t in app.test_client().get("/utcp").get_json()["tools"]] == ["late"]


def test_static_route_is_not_a_tool():
    app = Flask(__name__)  # has the default /static/<path:filename>
    names = [t["name"] for t in bridge(app).test_client().get("/utcp").get_json()["tools"]]
    assert names == []


def test_auth_and_per_token_tools():
    auth = TokenAuth({"admin": "admin", "ro": Token("ro", deny=["DELETE *", "secret"])})
    c = make_flask(auth=auth).test_client()
    assert c.get("/utcp").status_code == 401
    assert c.post("/mcp", json={}).status_code == 401
    assert c.get("/utcp").headers["WWW-Authenticate"] == "Bearer"
    ro = {t["name"] for t in c.get("/utcp", headers={"X-API-Key": "ro"}).get_json()["tools"]}
    assert {"both_delete", "secret"}.isdisjoint(ro) and "get_item" in ro
    listed = rpc(c, "tools/list", headers={"Authorization": "Bearer admin"})["result"]["tools"]
    assert "both_delete" in {t["name"] for t in listed}


def test_code_mode():
    c = make_flask(code_mode="only").test_client()
    assert {t["name"] for t in rpc(c, "tools/list")["result"]["tools"]} == {"fastbridge_search", "fastbridge_run_code"}
    code = "[get_item(item_id=i)['id'] for i in range(1, 4)]"
    r = rpc(c, "tools/call", {"name": "fastbridge_run_code", "arguments": {"code": code}})["result"]
    assert r["structuredContent"]["result"] == [1, 2, 3] and r["structuredContent"]["calls"] == 3


def test_bad_options():
    with pytest.raises(ValueError, match="mode"):
        bridge(Flask(__name__), mode="nope")
    with pytest.raises(ValueError, match="code_mode"):
        bridge(Flask(__name__), code_mode="yes")
