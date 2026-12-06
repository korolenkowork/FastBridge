# Django

```bash
pip install "fastbridge[django]"
```

```python
# settings.py
INSTALLED_APPS = [
    # ...
    "fastbridge.django",
]
```

That is the whole setup. The app's `ready()` puts a middleware at the front of
`MIDDLEWARE`; you change no view and no URL.

If you would rather place the middleware yourself, add it to `MIDDLEWARE` and the
app will not add it a second time:

```python
MIDDLEWARE = [
    "fastbridge.django.middleware.BridgeMiddleware",
    # ...
]
```

## Settings

```python
FASTBRIDGE = {
    "mode": "all",  # or "opt-in"
    "exclude": ["DELETE *", "/internal/*"],  # patterns: see "Choosing what is exposed"
    "include": [],  # patterns, used in "opt-in" mode
    "code_mode": False,  # True, or "only"; see "Code Mode"
    "auth": None,  # an Auth instance or a dotted path; see "Authentication"
    "mcp_path": "/mcp",
    "utcp_path": "/utcp",
}
```

All keys are optional. An invalid `mode` or `code_mode` raises `ValueError` at startup.

## What is discovered

FastBridge walks Django's URL resolver.

| | Handled |
|---|---|
| `path()` routes | yes, with typed converters (`<int:pk>` becomes an integer) |
| `re_path()` | yes, when the groups are **named**; unnamed groups are skipped |
| Nested `include()` | yes, prefixes are joined |
| Class-based views | one tool per HTTP method the class defines, named `<url name>_<method>` |
| DRF viewsets | one tool per action in `.actions` (not covered by this project's tests) |
| The admin site | never exposed |

The tool name is the URL name (`name=` on the path), else the view's name. The
description is the view's docstring; for a class-based view it is the **method's**
docstring, falling back to the class's own.

## Methods

Django views do not declare their HTTP methods, so:

- **Class-based views** are read properly: each of `get`, `post`, `put`, `patch`
  and `delete` that the class defines becomes a tool.
- **Function views are assumed to be `GET`.** A function view decorated with
  `@require_POST` is still listed as `GET`, and calling it will fail.

If a function view takes anything but `GET`, turn it into a small class-based
view, or keep it out of the bridge with `@hidden`.

## Inputs

Django declares no query or body schema, so:

- MCP tools get an optional free-form `query` object and, for `POST`, `PUT` and
  `PATCH`, a free-form `body` object.
- UTCP omits `query`.

## Auth and the middleware chain

A tool call runs through the **rest** of your middleware chain: sessions,
authentication, your own middleware, then the view. A view that uses
`request.user` or checks `Authorization` behaves exactly as for a normal request.

`Authorization`, `Cookie` and `X-API-Key` are forwarded from the MCP request.

## CSRF { #csrf }

Over **MCP**, tool calls skip CSRF checking, so plain `POST` views work without
`csrf_exempt`. This is safe because `/mcp` requires `Content-Type:
application/json`, which a cross-site form cannot send.

Over **UTCP** the client calls your view directly, and Django's CSRF check
applies. A `POST` (or `PUT`, `PATCH`, `DELETE`) view that is not `csrf_exempt`
would be rejected, so FastBridge **leaves it out of the UTCP manual** rather than
advertising a tool that cannot work. It stays available over MCP.

To expose such a view over UTCP too, make it `csrf_exempt`, as you would for any
API called by a non-browser client.

## Sync and async

The middleware is async-only and Django adapts it, so it works under both WSGI and
ASGI deployments.

## Tested against

Django 4.2 to 6.1. See [Compatibility](compatibility.md).
