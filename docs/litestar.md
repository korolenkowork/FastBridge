# Litestar

```bash
pip install "fastbridge[litestar]"
```

```python
from dataclasses import dataclass

from litestar import Litestar, get, post
from fastbridge.litestar import bridge


@dataclass
class NewItem:
    title: str
    price: float = 0


@get("/items/{item_id:int}")
async def get_item(item_id: int, verbose: bool = False) -> dict:
    """Fetch one item by id."""
    return {"id": item_id, "verbose": verbose}


@post("/items")
async def create_item(data: NewItem) -> dict:
    """Create an item."""
    return {"title": data.title}


app = Litestar([get_item, create_item])
bridge(app)
```

`bridge(app)` registers `/mcp` and `/utcp` as ordinary route handlers.

## What comes from OpenAPI

Litestar generates OpenAPI for every app, and FastBridge reads it, so Litestar
gets the same precision as FastAPI:

| | Source |
|---|---|
| Path and query parameters | the operation's `parameters` |
| Request body | `requestBody`, with the model reference inlined (tested with dataclasses) |
| Tool name | the handler's function name |
| Description | the handler's docstring |

## Routers and controllers

Handlers in a `Router` or `Controller` are found with their full path:

```python
class Shop(Controller):
    path = "/shop"

    @get("/ping")
    async def ping(self) -> dict:
        """Ping the shop."""
        return {"pong": True}


app = Litestar([Router("/v1", route_handlers=[Shop])])  # served at /v1/shop/ping
```

## Placement

Handlers registered after `bridge(app)` with `app.register(...)` are still
exposed, because discovery runs on every request.

## Always excluded

Handlers that ship inside Litestar itself, such as the `/schema/*` OpenAPI pages,
are never exposed, and neither are `/mcp` and `/utcp`.

## Marking endpoints

`@tool` and `@hidden` go below the route decorator:

```python
@get("/items/{item_id:int}")
@tool
async def get_item(item_id: int) -> dict: ...
```

See [Choosing what is exposed](exposure.md).

## Tested against

Litestar 2.4 to 2.25. See [Compatibility](compatibility.md).
