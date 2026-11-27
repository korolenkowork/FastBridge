"""Call a tool by dispatching a real request through the app's own ASGI stack,
so middleware, auth, dependencies and validation all still apply."""

from __future__ import annotations

from urllib.parse import quote

import httpx

from .ir import ToolSpec


class ToolError(Exception):
    """An endpoint answered with an HTTP error (status 400 or above).

    Over MCP this becomes a normal tool result with ``isError: true``.

    Attributes:
        status: The HTTP status code.
        payload: The decoded response body.
    """

    def __init__(self, status: int, payload):
        super().__init__(f"HTTP {status}")
        self.status, self.payload = status, payload


def split_args(tool: ToolSpec, args: dict) -> tuple[dict, dict, dict, object]:
    path: dict = {}
    query: dict = {}
    headers: dict = {}
    known = {p.name for p in tool.params}
    for p in tool.params:
        if p.name in args:
            {"path": path, "query": query, "header": headers}[p.location][p.name] = args[p.name]
    rest = {k: v for k, v in args.items() if k not in known}
    if tool.free_query and isinstance(rest.get("query"), dict):
        query.update(rest.pop("query"))
    if tool.body is None:
        body = None
    elif tool.body_is_flat:
        body = rest or None
    else:
        body = rest.get("body")
    return path, query, headers, body


def fill_path(tool: ToolSpec, path_args: dict) -> str:
    url = tool.path
    for k, v in path_args.items():
        url = url.replace("{" + k + "}", quote(str(v), safe="/"))
    return url


async def invoke(app, tool: ToolSpec, args: dict, forward_headers: dict | None = None):
    path_args, query, headers, body = split_args(tool, args)
    url = fill_path(tool, path_args)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fastbridge.local") as c:
        r = await c.request(
            tool.method,
            url,
            params=query,
            json=body,
            headers={**(forward_headers or {}), **{k: str(v) for k, v in headers.items()}},
        )
    payload = r.json() if "json" in r.headers.get("content-type", "") else r.text
    if r.status_code >= 400:
        raise ToolError(r.status_code, payload)
    return payload
