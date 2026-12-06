"""Code Mode: let the model write a small script instead of calling tools one by one.

With Code Mode on, MCP offers two extra tools:

- ``fastbridge_search``: find endpoints and get their function signatures.
- ``fastbridge_run_code``: run a short Python script in which every exposed
  endpoint is an ordinary function, e.g. ``get_item(item_id=1)``.

A script can call many endpoints, loop, filter and combine results, and only the
final value goes back into the model's context. That is cheaper and faster than
one round trip per call when a task touches many endpoints.

**The script is not run by Python.** It is parsed with :mod:`ast` and evaluated by
a small interpreter that understands a deliberately tiny subset of Python: no
imports, no function definitions, no classes, no attribute access except a few
methods of ``str``, ``list``, ``dict``, ``set`` and ``tuple``. Everything the
script can reach is a value it built itself, a handful of pure builtins, or an
exposed endpoint. Step, call, size and time limits bound what it can cost.

Endpoint calls go through the same path as a normal MCP tool call, so
authentication, ``mode``, ``include`` and ``exclude`` all apply: a script can
call exactly the endpoints that ``tools/list`` would show, with the caller's own
credentials, and nothing more.
"""

from __future__ import annotations

import ast
import asyncio
import builtins as _builtins
import concurrent.futures
import json
import keyword
import operator
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from .executor import ToolError
from .ir import ToolSpec

SEARCH_TOOL = "fastbridge_search"
RUN_TOOL = "fastbridge_run_code"
MODES = (False, True, "only")


def check_code_mode(value: object) -> None:
    """Raise ``ValueError`` unless ``value`` is ``False``, ``True`` or ``"only"``."""
    if value not in MODES or (isinstance(value, int) and not isinstance(value, bool)):
        raise ValueError("code_mode must be False, True or 'only'")


@dataclass(frozen=True)
class Limits:
    """Resource limits for one script run.

    Attributes:
        max_steps: Evaluation steps (roughly one per expression or statement).
        max_calls: Endpoint calls.
        timeout: Wall-clock seconds, including time spent in endpoint calls.
        max_size: Longest string, list, dict or range a script may build.
        max_output: Characters of result text returned to the model.
        max_depth: Nesting of lambda calls.
    """

    max_steps: int = 100_000
    max_calls: int = 50
    timeout: float = 30.0
    max_size: int = 100_000
    max_output: int = 20_000
    max_depth: int = 30


class CodeError(Exception):
    """The script is invalid or broke a rule or limit. Not catchable by ``try``."""

    def __init__(self, message: str, line: int | None = None):
        super().__init__(message)
        self.message, self.line = message, line


class ToolCallError(Exception):
    """An endpoint answered with an HTTP error. A script can catch it with ``try``."""

    def __init__(self, tool: str, status: int, payload: Any):
        super().__init__(f"{tool} returned HTTP {status}")
        self.tool, self.status, self.payload = tool, status, payload


# ------------------------------------------------------------ describing ----
_PY_TYPES = {
    "integer": "int",
    "number": "float",
    "string": "str",
    "boolean": "bool",
    "array": "list",
    "object": "dict",
}
_RESERVED = set(keyword.kwlist) | set(dir(_builtins)) | {"print"}


def function_names(tools: list[ToolSpec]) -> dict[str, ToolSpec]:
    """Map a valid, unique Python function name to each tool."""
    out: dict[str, ToolSpec] = {}
    for t in tools:
        name = re.sub(r"\W", "_", t.name)
        if not name or name[0].isdigit():
            name = "tool_" + name
        while name in out or name in _RESERVED or name.startswith("__"):
            name += "_"
        out[name] = t
    return out


def _ordered_props(tool: ToolSpec) -> tuple[dict, set[str], list[str]]:
    """Input properties, the required names, and the names with required ones first."""
    schema = tool.input_schema()
    props = schema["properties"]
    required = set(schema.get("required", []))
    return props, required, [p for p in props if p in required] + [p for p in props if p not in required]


