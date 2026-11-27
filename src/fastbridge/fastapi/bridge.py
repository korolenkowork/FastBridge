from __future__ import annotations

from typing import TypeVar

from starlette.applications import Starlette

from ..starlette.bridge import install
from .discovery import discover

AppT = TypeVar("AppT", bound=Starlette)  # FastAPI is a Starlette subclass


def bridge(app: AppT, *, mode: str = "all", mcp_path: str = "/mcp", utcp_path: str = "/utcp") -> AppT:
    """Add `/mcp` and `/utcp` to a FastAPI app.

    Tool inputs come from the app's OpenAPI schema, so they are as precise as your
    type hints. Discovery is lazy (it runs on every request), so endpoints
    registered after this call are exposed too.

    Plain Starlette apps also work here, but :func:`fastbridge.starlette.bridge` is
    the natural entry point for those.

    Args:
        app: The FastAPI application to bridge.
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
    return install(app, discover, mode=mode, mcp_path=mcp_path, utcp_path=utcp_path)
