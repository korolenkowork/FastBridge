# Choosing what is exposed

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
| FastAPI | `@tool`, `@hidden` under `@app.get(...)` | `bridge(app, mode="opt-in")` |
| Starlette | `@tool`, `@hidden` on the endpoint function | `bridge(app, mode="opt-in")` |
| Litestar | `@tool`, `@hidden` under `@get(...)` | `bridge(app, mode="opt-in")` |
| Django | `@tool`, `@hidden` on the view (function, or the class for class-based views) | `FASTBRIDGE = {"mode": "opt-in"}` |

## Always excluded

Some routes are never exposed in any mode:

- the bridge's own `/mcp` and `/utcp`
- FastAPI's docs and OpenAPI routes
- Litestar's own handlers, such as `/schema/*`
- the Django admin site