def signature(fn_name: str, tool: ToolSpec) -> str:
    """Render ``name(required: type, optional: type = None)`` for a tool."""
    props, required, ordered = _ordered_props(tool)
    parts = []
    for p in ordered:
        py = _PY_TYPES.get(str(props[p].get("type")), "Any")
        parts.append(f"{p}: {py}" if p in required else f"{p}: {py} = None")
    return f"{fn_name}({', '.join(parts)})"


def describe(fn_name: str, tool: ToolSpec) -> dict:
    """One tool as returned by ``fastbridge_search``."""
    return {
        "function": fn_name,
        "signature": signature(fn_name, tool),
        "description": tool.description,
        "http": f"{tool.method} {tool.path}",
        "inputSchema": tool.input_schema(),
    }


def search(tools: list[ToolSpec], query: str = "", limit: int = 20) -> list[dict]:
    """Find tools whose name, path or description contains every word of ``query``."""
    words = query.lower().split()
    scored = []
    for fn_name, t in function_names(tools).items():
        hay_name = f"{fn_name} {t.method} {t.path}".lower()
        hay = f"{hay_name} {t.description}".lower()
        if all(w in hay for w in words):
            scored.append((-sum(w in hay_name for w in words), fn_name, t))
    scored.sort(key=lambda s: (s[0], s[1]))
    return [describe(n, t) for _, n, t in scored[: max(1, limit)]]


_LANGUAGE = """\
Run a short Python script. Every endpoint is a function; call it with keyword
arguments (or positionally, in signature order) and it returns the decoded JSON
response. A script can loop, filter and combine many calls, and only the final
value is returned, so prefer one script over many separate tool calls.

The result is the value of a top-level `return`, or else of the last expression.
`print()` output is returned too.

This is a restricted subset of Python: variables, if/for/while, try/except,
f-strings, comprehensions, lambda, and the builtins len range sum min max sorted
reversed enumerate zip any all abs round str int float bool list dict set tuple
print. Common str/list/dict/set methods work (e.g. .split .join .get .items
.append). No imports, no def/class, no other attributes. An endpoint that returns
an HTTP error raises an error you can catch with `except Exception as e` (`e` has
`status`, `error` and `message`). Limits apply to steps, calls, size and time."""


def meta_tools(tools: list[ToolSpec]) -> list[dict]:
    """The two MCP tool definitions Code Mode adds."""
    names = function_names(tools)
    doc = _LANGUAGE
    if len(names) <= 25:
        listing = "\n".join(
            f"  {signature(n, t)}" + (f"  # {t.description.splitlines()[0]}" if t.description else "")
            for n, t in names.items()
        )
        doc += f"\n\nFunctions available:\n{listing}"
    else:
        doc += f"\n\n{len(names)} functions are available; use {SEARCH_TOOL} to find them and see their signatures."
    return [
        {
            "name": SEARCH_TOOL,
            "description": (
                "Find the endpoints available to fastbridge_run_code. Returns each one's function name, "
                "signature, description and input schema. Every word of the query must match."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Words to look for; empty lists everything."},
                    "limit": {"type": "integer", "description": "Most results to return (default 20)."},
                },
            },
        },
        {
            "name": RUN_TOOL,
            "description": doc,
            "inputSchema": {
                "type": "object",
                "properties": {"code": {"type": "string", "description": "The script to run."}},
                "required": ["code"],
            },
        },
    ]


# ----------------------------------------------------------- interpreter ----
Caller = Callable[[ToolSpec, dict], Awaitable[Any]]

_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_CMP = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}
_UNARY: dict[type, Callable[[Any], Any]] = {ast.Not: operator.not_, ast.USub: operator.neg, ast.UAdd: operator.pos}

