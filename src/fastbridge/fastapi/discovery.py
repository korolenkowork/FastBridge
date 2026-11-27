"""Discover tools from a Starlette app. FastAPI is Starlette, so it uses this too;
when the app can produce an OpenAPI document we enrich the schemas from it."""

from __future__ import annotations

import inspect
from collections.abc import Collection, Iterator

from starlette.routing import Mount, Route

from ..ir import Param, ToolSpec
from ..naming import slug
from ..openapi import from_openapi

_CONVERTOR_SCHEMA = {
    "integer": {"type": "integer"},  # keyed by convertor class name minus "Convertor"
    "float": {"type": "number"},
    "uuid": {"type": "string", "format": "uuid"},
    "path": {"type": "string"},
    "string": {"type": "string"},
}
_BODY_METHODS = {"POST", "PUT", "PATCH"}
_SKIP_METHODS = {"HEAD", "OPTIONS"}


def _included_router_routes(route) -> list:
    """Expand a FastAPI ``_IncludedRouter`` into its effective routes.

    Recent FastAPI versions no longer flatten ``include_router`` into ``app.routes``;
    they keep a lazy wrapper instead. ``iter_route_contexts`` is the function FastAPI
    itself uses to expand it (for OpenAPI), and each context behaves like a route:
    it has ``path_format``, ``endpoint``, ``methods`` and ``name``. Older versions
    flatten routers and never produce the wrapper, so this is never reached there.
    """
    try:
        from fastapi.routing import iter_route_contexts
    except ImportError:  # pragma: no cover - only without FastAPI, where no wrapper exists
        return []
    return list(iter_route_contexts([route]))


def _walk(routes, prefix: str = "") -> Iterator[tuple[str, Route]]:
    for r in routes:
        if type(r).__name__ == "_IncludedRouter":
            for ctx in _included_router_routes(r):
                if getattr(ctx, "path_format", None) is not None and getattr(ctx, "endpoint", None) is not None:
                    yield prefix + ctx.path_format, ctx
        elif isinstance(r, Mount):
            yield from _walk(getattr(r, "routes", []) or [], prefix + r.path)
        elif isinstance(r, Route):
            yield prefix + r.path_format, r  # "{id:int}" -> "{id}"


def _from_starlette(route: Route, methods: str) -> tuple[list[Param], dict | None, bool]:
    params = [
        Param(
            name,
            "path",
            dict(_CONVERTOR_SCHEMA.get(type(c).__name__.replace("Convertor", "").lower(), {"type": "string"})),
            True,
        )
        for name, c in route.param_convertors.items()
    ]
    body = {"type": "object", "description": "JSON request body"} if methods in _BODY_METHODS else None
    return params, body, False


def discover(app, *, mode: str = "all", exclude_paths: Collection[str] = ()) -> list[ToolSpec]:
    spec = {}
    if hasattr(app, "openapi"):  # FastAPI
        try:
            spec = app.openapi()
        except Exception:  # broken schema must not break discovery
            spec = {}
    paths = spec.get("paths", {})
    components = spec.get("components", {}).get("schemas", {})
    skip = set(exclude_paths) | {
        getattr(app, a, None) for a in ("openapi_url", "docs_url", "redoc_url", "swagger_ui_oauth2_redirect_url")
    }

    tools: list[ToolSpec] = []
    seen: set[str] = set()
    for path, route in _walk(app.routes):
        if path in skip:
            continue
        endpoint = route.endpoint
        target = getattr(endpoint, "__func__", endpoint)
        if getattr(target, "__fastbridge_hidden__", False):
            continue
        if mode == "opt-in" and not getattr(target, "__fastbridge__", False):
            continue
        methods = sorted((route.methods or set()) - _SKIP_METHODS)
        for method in methods:
            op = paths.get(path, {}).get(method.lower())
            params, body, req = from_openapi(op, components) if op else _from_starlette(route, method)
            doc = (op or {}).get("description") or (op or {}).get("summary") or inspect.getdoc(target) or ""
            name = route.name if len(methods) == 1 else f"{route.name}_{method.lower()}"
            if not name or name in seen:
                name = slug(method, path)
            seen.add(name)
            tools.append(ToolSpec(name, doc, method, path, params, body, req, free_query=op is None))
    return tools
