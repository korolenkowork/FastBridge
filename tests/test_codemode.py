"""Code Mode: tool surface, the script language, and the sandbox's limits."""

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from starlette.testclient import TestClient

from fastbridge import hidden
from fastbridge.fastapi import bridge


class NewItem(BaseModel):
    title: str
    price: float = 0


def make_app(**kw):
    app = FastAPI()
    calls = {"n": 0}

    @app.get("/items")
    def list_items():
        """List all items."""
        calls["n"] += 1
        return [{"id": i, "title": f"item {i}", "price": i * 10} for i in range(1, 6)]

    @app.get("/items/{item_id}")
    def get_item(item_id: int, verbose: bool = False):
        """Fetch one item."""
        calls["n"] += 1
        if item_id > 5:
            raise HTTPException(404, "no such item")
        return {"id": item_id, "title": f"item {item_id}"}

    @app.post("/items")
    def create_item(item: NewItem):
        return {"created": item.title, "price": item.price}

    @app.delete("/items/{item_id}")
    def delete_item(item_id: int):
        return {"deleted": item_id}

    @app.get("/boom")
    @hidden
    def boom():
        return {}

    app.state.calls = calls
    return bridge(app, **kw)


def rpc(client, method, params=None):
    return client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).json()


def run(client, code):
    """-> (is_error, structured result or error text)"""
    r = rpc(client, "tools/call", {"name": "fastbridge_run_code", "arguments": {"code": code}})["result"]
    return r["isError"], (r["content"][0]["text"] if r["isError"] else r["structuredContent"])


def value(client, code):
    err, out = run(client, code)
    assert not err, out
    return out["result"]


def error(client, code):
    err, out = run(client, code)
    assert err, f"expected an error, got {out}"
    return out


@pytest.fixture
def c():
    return TestClient(make_app(code_mode=True))


# ------------------------------------------------------------ the surface ----
def test_off_by_default():
    c = TestClient(make_app())
    names = {t["name"] for t in rpc(c, "tools/list")["result"]["tools"]}
    assert names == {"list_items", "get_item", "create_item", "delete_item"}
    r = rpc(c, "tools/call", {"name": "fastbridge_run_code", "arguments": {"code": "1"}})
    assert r["error"]["code"] == -32602


def test_on_adds_two_tools_next_to_the_normal_ones(c):
    names = {t["name"] for t in rpc(c, "tools/list")["result"]["tools"]}
    assert names == {"list_items", "get_item", "create_item", "delete_item", "fastbridge_search", "fastbridge_run_code"}
    assert rpc(c, "tools/call", {"name": "get_item", "arguments": {"item_id": 1}})["result"]["structuredContent"]


def test_only_serves_just_the_two_and_normal_calls_are_refused():
    c = TestClient(make_app(code_mode="only"))
    names = {t["name"] for t in rpc(c, "tools/list")["result"]["tools"]}
    assert names == {"fastbridge_search", "fastbridge_run_code"}
    assert rpc(c, "tools/call", {"name": "get_item", "arguments": {"item_id": 1}})["error"]["code"] == -32602
    assert value(c, "get_item(item_id=1)") == {"id": 1, "title": "item 1"}  # but a script can
    assert len(c.get("/utcp").json()["tools"]) == 4  # UTCP is unaffected


def test_run_code_description_lists_signatures(c):
    desc = next(t for t in rpc(c, "tools/list")["result"]["tools"] if t["name"] == "fastbridge_run_code")["description"]
    assert "get_item(item_id: int, verbose: bool = None)" in desc
    assert "List all items." in desc


def test_search(c):
    def search(**args):
        r = rpc(c, "tools/call", {"name": "fastbridge_search", "arguments": args})["result"]
        return r["structuredContent"]["tools"]

    assert {t["function"] for t in search()} == {"list_items", "get_item", "create_item", "delete_item"}
    found = search(query="fetch")
    assert [t["function"] for t in found] == ["get_item"]
    assert found[0]["signature"] == "get_item(item_id: int, verbose: bool = None)"
    assert found[0]["http"] == "GET /items/{item_id}"
    assert "item_id" in found[0]["inputSchema"]["properties"]
    assert search(query="delete item") and not search(query="nonsense")
    assert len(search(limit=2)) == 2


