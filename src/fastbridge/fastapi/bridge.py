from __future__ import annotations

from collections.abc import Iterable
from typing import TypeVar

from starlette.applications import Starlette

from ..auth import Auth
from ..starlette.bridge import install
from .discovery import discover

AppT = TypeVar("AppT", bound=Starlette)  # FastAPI is a Starlette subclass


def bridge(
    app: AppT,
    *,
    mode: str = "all",
    include: Iterable[str] | str = (),
    exclude: Iterable[str] | str = (),
    code_mode: bool | str = False,
    auth: Auth | None = None,
    mcp_path: str = "/mcp",
    utcp_path: str = "/utcp",
) -> AppT:
    """Add `/mcp` and `/utcp` to a FastAPI app.

    Tool inputs come from the app's OpenAPI schema, so they are as precise as your
    type hints. Discovery is lazy (it runs on every request), so endpoints
    registered after this call are exposed too.

    Plain Starlette apps also work here, but :func:`fastbridge.starlette.bridge` is
    the natural entry point for those.

    Args:
        app: The FastAPI application to bridge.
        mode: ``"all"`` exposes every endpoint except those marked ``@hidden`` or
            matched by ``exclude``. ``"opt-in"`` exposes only endpoints marked
            ``@tool`` or matched by ``include``.
        include: Patterns for endpoints to expose in ``"opt-in"`` mode, for code
            you cannot decorate. A pattern is a glob tested against the tool
            name, the path, or ``"METHOD /path"``: ``"get_item"``,
            ``"/items/*"``, ``"GET /items/{item_id}"``.
        exclude: Patterns (same form) for endpoints to hide in either mode.
            ``@hidden`` does the same from the endpoint's side.
        code_mode: ``True`` also offers ``fastbridge_search`` and
            ``fastbridge_run_code`` over MCP, so the model can script many calls.
            ``"only"`` offers just those two. Scripts can call exactly the
            endpoints that are exposed. UTCP is unaffected.
        auth: An :class:`~fastbridge.auth.Auth` that protects ``/mcp`` and
            ``/utcp``, such as :class:`~fastbridge.auth.TokenAuth`. Without it
            both are open. Tools the caller is not allowed to use are hidden
            from them, including inside Code Mode scripts.
        mcp_path: Where to serve the MCP endpoint (``POST``).
        utcp_path: Where to serve the UTCP manual (``GET``).

    Returns:
        ``app``, so the call can be chained.

    Raises:
        ValueError: If ``mode`` is not ``"all"`` or ``"opt-in"``, or ``code_mode``
            is not ``False``, ``True`` or ``"only"``.

    Example:
        ```python
        from fastbridge.fastapi import bridge
        bridge(app)
        ```
    """
    return install(
        app,
        discover,
        mode=mode,
        include=include,
        exclude=exclude,
        code_mode=code_mode,
        auth=auth,
        mcp_path=mcp_path,
        utcp_path=utcp_path,
    )
