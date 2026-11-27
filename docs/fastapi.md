# FastAPI

```bash
pip install "fastbridge[fastapi]"
```

```python
from fastapi import FastAPI
from fastbridge.fastapi import bridge

app = FastAPI()
bridge(app)
```

FastAPI is the best-covered framework, because it publishes a full OpenAPI schema
and FastBridge reads it.

`fastbridge.fastapi` is a thin layer over the [Starlette adapter](starlette.md): the
route walking is Starlette's, and this package adds the two things only FastAPI has,
**OpenAPI schemas** and **routers added with `include_router`**. On a FastAPI app,
use this entry point rather than `fastbridge.starlette.bridge`, which would ignore the
schema.

## What comes from OpenAPI

| | Source |
|---|---|
| Path, query and header parameters | the operation's `parameters`, with types, defaults and `required` |
| Request body | `requestBody`, with Pydantic model references inlined |
| Description | the operation `description`, else `summary`, else the docstring |
| Tool name | the function name |

```python
class NewItem(BaseModel):
    title: str
    price: float = 0


@app.post("/items")
def create_item(item: NewItem):
    """Create an item."""
```

becomes an MCP tool whose inputs are `title` (required) and `price`, merged into
the top level, and a UTCP tool with a nested `body` of the same shape.

## Placement

`bridge(app)` can go anywhere, before or after your routes: discovery runs on
every request, so routes added afterwards are still exposed.

```python
app = FastAPI()
bridge(app)  # fine here


@app.get("/late")  # still exposed
def late(): ...
```

## Routers and prefixes

Routes included with `app.include_router(router, prefix="/v1")` are found with
their full path, so the tool URL in UTCP and the internal call both use
`/v1/...`.

## Dependencies and auth

Dependencies run on every tool call, because each call is a real request.

```python
@app.get("/me")
def me(authorization: str = Header(...)): ...
```

Over MCP the `Authorization` header is forwarded from the MCP request. Over UTCP
the client sends it itself. In both cases a missing or wrong token produces the
same `4xx` your API returns to anyone else.

!!! tip "Headers show up as inputs"
    A declared header parameter such as `authorization` is listed as a tool
    input, as OpenAPI describes it. A model may therefore try to supply it as an
    argument. If you do not want that, authenticate with a dependency that reads
    the request rather than declaring the header as a parameter.

## Always excluded

`/openapi.json`, `/docs`, `/redoc` and the docs OAuth redirect route are never
exposed, and neither are `/mcp` and `/utcp` themselves.

## Marking endpoints

See [Choosing what is exposed](exposure.md). `@tool` and `@hidden` go below the
route decorator:

```python
@app.get("/items/{item_id}")
@tool
def get_item(item_id: int): ...
```

## Tested against

FastAPI 0.110 to 0.165. See [Compatibility](compatibility.md).
