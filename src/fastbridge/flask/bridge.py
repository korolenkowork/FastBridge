from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable
from typing import Any, TypeVar

from flask import Flask, Response, request

from ..auth import Auth, AuthError, AuthRequest, authenticate, check_auth, unauthorized_headers
from ..codemode import check_code_mode
from ..executor import ToolError, fill_path, split_args
from ..protocols import FORWARD_HEADERS, is_json_content_type, mcp_handle, utcp_manual
from ..selection import check_mode, normalize_patterns, select
from .discovery import discover

AppT = TypeVar("AppT", bound=Flask)


def _json(payload: Any, status: int = 200, headers: dict | None = None) -> Response:
    return Response(json.dumps(payload), status=status, mimetype="application/json", headers=headers)


def _dispatch(app: Flask, tool, args: dict, fwd: dict, base_url: str):
    """Run the tool as a real request through the app's own WSGI stack (blocking)."""
    path_args, query, headers, body = split_args(tool, args)
    try:
        resp = app.test_client().open(
            fill_path(tool, path_args),
            method=tool.method,
            base_url=base_url,
            query_string=query,
            json=body,
            headers={**fwd, **{k: str(v) for k, v in headers.items()}},
        )
    except Exception as e:  # app.testing / PROPAGATE_EXCEPTIONS lets an unhandled error escape
        raise ToolError(500, f"{type(e).__name__}: {e}") from None
    payload = resp.get_json(silent=True) if resp.is_json else resp.get_data(as_text=True)
    if resp.status_code >= 400:
        raise ToolError(resp.status_code, payload)
    return payload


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
    """Add `/mcp` and `/utcp` to a Flask app.

    Flask declares no schemas, so tool inputs are inferred from the routes: typed path
    parameters from the converters, and a free-form ``query`` and ``body``. Discovery
    is lazy (it runs on every request), so routes and blueprints registered after this
    call are exposed too.

    A tool call is a real request through the app's own WSGI stack, so
    ``before_request`` hooks, error handlers, extensions and your authentication
    all run. It runs on the thread serving the MCP request.

    Args:
        app: The Flask application to bridge.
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
            ``"only"`` offers just those two. UTCP is unaffected.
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
        from fastbridge.flask import bridge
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

    def login():
        """-> (Session, None), or (None, the 401/403 response)."""
        result = asyncio.run(
            authenticate(
                auth,
                AuthRequest(
                    headers={k.lower(): v for k, v in request.headers.items()},
                    method=request.method,
                    path=request.path,
                    query=request.args.to_dict(),
                    client=request.remote_addr,
                ),
            )
        )
        if isinstance(result, AuthError):
            return None, _json({"error": result.message}, result.status, unauthorized_headers(result))
        return result, None

    def utcp():
        session, denied = login()
        if denied:
            return denied
        return _json(utcp_manual(session.visible(tools()), request.host_url))

    def mcp():
        session, denied = login()
        if denied:
            return denied
        if not is_json_content_type(request.headers.get("content-type", "")):
            return _json({"error": "Content-Type must be application/json"}, 415)
        try:
            msg = json.loads(request.get_data() or b"")
        except ValueError:
            return _json({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, 400)
        fwd = session.upstream({k.lower(): v for k, v in request.headers.items() if k.lower() in FORWARD_HEADERS})
        base_url = request.host_url

        async def call(tool, args):
            return await asyncio.to_thread(_dispatch, app, tool, args, fwd, base_url)

        reply = asyncio.run(mcp_handle(session.visible(tools()), msg, call, code_mode=code_mode))
        return Response(status=202) if reply is None else _json(reply)

    app.add_url_rule(utcp_path, endpoint="fastbridge_utcp", view_func=utcp, methods=["GET"])
    app.add_url_rule(mcp_path, endpoint="fastbridge_mcp", view_func=mcp, methods=["POST"])
    return app
