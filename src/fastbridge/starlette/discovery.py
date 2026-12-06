"""Discover tools from a Starlette app by walking its routes.

Starlette has no schema, so everything is inferred from the route. Frameworks built
on Starlette can plug in what they know through two optional hooks: an OpenAPI
document to enrich the inferred schemas from, and a function that expands route
objects that Starlette itself does not understand.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Collection, Iterable, Iterator
from typing import Any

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

Expand = Callable[[Any], "Iterable[Any] | None"]


def _walk(routes: Iterable[Any], prefix: str = "", expand: Expand | None = None) -> Iterator[tuple[str, Any]]:
    for r in routes:
        expanded = expand(r) if expand else None
        if expanded is not None:
            for ctx in expanded:
                if getattr(ctx, "path_format", None) is not None and getattr(ctx, "endpoint", None) is not None:
                    yield prefix + ctx.path_format, ctx
        elif isinstance(r, Mount):
            yield from _walk(getattr(r, "routes", []) or [], prefix + r.path, expand)
        elif isinstance(r, Route):
            yield prefix + r.path_format, r  # "{id:int}" -> "{id}"


def _from_starlette(route: Any, method: str) -> tuple[list[Param], dict | None, bool]:
    params = [
        Param(
            name,
            "path",
            dict(_CONVERTOR_SCHEMA.get(type(c).__name__.replace("Convertor", "").lower(), {"type": "string"})),
            True,
        )
        for name, c in route.param_convertors.items()
    ]
    body = {"type": "object", "description": "JSON request body"} if method in _BODY_METHODS else None
    return params, body, False


def discover(
    app: Any,
    *,
    mode: str = "all",
    exclude_paths: Collection[str] = (),
    spec: dict | None = None,
    expand: Expand | None = None,
) -> list[ToolSpec]:
    """Find the tools an app exposes.

    Args:
        app: A Starlette application.
        mode: ``"all"`` or ``"opt-in"``.
        exclude_paths: Paths that are never exposed (the bridge's own routes, docs).
        spec: An OpenAPI document to take schemas from, for frameworks that have one.
            Routes it does not describe fall back to inference from the route.
        expand: Called for every route; return its effective routes if it is a kind
            Starlette does not understand, or ``None`` to use Starlette's own handling.

    Returns:
        One :class:`~fastbridge.ir.ToolSpec` per exposed route and method.
    """
    paths = (spec or {}).get("paths", {})
    components = (spec or {}).get("components", {}).get("schemas", {})
    skip = set(exclude_paths)

    tools: list[ToolSpec] = []
    seen: set[str] = set()
    for path, route in _walk(app.routes, expand=expand):
        if path in skip:
            continue
        endpoint = route.endpoint
        target = getattr(endpoint, "__func__", endpoint)
        if getattr(target, "__fastbridge_hidden__", False):
            continue
        marked = bool(getattr(target, "__fastbridge__", False))
        if mode == "opt-in" and not marked:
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
            tools.append(ToolSpec(name, doc, method, path, params, body, req, free_query=op is None, marked=marked))
    return tools
