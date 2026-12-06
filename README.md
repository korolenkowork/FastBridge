# FastBridge

[![PyPI](https://img.shields.io/pypi/v/fastbridge.svg)](https://pypi.org/project/fastbridge/)
[![Python versions](https://img.shields.io/pypi/pyversions/fastbridge.svg)](https://pypi.org/project/fastbridge/)
[![CI](https://github.com/korolenkowork/FastBridge/actions/workflows/ci.yml/badge.svg)](https://github.com/korolenkowork/FastBridge/actions/workflows/ci.yml)
[![Docs](https://github.com/korolenkowork/FastBridge/actions/workflows/docs.yml/badge.svg)](https://korolenkowork.github.io/FastBridge/)
[![License](https://img.shields.io/pypi/l/fastbridge.svg)](https://github.com/korolenkowork/FastBridge/blob/main/LICENSE)

Expose the endpoints you already have as **MCP** and **UTCP** tools, with one line
and no changes to the endpoints.

```python
from fastapi import FastAPI
from fastbridge.fastapi import bridge

app = FastAPI()


@app.get("/items/{item_id}")
def get_item(item_id: int):
    """Fetch one item by id."""
    ...


bridge(app)  # adds POST /mcp and GET /utcp
```

Works with **FastAPI**, **Starlette**, **Flask**, **Django** and **Litestar**.

📖 **Documentation: <https://korolenkowork.github.io/FastBridge/>**

## Install

```bash
pip install "fastbridge[fastapi]"     # FastAPI
pip install "fastbridge[starlette]"   # plain Starlette
pip install "fastbridge[django]"      # Django
pip install "fastbridge[litestar]"    # Litestar
pip install "fastbridge[flask]"       # Flask
```

```bash
poetry add "fastbridge[fastapi]"
uv add "fastbridge[fastapi]"
```

Python 3.10 or newer. The core depends only on `httpx`; each framework is an
optional extra, so you only install the one you use.

## What you get

| Endpoint | Protocol | What a client does |
|---|---|---|
| `GET /utcp` | [UTCP](https://utcp.io/) manual | Reads the manual, then calls your endpoints **directly** (no proxy). |
| `POST /mcp` | [MCP](https://modelcontextprotocol.io/) (Streamable HTTP, JSON-RPC) | `tools/list`, `tools/call`; calls run **inside your app**. |

### UTCP view

![UTCP manual](https://raw.githubusercontent.com/korolenkowork/FastBridge/main/docs/utcp.png)

### MCP view

![MCP server](https://raw.githubusercontent.com/korolenkowork/FastBridge/main/docs/mcp.png)

Both screenshots are real responses from
[`examples/fastapi_app.py`](https://github.com/korolenkowork/FastBridge/blob/main/examples/fastapi_app.py).

## Usage

Each framework has its own subpackage; nothing framework-specific leaks into the others.

```python
from fastbridge.fastapi import bridge  # FastAPI
from fastbridge.starlette import bridge  # plain Starlette
from fastbridge.litestar import bridge  # Litestar
from fastbridge.flask import bridge  # Flask

bridge(app)
```

```python
# Django: settings.py. No view or URL changes.
INSTALLED_APPS = [..., "fastbridge.django"]
```

### Choosing what is exposed

By default (`mode="all"`) every endpoint becomes a tool. To expose only some,
use opt-in mode and the parameter-less `@tool` marker; `@hidden` removes an
endpoint in either mode.

```python
from fastbridge import hidden, tool
from fastbridge.fastapi import bridge


@app.get("/items/{item_id}")
@tool  # exposed in opt-in mode
def get_item(item_id: int): ...


@app.delete("/items/{item_id}")
@hidden  # never exposed
def delete_item(item_id: int): ...


bridge(app, mode="opt-in")
```

Endpoints you cannot decorate (a third-party router, say) are switched on or off
with patterns instead. `exclude` works in both modes; `include` switches endpoints
on in `opt-in` mode:

```python
bridge(app, exclude=["DELETE *", "/internal/*", "admin_*"])  # all, minus these
bridge(app, mode="opt-in", include=["get_item", "GET /search"])  # only these (+ @tool)
```

A pattern is a glob on the tool name, the path, or `"METHOD /path"`. `@hidden` and
`exclude` always win. Django takes the same keys in `FASTBRIDGE = {...}`.

> **Think before leaving `mode="all"` on.** Every route, including `DELETE` and
> other state-changing routes, becomes callable by whoever can reach `/mcp`.
> Prefer `opt-in` for anything real.

### Authentication

`/mcp` and `/utcp` are open unless you say otherwise. Use API tokens, one or many,
each optionally limited to some tools, or describe your own scheme in a class:

```python
from fastbridge import Auth, Token, TokenAuth

bridge(app, auth=TokenAuth({"k-admin": "admin", "k-ro": Token("reader", allow=["GET *"])}))


class MyAuth(Auth):
    async def authenticate(self, request):
        return await db.user_for_key(request.headers.get("x-api-key"))  # None -> 401


bridge(app, auth=MyAuth())
```

See [Authentication](https://korolenkowork.github.io/FastBridge/authentication/).

### Code Mode

Let the model write one short script that calls many endpoints, instead of one
round trip per call. Only the script's final value comes back.

```python
bridge(app, code_mode=True)  # adds fastbridge_search + fastbridge_run_code
bridge(app, code_mode="only")  # offers only those two
```

Scripts run in a restricted interpreter (a small subset of Python: no imports, no
`def`, no arbitrary attributes), with step, call, size and time limits. They can
call exactly the endpoints you expose, with the caller's credentials. See
[Code Mode](https://korolenkowork.github.io/FastBridge/code-mode/).

## How it works

Each adapter discovers your routes and describes them in one shared form, which
both protocols are generated from. A tool call is then a **real request through
your own app**, so middleware, dependencies, authentication and validation all
still run. `Authorization`, `Cookie` and `X-API-Key` are forwarded from the MCP
request. An endpoint that answers `4xx`/`5xx` becomes an MCP result with
`isError: true`, so the model sees what went wrong.

See [How it works](https://korolenkowork.github.io/FastBridge/how-it-works/) for
the details.

## Framework coverage

| | FastAPI | Starlette | Flask | Litestar | Django |
|---|---|---|---|---|---|
| Input schema | full (OpenAPI) | path params only | path params only | full (OpenAPI) | path params only |
| Query params | declared | free-form `query` object | free-form `query` object | declared | free-form `query` object |
| Request body | declared | free-form `body` object | free-form `body` object | declared | free-form `body` object |

Where a framework declares no schema, MCP tools accept an optional free-form
`query` object and, for `POST`/`PUT`/`PATCH`, a free-form `body` object. UTCP
omits `query`, because its HTTP template cannot express an arbitrary query string.

## Limits worth knowing

- **Django function views are assumed to be `GET`.** They do not declare their
  methods, so a `@require_POST` view is listed as `GET`. Class-based views are
  read properly.
- **Django and CSRF.** Tool calls over MCP skip CSRF checking. UTCP clients call
  the view directly and would hit it, so CSRF-protected `POST` views are left out
  of the UTCP manual (MCP only) unless they are `csrf_exempt`.
- **The MCP server is minimal:** stateless JSON responses. No sessions, SSE
  streaming, resources or prompts.
- **`/mcp` and `/utcp` have no authentication of their own.** Anyone who can
  reach them can list your tools; calls are then subject to each endpoint's
  normal auth. See [Security](https://korolenkowork.github.io/FastBridge/security/).

## Compatibility

| | Minimum | Newest tested |
|---|---|---|
| Python | 3.10 | 3.14 |
| Starlette | 0.36.3 | 1.10.0 |
| FastAPI | 0.110 | 0.165.0 |
| Django | 4.2 | 6.1.3 |
| Flask | 3.0 | 3.1.3 |
| Litestar | 2.4 | 2.25.0 |

CI runs the suite against the exact minimums and maximums on every change, and
against real MCP and UTCP clients. See
[Compatibility](https://korolenkowork.github.io/FastBridge/compatibility/).

## Examples

```bash
PYTHONPATH=src uvicorn fastapi_app:app --app-dir examples --port 8001
PYTHONPATH=src uvicorn django_app:application --app-dir examples --port 8002
PYTHONPATH=src uvicorn litestar_app:app --app-dir examples --port 8003
```

Check a running server with the official clients (needs `mcp`, `utcp` and
`utcp-http` installed):

```bash
python examples/verify_clients.py http://127.0.0.1:8001
```

## Development

```bash
git clone https://github.com/korolenkowork/FastBridge
cd FastBridge
poetry install --with dev,docs
poetry run pytest
poetry run ruff check . && poetry run ruff format --check . && poetry run mypy
poetry run mkdocs serve
```

To cut a release, see the header of
[`.github/workflows/publish.yml`](https://github.com/korolenkowork/FastBridge/blob/main/.github/workflows/publish.yml).
Changes are listed in the [changelog](https://github.com/korolenkowork/FastBridge/blob/main/CHANGELOG.md).

## License

MIT. See [LICENSE](https://github.com/korolenkowork/FastBridge/blob/main/LICENSE).
