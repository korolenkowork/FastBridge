"""Discover tools by walking Django's URL resolver (no schema exists, so we infer)."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator

from django.conf import settings
from django.urls import get_resolver
from django.urls.resolvers import RoutePattern, URLPattern, URLResolver

from ..ir import Param, ToolSpec
from ..naming import slug

_CONVERTOR_SCHEMA = {  # keyed by converter class name minus "Converter"
    "int": {"type": "integer"},
    "uuid": {"type": "string", "format": "uuid"},
}
_HTTP = ("get", "post", "put", "patch", "delete")
_BODY = {"POST", "PUT", "PATCH"}
_SAFE = {"GET", "HEAD", "OPTIONS"}
_UNSUPPORTED_REGEX = re.compile(r"[()\[\]*+?\\|]")


def _route_str(pattern) -> str | None:
    """Render a pattern as '/x/{name}/'; None if it can't be expressed (e.g. unnamed regex groups)."""
    s = str(pattern)
    if isinstance(pattern, RoutePattern):
        return re.sub(r"<(?:\w+:)?(\w+)>", r"{\1}", s)
    s = re.sub(r"\(\?P<(\w+)>[^)]*\)", r"{\1}", s).removeprefix("^").removesuffix("$").removesuffix("\\Z")
    return None if _UNSUPPORTED_REGEX.search(re.sub(r"\{\w+\}", "", s)) else s


def _walk(patterns, prefix: str = "", converters: dict | None = None) -> Iterator[tuple[str, URLPattern, dict]]:
    converters = converters or {}
    for p in patterns:
        if isinstance(p, URLResolver):
            if p.app_name == "admin":  # never expose the admin site
                continue
            part = _route_str(p.pattern)
            if part is not None:
                yield from _walk(p.url_patterns, prefix + part, {**converters, **getattr(p.pattern, "converters", {})})
        elif isinstance(p, URLPattern):
            part = _route_str(p.pattern)
            if part is not None:
                yield prefix + part, p, {**converters, **getattr(p.pattern, "converters", {})}


def _targets(cb):
    """Objects a marker may live on: the view function and/or its class."""
    return [cb, getattr(cb, "view_class", None), getattr(cb, "cls", None)]


def _methods_and_doc(cb) -> list[tuple[str, str]]:
    """[(HTTP method, description)]. Function views don't declare methods, so we assume GET."""
    cls = getattr(cb, "view_class", None) or getattr(cb, "cls", None)
    if cls is None:
        return [("GET", (cb.__doc__ or "").strip())]
    actions = getattr(cb, "actions", None)  # DRF viewsets: {"get": "list", ...}
    out = []
    for m in actions or {m: m for m in _HTTP}:
        handler = getattr(cls, actions[m] if actions else m, None)
        if m in _HTTP and handler is not None:
            out.append((m.upper(), (getattr(handler, "__doc__", None) or cls.__doc__ or "").strip()))
    return out


def discover_django(*, mode: str = "all", exclude_paths: Collection[str] = (), urlconf=None) -> list[ToolSpec]:
    tools: list[ToolSpec] = []
    seen: set[str] = set()
    csrf_on = "django.middleware.csrf.CsrfViewMiddleware" in settings.MIDDLEWARE
    for path, p, conv in _walk(get_resolver(urlconf).url_patterns):
        full = "/" + path.lstrip("/")
        if full in exclude_paths:
            continue
        cb = p.callback
        marked = [t for t in _targets(cb) if t is not None]
        if any(getattr(t, "__fastbridge_hidden__", False) for t in marked):
            continue
        is_marked = any(getattr(t, "__fastbridge__", False) for t in marked)
        if mode == "opt-in" and not is_marked:
            continue
        params = [
            Param(
                name,
                "path",
                dict(
                    _CONVERTOR_SCHEMA.get(
                        type(conv.get(name)).__name__.removesuffix("Converter").lower(), {"type": "string"}
                    )
                ),
                True,
            )
            for name in re.findall(r"\{(\w+)\}", full)
        ]
        methods = _methods_and_doc(cb)
        base = p.name or getattr(getattr(cb, "view_class", None), "__name__", None) or cb.__name__
        for method, doc in methods:
            name = base if len(methods) == 1 else f"{base}_{method.lower()}"
            if name in seen:
                name = slug(method, full)
            seen.add(name)
            body = {"type": "object", "description": "JSON request body"} if method in _BODY else None
            # A direct (UTCP) call to an unsafe-method view is rejected by CSRF unless the view is csrf_exempt.
            direct = not (csrf_on and method not in _SAFE and not any(getattr(t, "csrf_exempt", False) for t in marked))
            tools.append(
                ToolSpec(
                    name, doc, method, full, list(params), body, free_query=True, utcp_callable=direct, marked=is_marked
                )
            )
    return tools
