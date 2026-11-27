# FastBridge: one decorator (or zero) -> MCP + UTCP from FastAPI / Starlette / Django

## Verified by spike (FastAPI 0.165, Starlette 1.10, Django 6.1, Python 3.14)

| Need | FastAPI | Starlette | Django |
|---|---|---|---|
| Enumerate endpoints | `app.openapi()` or `app.routes` | walk `app.routes` (+ `Mount`) | walk `get_resolver().url_patterns` (+ `URLResolver`) |
| Input schema | OpenAPI (free, full JSON Schema) | `path_params` convertors + endpoint docstring/signature only | path converters (`int`, `str`, `uuid`); DRF / Ninja give more |
| Description | docstring / summary | `inspect.getdoc(endpoint)` | `inspect.getdoc(view)` |
| Execute a tool call | in-process ASGI via `httpx.ASGITransport` | same | same (`get_asgi_application()`) |

Key insight: **ASGI is the common denominator.** Every target is an ASGI app, so
(a) execution is one adapter (call the app in-process, no network, no endpoint changes),
(b) only *discovery* differs per framework.

## Core architecture

```
 framework adapter ──► ToolSpec (IR) ──┬──► MCP server  (tools/list, tools/call)
 (discover)            name, desc,     └──► UTCP manual (JSON at /utcp)
                       json-schema,
                       method, path
                              │
                      ASGI executor  (httpx.ASGITransport)
```

```python
# fastbridge/ir.py
from dataclasses import dataclass, field


@dataclass
class ToolSpec:
    name: str  # operationId or method_path slug
    description: str
    method: str  # GET/POST/...
    path: str  # "/items/{item_id}"
    input_schema: dict  # JSON Schema; merged path+query+body
    output_schema: dict | None = None
    param_locations: dict[str, str] = field(default_factory=dict)  # name -> path|query|body|header
    tags: list[str] = field(default_factory=list)
```

## Three levels of "no code in the endpoint"

### Level 0: zero touch (one line at app construction, not on the endpoint)
```python
from fastbridge import bridge

app = FastAPI(...)
bridge(app)  # mounts /mcp and /utcp
```
Django: `INSTALLED_APPS += ["fastbridge.django"]` (AppConfig mounts routes via a
`ROOT_URLCONF` wrapper / middleware). No view edits at all.

### Level 1: one param-less decorator on the endpoint (opt-in mode)
```python
from fastbridge import tool


@app.get("/items/{item_id}")
@tool  # just marks it; no params
def get_item(item_id: int): ...
```
Implementation: set `fn.__fastbridge__ = True`. Discovery filters on it when the
app was bridged with `bridge(app, mode="opt-in")`. Default mode = expose all (opt-out via `@hidden`).

### Level 2: truly injecting into the framework (no import at all in user code)
Python entry point / `sitecustomize` / `python -m fastbridge run myapp:app`:
```python
# fastbridge/inject.py: monkeypatch app construction
import fastapi, starlette.applications as sa

_orig = fastapi.FastAPI.__init__


def _init(self, *a, **kw):
    _orig(self, *a, **kw)
    self.add_event_handler("startup", lambda: attach(self))  # lazy: routes exist by then


fastapi.FastAPI.__init__ = _init
```
Cleaner/safer alternative: **ASGI wrapper CLI** `fastbridge run myapp:app` loads the
app, wraps it in `BridgeASGI(app)` which serves `/mcp` & `/utcp` and delegates the rest.
Works for Django too (`fastbridge run myproj.asgi:application`). Prefer this over
monkeypatching; keep patching as an optional `FASTBRIDGE_AUTOPATCH=1`.

## Discovery adapters

