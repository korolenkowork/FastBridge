# Getting started

## Install

Pick the extra for your framework. The core only needs `httpx`; the extra brings
the framework itself if you do not already have it.

### pip

```bash
pip install "fastbridge[fastapi]"     # FastAPI
pip install "fastbridge[starlette]"   # plain Starlette
pip install "fastbridge[django]"      # Django
pip install "fastbridge[litestar]"    # Litestar
pip install "fastbridge[flask]"       # Flask
```

### poetry

```bash
poetry add "fastbridge[fastapi]"
```

### uv

```bash
uv add "fastbridge[fastapi]"
```

Python 3.10 or newer. The tested range of each framework is in
[compatibility](compatibility.md).

## 1. Bridge your app

=== "FastAPI"

    ```python
    from fastapi import FastAPI
    from fastbridge.fastapi import bridge

    app = FastAPI()


    @app.get("/items/{item_id}")
    def get_item(item_id: int, verbose: bool = False):
        """Fetch one item by id."""
        return {"id": item_id, "verbose": verbose}


    bridge(app)
    ```

=== "Starlette"

    ```python
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from fastbridge.starlette import bridge


    async def get_item(request):
        """Fetch one item by id."""
        return JSONResponse({"id": request.path_params["item_id"]})


    app = Starlette(routes=[Route("/items/{item_id:int}", get_item, name="get_item")])
    bridge(app)
    ```

=== "Django"

    ```python
    # settings.py
    INSTALLED_APPS = [
        # ...
        "fastbridge.django",
    ]
    ```

    That is the whole setup. No view or URL changes.

=== "Litestar"

    ```python
    from litestar import Litestar, get
    from fastbridge.litestar import bridge


    @get("/items/{item_id:int}")
    async def get_item(item_id: int) -> dict:
        """Fetch one item by id."""
        return {"id": item_id}


    app = Litestar([get_item])
    bridge(app)
    ```

=== "Flask"

    ```python
    from flask import Flask
    from fastbridge.flask import bridge

    app = Flask(__name__)


    @app.get("/items/<int:item_id>")
    def get_item(item_id):
        """Fetch one item by id."""
        return {"id": item_id}


    bridge(app)
    ```

The framework-specific pages cover [FastAPI](fastapi.md), [Starlette](starlette.md),
[Flask](flask.md), [Django](django.md) and [Litestar](litestar.md) in detail.

## 2. Look at what was generated

Run the app and ask it directly. (The examples below use port 8000.)

```bash
# UTCP: one GET returns a manual
curl -s localhost:8000/utcp

# MCP: JSON-RPC over POST
curl -s localhost:8000/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

Call a tool the way a model would:

```bash
curl -s localhost:8000/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call",
       "params":{"name":"get_item","arguments":{"item_id":1}}}'
```

!!! note "`Content-Type: application/json` is required"
    `/mcp` answers `415` to anything else. That is deliberate; see
    [Security](security.md).

## 3. Connect a real client

### MCP

With the official [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk):

```python
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main():
    async with streamable_http_client("http://localhost:8000/mcp") as streams:
        async with ClientSession(*streams[:2]) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            print([t.name for t in tools])
            result = await session.call_tool("get_item", {"item_id": 1})
            print(result.content[0].text)


asyncio.run(main())
```

!!! note
    Version 1.x of the SDK names the transport `streamablehttp_client`; 2.x
    renamed it to `streamable_http_client`, as above. FastBridge was verified
    with 2.3.0.

### UTCP

With [python-utcp](https://github.com/universal-tool-calling-protocol/python-utcp)
(`pip install utcp utcp-http`):

```python
import asyncio
from utcp.utcp_client import UtcpClient


async def main():
    client = await UtcpClient.create(
        config={
            "manual_call_templates": [
                {
                    "name": "shop",
                    "call_template_type": "http",
                    "http_method": "GET",
                    "url": "http://localhost:8000/utcp",
                },
            ]
        }
    )
    tools = await client.search_tools("", limit=20)
    print([t.name for t in tools])  # ['shop.get_item', ...]
    print(await client.call_tool("shop.get_item", {"item_id": 1}))


asyncio.run(main())
```

Only the official MCP SDK and `python-utcp` have been tried so far. Other
clients that speak Streamable HTTP MCP or UTCP's HTTP call template should work,
but that is not verified here.

## Next

- [How it works](how-it-works.md) explains what was just generated.
- [Choosing what is exposed](exposure.md) is the next thing to read before this
  goes anywhere real: by default **every** endpoint becomes a tool.
