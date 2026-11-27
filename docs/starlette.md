# Starlette

```bash
pip install "fastbridge[starlette]"
```

Plain Starlette apps have their own entry point:

```python
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from fastbridge.starlette import bridge


async def get_item(request):
    """Fetch one item by id."""
    return JSONResponse({"id": request.path_params["item_id"]})


app = Starlette(
    routes=[
        Route("/items/{item_id:int}", get_item, name="get_item"),
        Mount("/api", routes=[Route("/ping", get_item, name="ping")]),
    ]
)
bridge(app)
```

Without OpenAPI there is no schema to read, so everything is **inferred from the
route**. That covers less than FastAPI does.

## What is inferred

| | Inferred from |
|---|---|
| Tool name | the `name=` of the `Route` |
| Description | the endpoint's docstring |
| Path parameters | the route's converters (`int`, `float`, `uuid`, `path`, `str`) |
| Mounts | the `Mount` prefix is added to the path |
| Methods | the route's `methods`; `HEAD` and `OPTIONS` are skipped |

## What is not known

Starlette endpoints read the query string and body through `request`, which
cannot be inspected ahead of time. So:

- **Query parameters** are not declared. MCP tools get an optional free-form
  `query` object: `{"query": {"q": "pen"}}`. UTCP omits it.
- **Request bodies** are not declared. For `POST`, `PUT` and `PATCH`, the tool
  gets a free-form `body` object.

!!! tip "Want a typed schema?"
    Use FastAPI, which Starlette apps can adopt route by route, or Litestar. Both
    publish the OpenAPI that makes the inputs precise.

## Naming

Give each `Route` an explicit `name=`. Without one, Starlette uses the function
name, which is fine until two routes share a function; collisions fall back to a
slug such as `get_api_ping`.

## FastAPI apps

FastAPI is built on Starlette, so `fastbridge.starlette.bridge` also accepts a FastAPI
app, but it then infers inputs from the routes and **ignores FastAPI's OpenAPI schema**,
so query parameters and bodies become free-form. For a FastAPI app use
[`fastbridge.fastapi.bridge`](fastapi.md), which reads the schema.

!!! note "Existing code keeps working"
    Version 0.1.0 documented `from fastbridge.fastapi import bridge` for plain Starlette
    apps too. That import still works for them, with the same behaviour as
    `fastbridge.starlette.bridge`.

## Tested against

Starlette 0.36.3 to 1.10. See [Compatibility](compatibility.md).