```python
# fastapi: reuse OpenAPI (best fidelity)
def discover_fastapi(app) -> list[ToolSpec]:
    spec = app.openapi()
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            yield ToolSpec(
                name=op["operationId"], description=op.get("description") or op.get("summary", ""),
                method=method.upper(), path=path,
                input_schema=merge_params_and_body(op, spec),   # resolve $refs
            )

# starlette: introspection (no schema available -> infer)
def discover_starlette(app):
    for path, methods, ep, conv in walk(app.routes):
        props = {k: CONVERTOR_TO_SCHEMA[type(v).__name__] for k, v in conv.items()}
        yield ToolSpec(name=slug(methods[0], path), description=inspect.getdoc(ep) or "",
                       method=methods[0], path=path,
                       input_schema={"type": "object", "properties": props, "required": list(props)})

# django: walk resolver; richer if DRF/Ninja detected
def discover_django():
    for route, cb, conv in dwalk(get_resolver().url_patterns):
        if hasattr(cb, "cls") and is_drf(cb.cls):  yield from drf_to_toolspecs(cb)   # serializers -> schema
        elif ninja_api: use api.get_openapi_schema()                                  # django-ninja = OpenAPI
        else: yield plain_django_spec(route, cb, conv)
```
Fidelity ladder: FastAPI/Ninja/DRF(drf-spectacular) -> OpenAPI path (full). Plain
Starlette/Django -> path params + docstring + optional type hints on the handler,
and `request.query_params` usage can't be inferred -> allow an `extra_params` hint
(see Open questions).

## Execution (shared)
```python
async def invoke(app, spec: ToolSpec, args: dict):
    path, query, body = split_args(spec, args)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bridge") as c:
        r = await c.request(
            spec.method, spec.path.format(**path), params=query, json=body or None, headers=forward_auth_headers()
        )
    return r.json() if "json" in r.headers["content-type"] else r.text
```
Auth: forward the caller's `Authorization` header so existing dependencies/permissions
still run. This is the big advantage of dispatching through the real ASGI stack instead of
calling the function directly: middleware, DI, auth, validation all stay intact.

## Protocol outputs

**MCP**: use the official `mcp` SDK low-level `Server`, mounted as Streamable HTTP at `/mcp`.
```python
server = Server("fastbridge")


@server.list_tools()
async def _():
    return [types.Tool(name=t.name, description=t.description, inputSchema=t.input_schema) for t in tools]


@server.call_tool()
async def _(name, args):
    return [types.TextContent(type="text", text=json.dumps(await invoke(app, by_name[name], args)))]
```
(FastMCP's `from_fastapi` already exists; we only write our own because we need Starlette/Django
and a shared IR with UTCP. For FastAPI we could delegate to it as a fallback.)

**UTCP**: it is *just a JSON manual*; clients then call your HTTP endpoints **directly**
(no proxy). That makes UTCP the cheapest output:
```python
@route("/utcp")
def manual(request):
    return {
        "utcp_version": "1.0.0",
        "manual_version": "1.0.0",
        "tools": [
            {
                "name": t.name,
                "description": t.description,
                "inputs": t.input_schema,
                "tool_call_template": {"call_template_type": "http", "http_method": t.method, "url": base_url + t.path},
            }
            for t in tools
        ],
    }
```
Caveat: sources disagree on exact UTCP field names across versions (`provider` ->
`call_template` rename). Pin to the current spec in step 1 of the build and test against `python-utcp`.

## Package layout
```
fastbridge/
  ir.py  executor.py  naming.py  schema.py        # core
  adapters/{fastapi,starlette,django}.py
  protocols/{mcp.py,utcp.py}
  asgi.py        # BridgeASGI wrapper + `bridge(app)`
  cli.py         # fastbridge run module:app
  django/        # AppConfig + urls
  decorators.py  # @tool, @hidden
```

## Milestones
1. IR + FastAPI adapter + executor + UTCP manual (smallest vertical slice; test with `python-utcp` client).
2. MCP Streamable HTTP endpoint; test with MCP Inspector / Claude.
3. Starlette adapter (+ `Mount`, class-based `HTTPEndpoint`, `WebSocketRoute` skipped).
4. Django adapter (plain, then DRF/Ninja OpenAPI path), `AppConfig` integration.
5. `fastbridge run` CLI + optional autopatch; `@tool`/`@hidden`.
6. Safety: default to GET-only or allow-list, redact auth, size limits, name collisions, SSE/streaming responses.
7. Tests matrix: 3 frameworks x 2 protocols; conformance snapshots.

## Open questions
- Default exposure: all routes, or safe methods only (GET) unless `@tool`? (Recommend opt-in for non-GET.)
- Plain Starlette/Django have no query/body schema. Accept: type hints on handler, docstring conventions, or an optional `fastbridge.toml` sidecar for overrides (still zero code in the endpoint)?
- MCP: tools only, or also map GET-without-params to resources?