# ----------------------------------------------- selection reaches scripts ----
def test_scripts_only_see_exposed_endpoints():
    c = TestClient(make_app(code_mode=True, exclude=["delete_item"]))
    assert "not defined" in error(c, "delete_item(item_id=1)")
    assert "not defined" in error(c, "boom()")  # @hidden
    c = TestClient(make_app(code_mode="only", mode="opt-in", include=["list_items"]))
    assert len(value(c, "list_items()")) == 5
    assert "not defined" in error(c, "get_item(item_id=1)")


# ------------------------------------------------------------ the language ----
def test_calls_loops_and_the_last_expression_is_the_result(c):
    code = """
items = list_items()
cheap = [i["title"] for i in items if i["price"] <= 30]
cheap
"""
    assert value(c, code) == ["item 1", "item 2", "item 3"]


def test_many_calls_in_one_script_and_the_call_count(c):
    err, out = run(c, "[get_item(item_id=i)['title'] for i in range(1, 4)]")
    assert not err
    assert out["result"] == ["item 1", "item 2", "item 3"] and out["calls"] == 3


def test_positional_and_keyword_arguments(c):
    assert value(c, "get_item(2)") == {"id": 2, "title": "item 2"}
    assert value(c, "get_item(item_id=2, verbose=True)")["id"] == 2
    assert value(c, "create_item(title='x', price=2.5)") == {"created": "x", "price": 2.5}
    assert "multiple values" in error(c, "get_item(1, item_id=2)")
    assert "positional" in error(c, "get_item(1, 2, 3)")


def test_return_print_fstrings_and_aggregation(c):
    out = run(c, "total = sum(i['price'] for i in list_items())\nprint(f'total={total:.1f}')\nreturn total")[1]
    assert out["result"] == 150 and out["output"] == "total=150.0"


def test_control_flow_lambda_and_string_methods(c):
    code = """
rows = sorted(list_items(), key=lambda i: -i["price"])
top = rows[0]
n = 0
while n < 3:
    n += 1
    if n == 2:
        continue
words = " ".join(x.upper() for x in "a b c".split())
{"top": top["id"], "n": n, "words": words, "pair": (1, 2), "s": {1}}
"""
    assert value(c, code) == {"top": 5, "n": 3, "words": "A B C", "pair": [1, 2], "s": [1]}


def test_endpoint_errors_can_be_caught(c):
    code = """
try:
    get_item(item_id=99)
    status = "found"
except Exception as e:
    status = e["status"]
status
"""
    assert value(c, code) == 404
    assert "HTTP 404" in error(c, "get_item(item_id=99)")  # uncaught: the whole script fails


def test_native_errors_are_catchable_but_sandbox_errors_are_not(c):
    assert value(c, "try:\n    {}['x']\nexcept KeyError:\n    r = 'missing'\nr") == "missing"
    assert value(c, "try:\n    1 / 0\nexcept ZeroDivisionError as e:\n    r = e['type']\nr") == "ZeroDivisionError"
    # a script cannot swallow a limit or a rule
    assert "step limit" in error(c, "try:\n    while True:\n        pass\nexcept Exception:\n    pass")


def test_errors_report_the_line(c):
    msg = error(c, "x = 1\ny = 2\nz = nope")
    assert "line 3" in msg and "'nope' is not defined" in msg
    assert "syntax error" in error(c, "def (")
    assert "line 2" in error(c, "a = 1\nb = {}['k']")


def test_the_result_must_be_small(c):
    assert "larger than" in error(c, "'x' * 50000")


