# Choosing what is exposed

There are two modes, and every endpoint can be switched off in either.

| | `mode="all"` (default) | `mode="opt-in"` |
|---|---|---|
| Starting point | every endpoint is exposed | nothing is exposed |
| Switch one **on** | n/a | `@tool`, or `include=[...]` |
| Switch one **off** | `@hidden`, or `exclude=[...]` | `@hidden`, or `exclude=[...]` |

Switching off always wins: an endpoint that is `@hidden` or matched by `exclude`
is never exposed, even if it is also marked `@tool` or matched by `include`.

By default (`mode="all"`) **every** endpoint becomes a tool.

!!! warning "Think before leaving `mode="all"` on"
    Every route, including `DELETE` and anything else that changes state, becomes
    callable by whoever can reach `/mcp`. That is fine for a demo and a poor
    default for a real service. Prefer `opt-in`.

## Opt in endpoint by endpoint

Bridge with `mode="opt-in"` and mark the endpoints you want with the
parameter-less `@tool`:

```python
from fastbridge import tool
from fastbridge.fastapi import bridge


@app.get("/items/{item_id}")
@tool  # exposed
def get_item(item_id: int): ...


@app.get("/internal/stats")
def stats(): ...  # not exposed


bridge(app, mode="opt-in")
```

## Hide endpoint by endpoint

In `mode="all"`, `@hidden` removes a single endpoint. It also wins in `opt-in`
mode, so an endpoint marked with both is never exposed.

```python
from fastbridge import hidden


@app.delete("/items/{item_id}")
@hidden
def delete_item(item_id: int): ...
```

## Without touching the endpoint

Decorators need access to the endpoint's code. For routers you do not own, or
when you would rather keep the policy in one place, pass patterns to `bridge()`:

```python
# Everything except the dangerous and the internal.
bridge(app, exclude=["DELETE *", "/internal/*", "admin_*"])

# Nothing except a short list.
bridge(app, mode="opt-in", include=["get_item", "GET /items", "/search"])
```

A pattern is a shell-style glob (`*`, `?`, `[abc]`) matched against the whole of,
in turn:

| Form | Example | Matches |
|---|---|---|
| Tool name | `"delete_item"`, `"admin_*"` | the name the model sees |
| Path | `"/items/{item_id}"`, `"/internal/*"` | the route path, parameters written as `{name}` |
| Method and path | `"DELETE *"`, `"POST /items"` | one HTTP method |

`"/internal/*"` also matches `/internal` itself. A single string works as well as
a list. Patterns apply to MCP, UTCP and [Code Mode](code-mode.md) alike.

You can combine all of it: `@tool` and `include` both switch an endpoint on in
`opt-in` mode, and `@hidden` and `exclude` both switch it off.

## Where the decorator goes

Put `@tool` and `@hidden` **below** the framework's route decorator.

```python
@app.get("/a")  # registers whatever is below it
@tool  # so this must already have run
def a(): ...
```

Above it, the router would register the unmarked function and the marker would
land on the wrong object. Both markers return the function unchanged, so they
compose with any other decorator.

## Per framework

| | Mark with | Select the mode |
|---|---|---|
| FastAPI | `@tool`, `@hidden` under `@app.get(...)` | `bridge(app, mode="opt-in", include=..., exclude=...)` |
| Starlette | `@tool`, `@hidden` on the endpoint function | `bridge(app, mode="opt-in", include=..., exclude=...)` |
| Flask | `@tool`, `@hidden` under `@app.get(...)` | `bridge(app, mode="opt-in", include=..., exclude=...)` |
| Litestar | `@tool`, `@hidden` under `@get(...)` | `bridge(app, mode="opt-in", include=..., exclude=...)` |
| Django | `@tool`, `@hidden` on the view (function, or the class for class-based views) | `FASTBRIDGE = {"mode": "opt-in", "include": [...], "exclude": [...]}` |

## Always excluded

Some routes are never exposed in any mode:

- the bridge's own `/mcp` and `/utcp`
- FastAPI's docs and OpenAPI routes
- Litestar's own handlers, such as `/schema/*`
- the Django admin site
