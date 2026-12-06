"""UTCP manual and a minimal stateless MCP (Streamable HTTP, JSON responses)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from . import __version__
from .codemode import RUN_TOOL, SEARCH_TOOL, CodeError, Limits, meta_tools, run_code, search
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


def _text_result(payload: Any, is_error: bool = False) -> dict:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    result: dict = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if isinstance(payload, dict) and not is_error:
        result["structuredContent"] = payload
    return result


async def _code_mode_call(name: str, args: dict, tools: list[ToolSpec], call, limits: Limits | None) -> dict:
    if name == SEARCH_TOOL:
        limit = args.get("limit", 20)
        found = search(tools, str(args.get("query") or ""), limit if isinstance(limit, int) else 20)
        return _text_result({"tools": found})
    code = args.get("code")
    if not isinstance(code, str):
        return _text_result("Error: 'code' must be a string", True)
    try:
        return _text_result(await run_code(code, tools, call, limits))
    except CodeError as e:
        where = f" (line {e.line})" if e.line else ""
        return _text_result(f"Error{where}: {e.message}", True)


async def mcp_handle(
    tools: list[ToolSpec],
    msg: dict,
    call: Callable[[ToolSpec, dict], Awaitable[Any]],
    *,
    code_mode: bool | str = False,
    limits: Limits | None = None,
) -> dict | None:
    """Handle one MCP JSON-RPC message.

    Supports ``initialize``, ``ping``, ``tools/list`` and ``tools/call``.

    Args:
        tools: The discovered tools.
        msg: The decoded JSON-RPC request.
        call: Async ``call(tool, args)`` supplied by the framework adapter. It
            returns the endpoint's decoded response and raises
            :class:`~fastbridge.executor.ToolError` on an HTTP error.
        code_mode: ``False`` serves the tools as they are. ``True`` also adds the
            Code Mode tools ``fastbridge_search`` and ``fastbridge_run_code``.
            ``"only"`` serves just those two; endpoints are then reachable only
            from inside a script. See :mod:`fastbridge.codemode`.
        limits: Resource limits for Code Mode scripts.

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
        listed = (
            []
            if code_mode == "only"
            else [{"name": t.name, "description": t.description, "inputSchema": t.input_schema()} for t in tools]
        )
        if code_mode:
            listed += meta_tools(tools)
        return {"jsonrpc": "2.0", "id": id_, "result": {"tools": listed}}
    if method == "tools/call":
        name = str(params.get("name"))
        args = params.get("arguments") or {}
        if code_mode and name in (SEARCH_TOOL, RUN_TOOL):
            return {"jsonrpc": "2.0", "id": id_, "result": await _code_mode_call(name, args, tools, call, limits)}
        tool = None if code_mode == "only" else {t.name: t for t in tools}.get(name)
        if tool is None:
            return _err(id_, -32602, f"Unknown tool: {name}")
        try:
            result = _text_result(await call(tool, args))
        except ToolError as e:  # tool-level failure, not protocol failure
            result = _text_result({"status": e.status, "error": e.payload}, True)
        return {"jsonrpc": "2.0", "id": id_, "result": result}
    return _err(id_, -32601, f"Method not found: {method}")