# Methods a script may call. ``str.format`` is left out on purpose: it can walk
# attributes of its arguments ("{0.__class__}"), which would escape the sandbox.
_METHODS: dict[type, frozenset[str]] = {
    str: frozenset(
        [
            "lower",
            "upper",
            "strip",
            "lstrip",
            "rstrip",
            "split",
            "rsplit",
            "join",
            "startswith",
            "endswith",
            "replace",
            "find",
            "count",
            "title",
            "capitalize",
            "isdigit",
            "isalpha",
            "isalnum",
            "isspace",
            "splitlines",
            "removeprefix",
            "removesuffix",
        ]
    ),
    list: frozenset(["append", "extend", "pop", "index", "count", "sort", "reverse", "copy", "insert"]),
    dict: frozenset(["get", "items", "keys", "values", "update", "pop", "setdefault", "copy"]),
    set: frozenset(["add", "discard", "remove", "union", "intersection", "difference", "copy"]),
    tuple: frozenset(["index", "count"]),
}
_CATCH = {
    "Exception": (ToolCallError, ArithmeticError, LookupError, TypeError, ValueError),
    "ToolError": (ToolCallError,),
    "ValueError": (ValueError,),
    "TypeError": (TypeError,),
    "KeyError": (KeyError,),
    "IndexError": (IndexError,),
    "ZeroDivisionError": (ZeroDivisionError,),
}
_WIDE_SPEC = re.compile(r"\d{4,}")


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _Method:
    """A whitelisted method bound to a value."""

    def __init__(self, obj, name):
        self.obj, self.name = obj, name


class _Lambda:
    def __init__(self, interp, node: ast.Lambda, env: dict):
        self.interp, self.node, self.env = interp, node, env

    def __call__(self, *args):
        a = self.node.args
        if a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs or a.defaults or len(args) != len(a.args):
            raise CodeError("lambda takes plain positional parameters and must be called with exactly those")
        env = dict(self.env)
        env.update({p.arg: v for p, v in zip(a.args, args, strict=True)})
        return self.interp.in_lambda(self.node.body, env)


class _ToolFn:
    def __init__(self, interp, name: str, tool: ToolSpec):
        self.interp, self.name, self.tool = interp, name, tool
        self.props = _ordered_props(tool)[2]

    def __call__(self, *args, **kwargs):
        if len(args) > len(self.props):
            raise CodeError(f"{self.name}() takes at most {len(self.props)} positional arguments")
        merged = dict(zip(self.props, args, strict=False))
        for k, v in kwargs.items():
            if k in merged:
                raise CodeError(f"{self.name}() got multiple values for argument '{k}'")
            merged[k] = v
        return self.interp.call_tool(self, merged)


