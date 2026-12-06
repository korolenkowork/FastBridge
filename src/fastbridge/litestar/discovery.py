"""Discover tools from a Litestar app: walk the route handlers, enrich from its generated OpenAPI."""

from __future__ import annotations

import inspect
from collections.abc import Collection

from litestar.routes import HTTPRoute

from ..ir import Param, ToolSpec
from ..naming import slug
from ..openapi import from_openapi

_SKIP_METHODS = {"HEAD", "OPTIONS"}
_BODY_METHODS = {"POST", "PUT", "PATCH"}
_PY_TYPES = {int: "integer", float: "number"}  # path parameter python type -> JSON Schema type


def _openapi(app) -> dict:
    try:
        return app.openapi_schema.to_schema()
    except Exception:  # openapi disabled or broken: fall back to route inference
        return {}


def discover(app, *, mode: str = "all", exclude_paths: Collection[str] = ()) -> list[ToolSpec]:
    spec = _openapi(app)
    paths = spec.get("paths", {})
    components = spec.get("components", {}).get("schemas", {})

    tools: list[ToolSpec] = []
    seen: set[str] = set()
    for route in app.routes:
        if not isinstance(route, HTTPRoute) or route.path_format in exclude_paths:
            continue
        for raw_method, (handler, _) in route.route_handler_map.items():
            method = str(getattr(raw_method, "value", raw_method)).upper()
            fn = handler.fn
            if method in _SKIP_METHODS:
                continue
            if getattr(fn, "__module__", "").startswith("litestar."):  # Litestar's own handlers (/schema, static)
                continue
            if getattr(fn, "__fastbridge_hidden__", False):
                continue
            marked = bool(getattr(fn, "__fastbridge__", False))
            if mode == "opt-in" and not marked:
                continue

            op = paths.get(route.path_format, {}).get(method.lower())
            if op:
                params, body, req = from_openapi(op, components)
                doc = op.get("description") or inspect.getdoc(fn) or ""
            else:
                params = [
                    Param(p.name, "path", {"type": _PY_TYPES.get(p.type, "string")}, True)
                    for p in route.path_parameters.values()
                ]
                body = {"type": "object", "description": "JSON request body"} if method in _BODY_METHODS else None
                req, doc = False, inspect.getdoc(fn) or ""

            name = handler.handler_name
            if not name or name in seen:
                name = slug(method, route.path_format)
            seen.add(name)
            tools.append(
                ToolSpec(name, doc, method, route.path_format, params, body, req, free_query=op is None, marked=marked)
            )
    return tools
