"""Discover tools from a Flask app by walking its URL map.

Flask has no schema, so inputs are inferred from the route: path converters become
typed path parameters, and the query string and JSON body stay free-form.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Collection

from ..ir import Param, ToolSpec
from ..naming import slug

_RULE_ARG = re.compile(r"<(?:([^:<>]+)(?:\([^)]*\))?:)?(\w+)>")  # <name>, <int:name>, <int(min=1):name>
_CONVERTOR_SCHEMA = {
    "int": {"type": "integer"},
    "float": {"type": "number"},
    "uuid": {"type": "string", "format": "uuid"},
    "path": {"type": "string"},
    "string": {"type": "string"},
    "any": {"type": "string"},
}
_BODY_METHODS = {"POST", "PUT", "PATCH"}
_SKIP_METHODS = {"HEAD", "OPTIONS"}


def _targets(view):
    """Objects a marker may live on: the view function and, for ``View.as_view()``, its class."""
    return [view, getattr(view, "view_class", None)]


def _doc(view, method: str) -> str:
    cls = getattr(view, "view_class", None)
    if cls is None:
        return inspect.getdoc(view) or ""
    return inspect.getdoc(getattr(cls, method.lower(), None)) or inspect.getdoc(cls) or ""


def discover(app, *, mode: str = "all", exclude_paths: Collection[str] = ()) -> list[ToolSpec]:
    """Find the tools a Flask app exposes.

    Args:
        app: A Flask application.
        mode: ``"all"`` or ``"opt-in"``.
        exclude_paths: Paths that are never exposed (the bridge's own routes).

    Returns:
        One :class:`~fastbridge.ir.ToolSpec` per exposed route and method.
    """
    tools: list[ToolSpec] = []
    seen: set[str] = set()
    for rule in app.url_map.iter_rules():
        view = app.view_functions.get(rule.endpoint)
        if view is None or rule.endpoint == "static" or rule.endpoint.endswith(".static"):
            continue
        params = [
            Param(name, "path", dict(_CONVERTOR_SCHEMA.get(conv or "string", {"type": "string"})), True)
            for conv, name in _RULE_ARG.findall(rule.rule)
        ]
        path = _RULE_ARG.sub(lambda m: "{" + m.group(2) + "}", rule.rule)
        if path in exclude_paths:
            continue
        marked = [t for t in _targets(view) if t is not None]
        if any(getattr(t, "__fastbridge_hidden__", False) for t in marked):
            continue
        is_marked = any(getattr(t, "__fastbridge__", False) for t in marked)
        if mode == "opt-in" and not is_marked:
            continue
        methods = sorted((rule.methods or set()) - _SKIP_METHODS)
        base = rule.endpoint.replace(".", "_")  # blueprint endpoints are "bp.name"
        for method in methods:
            name = base if len(methods) == 1 else f"{base}_{method.lower()}"
            if name in seen:
                name = slug(method, path)
            seen.add(name)
            body = {"type": "object", "description": "JSON request body"} if method in _BODY_METHODS else None
            tools.append(
                ToolSpec(name, _doc(view, method), method, path, list(params), body, free_query=True, marked=is_marked)
            )
    return tools
