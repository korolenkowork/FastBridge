from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TypeVar

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from ..auth import Auth, AuthError, AuthRequest, authenticate, check_auth, unauthorized_headers
from ..codemode import check_code_mode
from ..executor import invoke
from ..ir import ToolSpec
from ..protocols import FORWARD_HEADERS, is_json_content_type, mcp_handle, utcp_manual
from ..selection import check_mode, normalize_patterns, select
from .discovery import discover

AppT = TypeVar("AppT", bound=Starlette)

DiscoverFn = Callable[..., list[ToolSpec]]


def install(
    app: AppT,
    discover_fn: DiscoverFn,
    *,
    mode: str = "all",
    include: Iterable[str] | str = (),
    exclude: Iterable[str] | str = (),
    code_mode: bool | str = False,
    auth: Auth | None = None,
    mcp_path: str = "/mcp",
    utcp_path: str = "/utcp",
) -> AppT:
    """Add the MCP and UTCP routes to a Starlette-based app, finding tools with ``discover_fn``.

    This is what :func:`bridge` calls, and what frameworks built on Starlette (such as
    FastAPI) call with their own ``discover_fn``. It is not part of the public API for
    applications.

    Args:
        app: The application to bridge.
        discover_fn: ``discover_fn(app, mode=..., exclude_paths=...)`` returning tools.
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
        mcp_path: Where to serve the MCP endpoint.
        utcp_path: Where to serve the UTCP manual.

    Returns:
        ``app``.

    Raises:
        ValueError: If ``mode`` is not ``"all"`` or ``"opt-in"``, or ``code_mode``
            is not ``False``, ``True`` or ``"only"``.
    """
    check_mode(mode)
    check_code_mode(code_mode)
    auth = check_auth(auth)
    include, exclude = normalize_patterns(include), normalize_patterns(exclude)
    own = {mcp_path, utcp_path}

    def tools() -> list[ToolSpec]:
        # Discover everything not hidden, then let `select` apply mode/include/exclude.
        return select(discover_fn(app, mode="all", exclude_paths=own), mode=mode, include=include, exclude=exclude)

    async def login(request: Request):
        """-> (Session, None), or (None, the 401/403 response)."""
        result = await authenticate(
            auth,
            AuthRequest(
                headers=dict(request.headers),
                method=request.method,
                path=request.url.path,
                query=dict(request.query_params),
                client=request.client.host if request.client else None,
            ),
        )
        if isinstance(result, AuthError):
            return None, JSONResponse({"error": result.message}, result.status, unauthorized_headers(result))
        return result, None

    async def utcp(request: Request):
        session, denied = await login(request)
        if denied:
            return denied
        return JSONResponse(utcp_manual(session.visible(tools()), str(request.base_url)))

    async def mcp(request: Request):
        session, denied = await login(request)
        if denied:
            return denied
        if not is_json_content_type(request.headers.get("content-type", "")):
            return JSONResponse({"error": "Content-Type must be application/json"}, 415)
        try:
            msg = await request.json()
        except ValueError:
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, 400
            )
        fwd = session.upstream({k: v for k, v in request.headers.items() if k in FORWARD_HEADERS})

        async def call(tool, args):
            return await invoke(app, tool, args, fwd)

        reply = await mcp_handle(session.visible(tools()), msg, call, code_mode=code_mode)
        return Response(status_code=202) if reply is None else JSONResponse(reply)

    app.router.routes.append(Route(utcp_path, utcp, methods=["GET"], include_in_schema=False))
    app.router.routes.append(Route(mcp_path, mcp, methods=["POST"], include_in_schema=False))
    return app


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
    """Add `/mcp` and `/utcp` to a plain Starlette app.

    Discovery is lazy (it runs on every request), so routes added after this call
    are exposed too. Schemas are inferred from the routes; for a FastAPI app use
    :func:`fastbridge.fastapi.bridge`, which reads FastAPI's OpenAPI schema instead.

    Args:
        app: The Starlette application to bridge.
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
        from fastbridge.starlette import bridge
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
