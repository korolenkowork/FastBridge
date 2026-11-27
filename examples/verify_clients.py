"""Verify a running example with the official MCP SDK client and the python-utcp client.
Usage: python examples/verify_clients.py http://127.0.0.1:8001"""

import asyncio
import json
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from utcp.utcp_client import UtcpClient

BASE = sys.argv[1].rstrip("/")
NEW = {"title": "ink", "price": 3}


async def verify_mcp():
    print("== MCP (official SDK) ==")
    async with streamable_http_client(BASE + "/mcp") as streams, ClientSession(*streams[:2]) as s:
        await s.initialize()
        tools = {t.name: t for t in (await s.list_tools()).tools}
        print("tools:", sorted(tools))
        for label, name, args in [
            ("get", "get_item", {"item_id": 1}),
            # object bodies are flattened by FastAPI's schema, nested under "body" otherwise
            (
                "create",
                "create_item",
                NEW if "body" not in tools["create_item"].input_schema["properties"] else {"body": NEW},
            ),
            ("missing", "get_item", {"item_id": 99}),
        ]:
            res = await s.call_tool(name, args)
            print(f"{label}: isError={res.is_error} {res.content[0].text}")


async def verify_utcp():
    print("== UTCP (python-utcp) ==")
    client = await UtcpClient.create(
        config={
            "manual_call_templates": [
                {"name": "shop", "call_template_type": "http", "http_method": "GET", "url": BASE + "/utcp"}
            ]
        }
    )
    tools = await client.search_tools("", limit=20)
    print("tools:", sorted(t.name for t in tools))
    name = next(t.name for t in tools if t.name.endswith("get_item"))
    print(name, "->", json.dumps(await client.call_tool(name, {"item_id": 1})))
    name = next((t.name for t in tools if t.name.endswith("create_item")), None)
    if name:
        print(name, "->", json.dumps(await client.call_tool(name, {"body": NEW})))
    else:
        print("create_item not in UTCP manual (CSRF-protected POST: MCP only)")


asyncio.run(verify_mcp())
asyncio.run(verify_utcp())