class _Interpreter:
    def __init__(self, tools: dict[str, ToolSpec], call: Caller, loop, limits: Limits):
        self.limits, self.loop, self._call = limits, loop, call
        self.deadline = time.monotonic() + limits.timeout
        self.steps = self.calls = self.depth = self.line = 0
        self.env: dict[str, Any] = {}
        self.out: list[str] = []
        self.out_len = 0
        self.tools = {n: _ToolFn(self, n, t) for n, t in tools.items()}
        self.builtins = self._make_builtins()

    # -- builtins ------------------------------------------------------------
    def _make_builtins(self) -> dict[str, Any]:
        lim = self.limits.max_size

        def _range(*a):
            r = range(*a)
            if len(r) > lim:
                raise CodeError(f"range is too long (limit {lim})")
            return r

        def _print(*a):
            text = " ".join(str(x) for x in a)
            self.out_len += len(text) + 1
            if self.out_len <= self.limits.max_output * 2:
                self.out.append(text)

        b = {
            n: getattr(_builtins, n)
            for n in [
                "len",
                "sum",
                "min",
                "max",
                "sorted",
                "reversed",
                "enumerate",
                "zip",
                "any",
                "all",
                "abs",
                "round",
                "str",
                "int",
                "float",
                "bool",
                "list",
                "dict",
                "set",
                "tuple",
            ]
        }
        b["range"], b["print"] = _range, _print
        b["True"], b["False"], b["None"] = True, False, None
        return b

    # -- plumbing ------------------------------------------------------------
    def tick(self):
        self.steps += 1
        if self.steps > self.limits.max_steps:
            raise CodeError(f"step limit exceeded ({self.limits.max_steps})")
        if self.steps % 256 == 0 and time.monotonic() > self.deadline:
            raise CodeError(f"time limit exceeded ({self.limits.timeout:g}s)")

    def in_lambda(self, body, env):
        self.depth += 1
        try:
            if self.depth > self.limits.max_depth:
                raise CodeError("lambda calls are nested too deeply")
            return self.ev(body, env)
        finally:
            self.depth -= 1

    def call_tool(self, fn: _ToolFn, args: dict):
        self.calls += 1
        if self.calls > self.limits.max_calls:
            raise CodeError(f"endpoint call limit exceeded ({self.limits.max_calls})")
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise CodeError(f"time limit exceeded ({self.limits.timeout:g}s)")

        async def dispatch():
            return await self._call(fn.tool, args)

        fut = asyncio.run_coroutine_threadsafe(dispatch(), self.loop)
        try:
            return fut.result(remaining)
        except ToolError as e:
            raise ToolCallError(fn.name, e.status, e.payload) from None
        except (concurrent.futures.TimeoutError, TimeoutError):
            fut.cancel()
            raise CodeError(f"time limit exceeded ({self.limits.timeout:g}s)") from None
        except asyncio.CancelledError:
            raise CodeError("the request was cancelled") from None
        except CodeError:
            raise
        except Exception as e:  # an endpoint crashed; surface it, but keep it catchable
            raise ToolCallError(fn.name, 500, str(e) or type(e).__name__) from None

    # -- statements ----------------------------------------------------------
    def run(self, tree: ast.Module):
        """Run the script; return its ``return`` value or the last expression statement's value."""
        last = None
        try:
            for stmt in tree.body:
                if isinstance(stmt, ast.Expr):
                    self.tick()
                    self.line = stmt.lineno
                    last = self.ev(stmt.value, self.env)
                else:
                    self.ex(stmt, self.env)
        except _Return as r:
            return r.value
        except CodeError as e:
            if e.line is None:
                e.line = self.line
            raise
        except RecursionError:
            raise CodeError("expression is nested too deeply", self.line) from None
        except (ToolCallError, ArithmeticError, LookupError, TypeError, ValueError) as e:
            raise CodeError(f"{_describe_error(e)['type']}: {e}", self.line) from None
        return last

    def ex_block(self, body, env):
        for s in body:
            self.ex(s, env)

    def ex(self, node, env):
        self.tick()
        self.line = node.lineno
        handler = getattr(self, "x_" + type(node).__name__, None)
        if handler is None:
            raise CodeError(_unsupported(node), node.lineno)
        handler(node, env)

    def x_Expr(self, n, env):
        self.ev(n.value, env)

    def x_Pass(self, n, env):
        pass

    def x_Break(self, n, env):
        raise _Break

    def x_Continue(self, n, env):
        raise _Continue

    def x_Return(self, n, env):
        raise _Return(None if n.value is None else self.ev(n.value, env))

    def x_Assign(self, n, env):
        value = self.ev(n.value, env)
        for t in n.targets:
            self.assign(t, value, env)

    def x_AugAssign(self, n, env):
        if isinstance(n.target, ast.Name):
            cur = self.e_Name(n.target, env)
        elif isinstance(n.target, ast.Subscript):
            cur = self.ev(n.target, env)
        else:
            raise CodeError("unsupported assignment target", n.lineno)
        self.assign(n.target, self.binop(type(n.op), cur, self.ev(n.value, env)), env)

    def x_If(self, n, env):
        self.ex_block(n.body if self.ev(n.test, env) else n.orelse, env)

    def x_For(self, n, env):
        if n.orelse:
            raise CodeError("for/else is not supported", n.lineno)
        for item in self.ev(n.iter, env):
            self.tick()
            self.assign(n.target, item, env)
            try:
                self.ex_block(n.body, env)
            except _Break:
                break
            except _Continue:
                continue

    def x_While(self, n, env):
        if n.orelse:
            raise CodeError("while/else is not supported", n.lineno)
        while self.ev(n.test, env):
            self.tick()
            try:
                self.ex_block(n.body, env)
            except _Break:
                break
            except _Continue:
                continue

    def x_Try(self, n, env):
        if n.finalbody or n.orelse:
            raise CodeError("try supports only 'except' clauses", n.lineno)
        try:
            self.ex_block(n.body, env)
        except (ToolCallError, ArithmeticError, LookupError, TypeError, ValueError) as err:
            for h in n.handlers:
                if h.type is None:
                    caught = _CATCH["Exception"]
                elif isinstance(h.type, ast.Name) and h.type.id in _CATCH:
                    caught = _CATCH[h.type.id]
                else:
                    raise CodeError("except takes one of: " + ", ".join(_CATCH), h.lineno) from None
                if isinstance(err, caught):
                    if h.name:
                        env[h.name] = _describe_error(err)
                    self.ex_block(h.body, env)
                    return
            raise

    def assign(self, target, value, env):
        if isinstance(target, ast.Name):
            _check_name(target.id, target)
            env[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            vals = list(value)
            if len(vals) != len(target.elts) or any(isinstance(e, ast.Starred) for e in target.elts):
                raise CodeError("cannot unpack: wrong number of values", target.lineno)
            for t, v in zip(target.elts, vals, strict=True):
                self.assign(t, v, env)
        elif isinstance(target, ast.Subscript):
            obj = self.ev(target.value, env)
            if not isinstance(obj, (list, dict)):
                raise CodeError("only lists and dicts can be assigned into", target.lineno)
            obj[self.ev(target.slice, env)] = value
        else:
            raise CodeError("unsupported assignment target", getattr(target, "lineno", None))

    # -- expressions ---------------------------------------------------------
    def ev(self, node, env):
        self.tick()
        handler = getattr(self, "e_" + type(node).__name__, None)
        if handler is None:
            raise CodeError(_unsupported(node), getattr(node, "lineno", None))
        return handler(node, env)

    def e_Constant(self, n, env):
        if isinstance(n.value, (bytes, complex)) or n.value is Ellipsis:
            raise CodeError("unsupported literal", n.lineno)
        return n.value

    def e_Name(self, n, env):
        _check_name(n.id, n)
        for scope in (env, self.tools, self.builtins):
            if n.id in scope:
                return scope[n.id]
        raise CodeError(f"name '{n.id}' is not defined", n.lineno)

    def _items(self, elts, env):
        out = []
        for e in elts:
            if isinstance(e, ast.Starred):
                out.extend(self.ev(e.value, env))
            else:
                out.append(self.ev(e, env))
        self._size(out)
        return out

    def e_List(self, n, env):
        return self._items(n.elts, env)

    def e_Tuple(self, n, env):
        return tuple(self._items(n.elts, env))

    def e_Set(self, n, env):
        return set(self._items(n.elts, env))

    def e_Dict(self, n, env):
        out = {}
        for k, v in zip(n.keys, n.values, strict=True):
            if k is None:
                out.update(self.ev(v, env))
            else:
                out[self.ev(k, env)] = self.ev(v, env)
        self._size(out)
        return out

    def e_JoinedStr(self, n, env):
        return self._str("".join(self.ev(v, env) for v in n.values))

    def e_FormattedValue(self, n, env):
        value = self.ev(n.value, env)
        convert: Any = {-1: lambda x: x, 115: str, 114: repr, 97: ascii}[n.conversion]
        value = convert(value)
        spec = self.ev(n.format_spec, env) if n.format_spec else ""
        if _WIDE_SPEC.search(spec):
            raise CodeError("format width/precision is too large", n.lineno)
        return format(value, spec)

    def e_BinOp(self, n, env):
        return self.binop(type(n.op), self.ev(n.left, env), self.ev(n.right, env), n)

    def binop(self, op, a, b, node=None):
        if op not in _BIN:
            raise CodeError(f"operator {op.__name__} is not supported", getattr(node, "lineno", None))
        seq = (str, list, tuple)
        if op is ast.Mod and isinstance(a, str):
            raise CodeError("'%' string formatting is not supported; use an f-string", getattr(node, "lineno", None))
        if op is ast.Mult and (isinstance(a, seq) or isinstance(b, seq)):
            s, k = (a, b) if isinstance(a, seq) else (b, a)
            if isinstance(k, int) and len(s) * max(k, 0) > self.limits.max_size:
                raise CodeError(f"result is too large (limit {self.limits.max_size})", getattr(node, "lineno", None))
        if op is ast.Pow and isinstance(b, (int, float)) and abs(b) > 1000:
            raise CodeError("exponent is too large (limit 1000)", getattr(node, "lineno", None))
        out = _BIN[op](a, b)
        if op is ast.Add and isinstance(out, (str, list, tuple)):
            self._size(out)
        return out

    def e_UnaryOp(self, n, env):
        if type(n.op) not in _UNARY:
            raise CodeError("unsupported unary operator", n.lineno)
        return _UNARY[type(n.op)](self.ev(n.operand, env))

    def e_BoolOp(self, n, env):
        is_and = isinstance(n.op, ast.And)
        value = None
        for v in n.values:
            value = self.ev(v, env)
            if bool(value) != is_and:
                return value
        return value

    def e_Compare(self, n, env):
        left = self.ev(n.left, env)
        for op, comp in zip(n.ops, n.comparators, strict=True):
            right = self.ev(comp, env)
            if not _CMP[type(op)](left, right):
                return False
            left = right
        return True

    def e_IfExp(self, n, env):
        return self.ev(n.body if self.ev(n.test, env) else n.orelse, env)

    def e_Lambda(self, n, env):
        return _Lambda(self, n, env)

    def e_Subscript(self, n, env):
        obj = self.ev(n.value, env)
        if not isinstance(obj, (list, tuple, dict, str)):
            raise CodeError("only lists, tuples, dicts and strings can be indexed", n.lineno)
        return obj[self.ev(n.slice, env)]

    def e_Slice(self, n, env):
        part = lambda x: None if x is None else self.ev(x, env)  # noqa: E731
        return slice(part(n.lower), part(n.upper), part(n.step))

    def e_Attribute(self, n, env):
        obj = self.ev(n.value, env)
        if n.attr in _METHODS.get(type(obj), ()):
            return _Method(obj, n.attr)
        raise CodeError(f"'{type(obj).__name__}' has no usable attribute '{n.attr}'", n.lineno)

    def e_Call(self, n, env):
        fn: Any = self.ev(n.func, env)
        args = self._items(n.args, env)
        kwargs: dict[str, Any] = {}
        for k in n.keywords:
            if k.arg is None:
                kwargs.update(self.ev(k.value, env))
            else:
                kwargs[k.arg] = self.ev(k.value, env)
        if isinstance(fn, _Method):
            return self.call_method(fn, args, kwargs, n)
        if isinstance(fn, (_ToolFn, _Lambda)) or any(fn is v for v in self.builtins.values()):
            return fn(*args, **kwargs)
        raise CodeError("that value is not callable", n.lineno)

    def call_method(self, m: _Method, args, kwargs, node):
        if (
            m.name == "replace"
            and len(args) >= 2
            and isinstance(args[1], str)
            and len(m.obj) * max(len(args[1]), 1) > self.limits.max_size * 10
        ):
            raise CodeError("replace would build too large a string", node.lineno)
        if m.name in ("join", "extend", "update", "union", "intersection", "difference") and args:
            args = [list(a) if not isinstance(a, (str, dict)) else a for a in args]
        out = getattr(m.obj, m.name)(*args, **kwargs)
        if isinstance(out, (str, list, tuple, dict, set)):
            self._size(out)
        return out

    def e_ListComp(self, n, env):
        return list(self.comp(n.generators, env, lambda e: self.ev(n.elt, e)))

    def e_GeneratorExp(self, n, env):
        return self.e_ListComp(n, env)

    def e_SetComp(self, n, env):
        return set(self.comp(n.generators, env, lambda e: self.ev(n.elt, e)))

    def e_DictComp(self, n, env):
        return dict(self.comp(n.generators, env, lambda e: (self.ev(n.key, e), self.ev(n.value, e))))

    def comp(self, gens, env, produce):
        if not gens:
            yield produce(env)
            return
        g, rest = gens[0], gens[1:]
        if g.is_async:
            raise CodeError("async comprehensions are not supported", g.target.lineno)
        for item in self.ev(g.iter, env):
            self.tick()
            inner = dict(env)
            self.assign(g.target, item, inner)
            if all(self.ev(c, inner) for c in g.ifs):
                yield from self.comp(rest, inner, produce)

    def _size(self, value):
        if len(value) > self.limits.max_size:
            raise CodeError(f"value is too large (limit {self.limits.max_size} items)")

    def _str(self, s):
        self._size(s)
        return s


def _check_name(name: str, node) -> None:
    if name.startswith("__"):
        raise CodeError(f"name '{name}' is not allowed", getattr(node, "lineno", None))


def _unsupported(node) -> str:
    kind = type(node).__name__
    hints = {
        "Import": "imports are not allowed; every endpoint is already a function",
        "ImportFrom": "imports are not allowed; every endpoint is already a function",
        "FunctionDef": "def is not supported; use lambda for small helpers",
        "AsyncFunctionDef": "def is not supported",
        "ClassDef": "classes are not supported",
        "Await": "do not await; endpoint functions return their result directly",
        "Raise": "raise is not supported",
        "With": "with is not supported",
        "Global": "global is not supported",
        "Nonlocal": "nonlocal is not supported",
        "Delete": "del is not supported",
        "NamedExpr": ":= is not supported",
        "Yield": "yield is not supported",
    }
    return hints.get(kind, f"{kind} is not supported")


def _describe_error(err: Exception) -> dict:
    if isinstance(err, ToolCallError):
        return {"type": "ToolError", "tool": err.tool, "status": err.status, "error": err.payload, "message": str(err)}
    return {"type": type(err).__name__, "message": str(err)}


# ------------------------------------------------------------------ run -----
def _unserialisable(o):
    if isinstance(o, (set, frozenset, tuple)):
        return list(o)
    return f"<{type(o).__name__}>"


async def run_code(code: str, tools: list[ToolSpec], call: Caller, limits: Limits | None = None) -> dict:
    """Run a script and return ``{"result", "output", "calls"}``.

    Args:
        code: The script.
        tools: The tools it may call (already filtered by mode/include/exclude).
        call: ``call(tool, args)`` as given to :func:`fastbridge.protocols.mcp_handle`.
        limits: Resource limits; defaults to :class:`Limits`.

    Returns:
        A JSON-serialisable dict.

    Raises:
        CodeError: If the script is invalid or breaks a rule or limit.
    """
    limits = limits or Limits()
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as e:
        raise CodeError(f"syntax error: {e.msg}", e.lineno) from None
    except (RecursionError, MemoryError, ValueError):
        raise CodeError("script is too deeply nested or malformed") from None

    loop = asyncio.get_running_loop()
    interp = _Interpreter(function_names(tools), call, loop, limits)
    try:
        value = await asyncio.wait_for(loop.run_in_executor(None, interp.run, tree), limits.timeout + 5)
    except (asyncio.TimeoutError, TimeoutError):
        interp.deadline = 0  # make a still-running script stop at its next check
        raise CodeError(f"time limit exceeded ({limits.timeout:g}s)") from None

    output = "\n".join(interp.out)
    if len(output) > limits.max_output:
        output = output[: limits.max_output] + "\n... (output truncated)"
    try:
        text = json.dumps(value, default=_unserialisable, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        raise CodeError(f"result cannot be turned into JSON: {e}") from None
    result = json.loads(text)
    if len(text) > limits.max_output:
        raise CodeError(f"result is larger than {limits.max_output} characters; filter or summarise it in the script")
    return {"result": result, "output": output, "calls": interp.calls}
