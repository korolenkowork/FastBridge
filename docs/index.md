# FastBridge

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

Supported frameworks: **FastAPI**, **Starlette**, **Flask**, **Django** and **Litestar**.

```bash
pip install "fastbridge[fastapi]"
```

## What you get

| Endpoint | Protocol | What a client does |
|---|---|---|
| `GET /utcp` | [UTCP](https://utcp.io/) manual | Reads the manual, then calls your endpoints **directly** (no proxy). |
| `POST /mcp` | [MCP](https://modelcontextprotocol.io/) (Streamable HTTP, JSON-RPC) | `tools/list`, `tools/call`; calls run **inside your app**. |

Both are generated from the same description of your routes, so they cannot drift
apart from each other or from your code.

## Why this and not a hand-written tool layer?

An MCP or UTCP server is, for most web apps, a second description of an API
you already described once: the routes, the parameters, the docstrings. Writing
it by hand means keeping two things in sync.

FastBridge reads the first description instead. Where the framework has a schema
(FastAPI, Litestar) the tool inputs come from it, so they are as precise as your
type hints. Where it does not (plain Starlette, Django) they are inferred from the
routes, and the docs say exactly what that does and does not cover.

## Design notes

- **The core is framework-neutral.** The only required dependency is `httpx`.
  Each framework is an extra and lives in its own subpackage; nothing in
  `fastbridge` imports a web framework.
- **Tool calls run through your real app.** Middleware, dependencies, auth and
  validation all still apply, because each call is a real request to your own
  stack, not a direct function call.
- **Errors stay errors.** An endpoint that answers `404` or `422` becomes an MCP
  result with `isError: true` carrying the status and body, so the model can see
  what went wrong and recover.
- **Exposure is explicit when you want it to be.** `mode="all"` is the quickest
  start; `mode="opt-in"` with `@tool` exposes only what you mark. See
  [Choosing what is exposed](exposure.md).

## Where to go next

- **[Getting started](getting-started.md)**: install, bridge an app, call it.
- **[How it works](how-it-works.md)**: discovery, schemas and execution.
- **[Choosing what is exposed](exposure.md)**: `mode`, `@tool`, `@hidden`.
- **[MCP and UTCP](protocols.md)**: what each endpoint serves.
- **[Security](security.md)**: what the endpoints do and do not protect.
- **[FastAPI](fastapi.md)** / **[Starlette](starlette.md)** / **[Django](django.md)** /
  **[Litestar](litestar.md)**, **[Flask](flask.md)**: framework specifics.
- **[Compatibility](compatibility.md)**: tested versions and how they are verified.
