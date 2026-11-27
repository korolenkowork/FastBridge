"""UTCP manual and a minimal stateless MCP (Streamable HTTP, JSON responses)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from . import __version__
from .executor import ToolError
from .ir import ToolSpec

MCP_VERSION = "2025-06-18"
# Headers copied from the MCP request onto the tool's internal request.
FORWARD_HEADERS = ("authorization", "cookie", "x-api-key")


def is_json_content_type(value: str) -> bool:
    """Requiring application/json forces a CORS preflight, so other sites can't drive /mcp with a victim's cookies."""
    return value.split(";")[0].strip().lower() == "application/json"


# ---------------------------------------------------------------- UTCP ----
def utcp_manual(tools: list[ToolSpec], base_url: str) -> dict:
    """Build the UTCP manual served at ``/utcp``.

    Tools that a UTCP client could not call directly (``utcp_callable`` is
    false) are left out; they stay available over MCP.

    Args:
        tools: The discovered tools.
        base_url: Public base URL of the app, used to build each tool's URL.

    Returns:
        The manual as a JSON-serialisable dict.
    """
    base = base_url.rstrip("/")
    out = []
    for t in tools:
        if not t.utcp_callable:
            continue
        template = {"call_template_type": "http", "http_method": t.method, "url": base + t.path}
        if t.body:
            template["body_field"] = "body"
        out.append(
            {
                "name": t.name,
                "description": t.description,
                # UTCP sends the body as one field, so keep it nested here (no flattening).
                "inputs": t.input_schema(flatten_body=False, free_query=False),
                "tool_call_template": template,
            }
        )
    return {"utcp_version": "1.0.0", "manual_version": __version__, "tools": out}


# ----------------------------------------------------------------- MCP ----
def _err(id_, code, message):
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


async def mcp_handle(tools: list[ToolSpec], msg: dict, call: Callable[[ToolSpec, dict], Awaitable[Any]]) -> dict | None:
    """Handle one MCP JSON-RPC message.

    Supports ``initialize``, ``ping``, ``tools/list`` and ``tools/call``.

    Args:
        tools: The discovered tools.
        msg: The decoded JSON-RPC request.
        call: Async ``call(tool, args)`` supplied by the framework adapter. It
            returns the endpoint's decoded response and raises
            :class:`~fastbridge.executor.ToolError` on an HTTP error.

    Returns:
        The JSON-RPC response, or ``None`` for a notification.
    """
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _err(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    method, id_, params = msg["method"], msg.get("id"), msg.get("params") or {}
    if id_ is None:  # notification
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {
                "protocolVersion": params.get("protocolVersion", MCP_VERSION),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "fastbridge", "version": __version__},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {
                "tools": [
                    {"name": t.name, "description": t.description, "inputSchema": t.input_schema()} for t in tools
                ]
            },
        }
    if method == "tools/call":
        by_name = {t.name: t for t in tools}
        tool = by_name.get(str(params.get("name")))
        if tool is None:
            return _err(id_, -32602, f"Unknown tool: {params.get('name')}")
        try:
            payload, is_error = await call(tool, params.get("arguments") or {}), False
        except ToolError as e:  # tool-level failure, not protocol failure
            payload, is_error = {"status": e.status, "error": e.payload}, True
        text = payload if isinstance(payload, str) else json.dumps(payload)
        result = {"content": [{"type": "text", "text": text}], "isError": is_error}
        if isinstance(payload, dict) and not is_error:
            result["structuredContent"] = payload
        return {"jsonrpc": "2.0", "id": id_, "result": result}
    return _err(id_, -32601, f"Method not found: {method}")
