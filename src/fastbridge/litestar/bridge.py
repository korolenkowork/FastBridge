from __future__ import annotations

import json
from typing import TypeVar

from litestar import Litestar, Request, Response, get, post

from ..executor import invoke
from ..protocols import FORWARD_HEADERS, is_json_content_type, mcp_handle, utcp_manual
from .discovery import discover

AppT = TypeVar("AppT", bound=Litestar)


def bridge(app: AppT, *, mode: str = "all", mcp_path: str = "/mcp", utcp_path: str = "/utcp") -> AppT:
    """Add `/mcp` and `/utcp` to a Litestar app.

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
        from fastbridge.litestar import bridge
        bridge(app)
        ```
    """
    if mode not in ("all", "opt-in"):
        raise ValueError("mode must be 'all' or 'opt-in'")
    own = {mcp_path, utcp_path}

    def tools():
        return discover(app, mode=mode, exclude_paths=own)

    @get(utcp_path, name="fastbridge_utcp", include_in_schema=False)
    async def utcp(request: Request) -> Response:
        return Response(utcp_manual(tools(), str(request.base_url)))

    @post(mcp_path, name="fastbridge_mcp", include_in_schema=False, status_code=200)
    async def mcp(request: Request) -> Response:
        if not is_json_content_type(request.headers.get("content-type", "")):
            return Response({"error": "Content-Type must be application/json"}, status_code=415)
        try:
            msg = json.loads(await request.body())
        except ValueError:
            return Response(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, status_code=400
            )
        fwd = {k: v for k, v in request.headers.items() if k in FORWARD_HEADERS}

        async def call(tool, args):
            return await invoke(app, tool, args, fwd)

        reply = await mcp_handle(tools(), msg, call)
        return Response(None, status_code=202) if reply is None else Response(reply)

    app.register(utcp)
    app.register(mcp)
    return app