# ----------------------------------------------------------------- sandbox ----
ESCAPES = {
    "import": "import os",
    "from-import": "from os import system",
    "dunder import": "__import__('os')",
    "dunder attr": "().__class__",
    "dunder via str": "''.__class__.__mro__",
    "private attr": "[]._x",
    "unknown attr": "'x'.encode",
    "format traversal": "'{0.__class__}'.format(1)",
    "format_map": "'{a}'.format_map({})",
    "percent format": "'%s' % 1",
    "getattr": "getattr([], 'append')",
    "eval": "eval('1')",
    "exec": "exec('1')",
    "open": "open('/etc/passwd')",
    "type": "type(1)",
    "compile": "compile('1', 'x', 'eval')",
    "globals": "globals()",
    "dunder name": "__builtins__",
    "def": "def f():\n    pass",
    "class": "class A:\n    pass",
    "async": "async def f():\n    pass",
    "await": "await list_items()",
    "with": "with open('x') as f:\n    pass",
    "raise": "raise Exception('x')",
    "global": "global x",
    "del": "x = 1\ndel x",
    "walrus": "(x := 1)",
    "yield": "yield 1",
    "lambda defaults": "(lambda x=1: x)()",
    "lambda self call via tool": "(lambda: __import__)()",
    "call a non-callable": "(1)()",
    "call attribute of tool": "list_items.__globals__",
    "call a function result chain": "list_items().__class__",
    "bit shift": "1 << 100",
    "invert": "~1",
    "matmul": "[1] @ [2]",
    "try finally": "try:\n    pass\nfinally:\n    pass",
    "bytes literal": "b'x'",
    "ellipsis": "...",
}


@pytest.mark.parametrize("code", ESCAPES.values(), ids=ESCAPES.keys())
def test_escape_attempts_are_refused(c, code):
    msg = error(c, code)
    assert msg.startswith("Error")


def test_results_never_contain_python_objects(c):
    assert value(c, "(lambda: 1)") == "<_Lambda>"


@pytest.mark.parametrize(
    ("code", "needle"),
    [
        ("while True:\n    pass", "step limit"),
        ("for i in range(10**9):\n    pass", "range is too long"),
        ("'a' * 10**9", "too large"),
        ("[0] * 10**9", "too large"),
        ("10 ** 10 ** 10", "exponent"),
        ("x = [0] * 60000\nx = x + x", "too large"),
        ("f'{1:99999999}'", "too large"),
        ("('a' * 50000).replace('a', 'b' * 50000)", "too large"),
        ("f = lambda n: f(n + 1)\nf(0)", "nested too deeply"),
        ("[get_item(item_id=1) for _ in range(51)]", "call limit"),
    ],
)
def test_limits(c, code, needle):
    assert needle in error(c, code)


def test_wall_clock_limit():
    import asyncio

    import fastbridge.codemode as cm
    from fastbridge.ir import ToolSpec

    async def slow(tool, args):
        await asyncio.sleep(5)

    async def go():
        with pytest.raises(cm.CodeError, match="time limit"):
            await cm.run_code("slow()", [ToolSpec("slow", "", "GET", "/slow")], slow, cm.Limits(timeout=0.3))

    asyncio.run(go())


def test_deeply_nested_source_is_an_error_not_a_crash(c):
    assert error(c, "(" * 5000 + "1" + ")" * 5000).startswith("Error")


def test_name_collisions_with_builtins_and_keywords_are_made_unique():
    from fastbridge.codemode import function_names
    from fastbridge.ir import ToolSpec

    names = function_names(
        [ToolSpec("print", "", "GET", "/p"), ToolSpec("class", "", "GET", "/c"), ToolSpec("1st", "", "GET", "/1")]
    )
    assert list(names) == ["print_", "class_", "tool_1st"]


def test_bad_arguments_to_run_code(c):
    r = rpc(c, "tools/call", {"name": "fastbridge_run_code", "arguments": {"code": 5}})["result"]
    assert r["isError"] and "string" in r["content"][0]["text"]
