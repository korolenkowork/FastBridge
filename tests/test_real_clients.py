"""Run the official MCP SDK client and python-utcp against a live server.

The unit tests parse our own output; these prove real clients accept it. They
skip when the clients (or uvicorn/FastAPI) are not installed. The library never
imports any of them.
"""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")
pytest.importorskip("mcp")
pytest.importorskip("utcp")
pytest.importorskip("utcp_http")

import uvicorn
from fastapi import FastAPI, Header, HTTPException
from mcp import ClientSession
from pydantic import BaseModel
from utcp.utcp_client import UtcpClient

from fastbridge.fastapi import bridge

try:  # the SDK renamed its transport between 1.x and 2.x
    from mcp.client.streamable_http import streamable_http_client as http_transport
except ImportError:  # pragma: no cover
    from mcp.client.streamable_http import streamablehttp_client as http_transport


class NewItem(BaseModel):
    title: str
    price: float = 0


def make_app() -> FastAPI:
    app = FastAPI()
    items = {1: {"id": 1, "title": "pen", "price": 1.5}}

    @app.get("/items/{item_id}")
    def get_item(item_id: int):
        """Fetch one item by id."""
        if item_id not in items:
            raise HTTPException(404, "no such item")
        return items[item_id]

    @app.post("/items")
    def create_item(item: NewItem):
        """Create an item."""
        items[len(items) + 1] = {"id": len(items) + 1, **item.model_dump()}
        return items[len(items)]

    @app.get("/me")
    def me(authorization: str = Header(...)):
        """Return the caller."""
        if authorization != "Bearer secret":
            raise HTTPException(403, "bad token")
        return {"user": "ihor"}

    bridge(app)
    return app


@pytest.fixture(scope="module")
def base_url():
    server = uvicorn.Server(uvicorn.Config(make_app(), host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, "uvicorn did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def _attr(obj, snake, camel):
    return getattr(obj, snake) if hasattr(obj, snake) else getattr(obj, camel)


def test_official_mcp_client(base_url):
    async def go():
        async with http_transport(base_url + "/mcp") as streams, ClientSession(*streams[:2]) as session:
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert set(tools) == {"get_item", "create_item", "me"}

            ok = await session.call_tool("get_item", {"item_id": 1})
            assert _attr(ok, "is_error", "isError") is False
            assert '"pen"' in ok.content[0].text

            created = await session.call_tool("create_item", {"title": "ink", "price": 3})
            assert _attr(created, "is_error", "isError") is False

            missing = await session.call_tool("get_item", {"item_id": 99})
            assert _attr(missing, "is_error", "isError") is True
            assert "404" in missing.content[0].text

    asyncio.run(go())


def test_python_utcp_client(base_url):
    async def go():
        client = await UtcpClient.create(
            config={
                "manual_call_templates": [
                    {"name": "shop", "call_template_type": "http", "http_method": "GET", "url": base_url + "/utcp"}
                ]
            }
        )
        tools = await client.search_tools("", limit=20)
        names = {t.name for t in tools}
        assert {"shop.get_item", "shop.create_item", "shop.me"} <= names
        assert (await client.call_tool("shop.get_item", {"item_id": 1}))["title"] == "pen"
        created = await client.call_tool("shop.create_item", {"body": {"title": "ink", "price": 3}})
        assert created["title"] == "ink"

    asyncio.run(go())
