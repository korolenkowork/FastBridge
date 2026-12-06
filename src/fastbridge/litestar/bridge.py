from __future__ import annotations

import json
from collections.abc import Iterable
from typing import TypeVar

from litestar import Litestar, Request, Response, get, post

from ..auth import Auth, AuthError, AuthRequest, authenticate, check_auth, unauthorized_headers
from ..codemode import check_code_mode
from ..executor import invoke
from ..protocols import FORWARD_HEADERS, is_json_content_type, mcp_handle, utcp_manual
from ..selection import check_mode, normalize_patterns, select
from .discovery import discover

AppT = TypeVar("AppT", bound=Litestar)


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
    """Add `/mcp` and `/utcp` to a Litestar app.

    Discovery is lazy (it runs on every request), so endpoints registered after
    this call are exposed too.

    Args:
        app: The application to bridge.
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
        from fastbridge.litestar import bridge
        bridge(app)
        ```
    """
    check_mode(mode)
    check_code_mode(code_mode)
    auth = check_auth(auth)
    include, exclude = normalize_patterns(include), normalize_patterns(exclude)
    own = {mcp_path, utcp_path}

    def tools():
        return select(discover(app, mode="all", exclude_paths=own), mode=mode, include=include, exclude=exclude)

    async def login(request: Request):
        """-> (Session, None), or (None, the 401/403 response)."""
        result = await authenticate(
            auth,
            AuthRequest(
                headers={k.lower(): v for k, v in request.headers.items()},
                method=request.method,
                path=request.url.path,
                query=dict(request.query_params),
                client=request.client.host if request.client else None,
            ),
        )
        if isinstance(result, AuthError):
            return None, Response(
                {"error": result.message}, status_code=result.status, headers=unauthorized_headers(result)
            )
        return result, None

    @get(utcp_path, name="fastbridge_utcp", include_in_schema=False)
    async def utcp(request: Request) -> Response:
        session, denied = await login(request)
        if denied:
            return denied
        return Response(utcp_manual(session.visible(tools()), str(request.base_url)))

    @post(mcp_path, name="fastbridge_mcp", include_in_schema=False, status_code=200)
    async def mcp(request: Request) -> Response:
        session, denied = await login(request)
        if denied:
            return denied
        if not is_json_content_type(request.headers.get("content-type", "")):
            return Response({"error": "Content-Type must be application/json"}, status_code=415)
        try:
            msg = json.loads(await request.body())
        except ValueError:
            return Response(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, status_code=400
            )
        fwd = session.upstream({k: v for k, v in request.headers.items() if k in FORWARD_HEADERS})

        async def call(tool, args):
            return await invoke(app, tool, args, fwd)

        reply = await mcp_handle(session.visible(tools()), msg, call, code_mode=code_mode)
        return Response(None, status_code=202) if reply is None else Response(reply)

    app.register(utcp)
    app.register(mcp)
    return app
