from __future__ import annotations

from typing import TypeVar

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from ..executor import invoke
from ..protocols import FORWARD_HEADERS, is_json_content_type, mcp_handle, utcp_manual
from .discovery import discover

AppT = TypeVar("AppT", bound=Starlette)  # FastAPI is a Starlette subclass


def bridge(app: AppT, *, mode: str = "all", mcp_path: str = "/mcp", utcp_path: str = "/utcp") -> AppT:
    """Add `/mcp` and `/utcp` to a FastAPI or Starlette app.

    Discovery is lazy (it runs on every request), so endpoints registered after
    this call are exposed too.

    Args:
        app: The application to bridge.
        mode: ``"all"`` exposes every endpoint except those marked
            ``@hidden``. ``"opt-in"`` exposes only endpoints marked ``@tool``.
        mcp_path: Where to serve the MCP endpoint (``POST``).
        utcp_path: Where to serve the UTCP manual (``GET``).

    Returns:
        ``app``, so the call can be chained.

    Raises:
        ValueError: If ``mode`` is not ``"all"`` or ``"opt-in"``.

    Example:
        ```python
        from fastbridge.fastapi import bridge
        bridge(app)
        ```
    """
    if mode not in ("all", "opt-in"):
        raise ValueError("mode must be 'all' or 'opt-in'")
    own = {mcp_path, utcp_path}

    def tools():
        return discover(app, mode=mode, exclude_paths=own)

    async def utcp(request: Request):
        return JSONResponse(utcp_manual(tools(), str(request.base_url)))

    async def mcp(request: Request):
        if not is_json_content_type(request.headers.get("content-type", "")):
            return JSONResponse({"error": "Content-Type must be application/json"}, 415)
        try:
            msg = await request.json()
        except ValueError:
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, 400
            )
        fwd = {k: v for k, v in request.headers.items() if k in FORWARD_HEADERS}

        async def call(tool, args):
            return await invoke(app, tool, args, fwd)

        reply = await mcp_handle(tools(), msg, call)
        return Response(status_code=202) if reply is None else JSONResponse(reply)

    app.router.routes.append(Route(utcp_path, utcp, methods=["GET"], include_in_schema=False))
    app.router.routes.append(Route(mcp_path, mcp, methods=["POST"], include_in_schema=False))
    return app
