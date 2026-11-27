"""FastAPI-specific discovery: OpenAPI schemas, and routers included with ``include_router``.

The route walking itself is Starlette's (:mod:`fastbridge.starlette.discovery`); this
module only supplies what FastAPI adds on top.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Any

from ..ir import ToolSpec
from ..starlette.discovery import discover as starlette_discover

# FastAPI serves these itself; they are documentation, not endpoints.
_DOC_ATTRS = ("openapi_url", "docs_url", "redoc_url", "swagger_ui_oauth2_redirect_url")


def _expand_included_router(route: Any) -> Iterable[Any] | None:
    """Expand a FastAPI ``_IncludedRouter`` into its effective routes.

    Recent FastAPI versions no longer flatten ``include_router`` into ``app.routes``;
    they keep a lazy wrapper instead. ``iter_route_contexts`` is the function FastAPI
    itself uses to expand it (for OpenAPI), and each context behaves like a route:
    it has ``path_format``, ``endpoint``, ``methods`` and ``name``. Older versions
    flatten routers and never produce the wrapper, so this returns ``None`` there.

    Returns:
        The effective routes, or ``None`` if ``route`` is not an included router.
    """
    if type(route).__name__ != "_IncludedRouter":
        return None
    from fastapi.routing import iter_route_contexts

    return list(iter_route_contexts([route]))


def discover(app: Any, *, mode: str = "all", exclude_paths: Collection[str] = ()) -> list[ToolSpec]:
    """Find the tools a FastAPI app exposes, with schemas from its OpenAPI document.

    Also works on a plain Starlette app, where it falls back to inferring schemas.

    Args:
        app: A FastAPI (or Starlette) application.
        mode: ``"all"`` or ``"opt-in"``.
        exclude_paths: Paths that are never exposed.

    Returns:
        One :class:`~fastbridge.ir.ToolSpec` per exposed route and method.
    """
    spec: dict = {}
    if hasattr(app, "openapi"):
        try:
            spec = app.openapi()
        except Exception:  # broken schema must not break discovery
            spec = {}
    docs = {url for a in _DOC_ATTRS if isinstance(url := getattr(app, a, None), str)}
    return starlette_discover(
        app,
        mode=mode,
        exclude_paths={*exclude_paths, *docs},
        spec=spec,
        expand=_expand_included_router,
    )
