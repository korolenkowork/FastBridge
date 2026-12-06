"""Serves /utcp and /mcp from inside the Django middleware chain.

Tool calls are dispatched through the *rest* of the chain (sessions, auth,
your own middleware, then the view), so permissions behave exactly as for a
normal request. CSRF is skipped for these internal requests only: /mcp itself
requires Content-Type: application/json, which a cross-site form cannot send.
"""

from __future__ import annotations

import json
from urllib.parse import urlencode

from asgiref.sync import markcoroutinefunction
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory

from ..auth import AuthError, AuthRequest, authenticate, check_auth, unauthorized_headers
from ..codemode import check_code_mode
from ..executor import ToolError, fill_path, split_args
from ..protocols import FORWARD_HEADERS, is_json_content_type, mcp_handle, utcp_manual
from ..selection import check_mode, normalize_patterns, select
from .discovery import discover_django


class BridgeMiddleware:
    """Serves ``/utcp`` and ``/mcp`` and dispatches MCP tool calls through the rest of the chain.

    Normally installed for you by adding ``"fastbridge.django"`` to
    ``INSTALLED_APPS``. Add it to ``MIDDLEWARE`` yourself only if you need to
    control its position; it is async-only and Django adapts it for WSGI.

    Configure it with the ``FASTBRIDGE`` setting: ``mode``, ``include``,
    ``exclude``, ``code_mode``, ``auth``, ``mcp_path`` and ``utcp_path``. The first
    five mean what they do for the other frameworks' ``bridge()``; ``auth`` may
    also be a dotted path to an :class:`~fastbridge.auth.Auth` class or instance.

    Raises:
        ValueError: At startup, if ``mode`` or ``code_mode`` has an invalid value.
    """

    sync_capable = False  # Django adapts it for WSGI automatically
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        markcoroutinefunction(self)
        cfg = getattr(settings, "FASTBRIDGE", {})
        self.mode = cfg.get("mode", "all")
        self.include = normalize_patterns(cfg.get("include"))
        self.exclude = normalize_patterns(cfg.get("exclude"))
        self.code_mode = cfg.get("code_mode", False)
        self.auth = self._load_auth(cfg.get("auth"))
        check_mode(self.mode)
        check_code_mode(self.code_mode)
        self.mcp_path = cfg.get("mcp_path", "/mcp")
        self.utcp_path = cfg.get("utcp_path", "/utcp")

    @staticmethod
    def _load_auth(value):
        if isinstance(value, str):  # a dotted path, as Django settings usually refer to classes
            from django.utils.module_loading import import_string

            value = import_string(value)
            if isinstance(value, type):
                value = value()
        return check_auth(value)

    async def _login(self, request):
        """-> (Session, None), or (None, the 401/403 response)."""
        result = await authenticate(
            self.auth,
            AuthRequest(
                headers={k.lower(): v for k, v in request.headers.items()},
                method=request.method,
                path=request.path,
                query={k: request.GET.get(k) for k in request.GET},
                client=request.META.get("REMOTE_ADDR"),
            ),
        )
        if isinstance(result, AuthError):
            return None, JsonResponse(
                {"error": result.message}, status=result.status, headers=unauthorized_headers(result)
            )
        return result, None

    def _tools(self):
        found = discover_django(mode="all", exclude_paths={self.mcp_path, self.utcp_path})
        return select(found, mode=self.mode, include=self.include, exclude=self.exclude)

    async def __call__(self, request):
        if request.path == self.utcp_path and request.method == "GET":
            session, denied = await self._login(request)
            if denied:
                return denied
            return JsonResponse(utcp_manual(session.visible(self._tools()), request.build_absolute_uri("/")))
        if request.path == self.mcp_path:
            if request.method != "POST":
                return HttpResponse(status=405, headers={"Allow": "POST"})
            return await self._mcp(request)
        return await self.get_response(request)

    async def _mcp(self, request):
        session, denied = await self._login(request)
        if denied:
            return denied
        if not is_json_content_type(request.headers.get("content-type", "")):
            return JsonResponse({"error": "Content-Type must be application/json"}, status=415)
        try:
            msg = json.loads(request.body)
        except ValueError:
            return JsonResponse(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, status=400
            )
        fwd = session.upstream({k.lower(): v for k, v in request.headers.items() if k.lower() in FORWARD_HEADERS})
        host = request.get_host()

        async def call(tool, args):
            return await self._call(tool, args, fwd, host)

        reply = await mcp_handle(session.visible(self._tools()), msg, call, code_mode=self.code_mode)
        return HttpResponse(status=202) if reply is None else JsonResponse(reply)

    async def _call(self, tool, args, fwd, host):
        path_args, query, headers, body = split_args(tool, args)
        extra = {"HTTP_HOST": host, "QUERY_STRING": urlencode(query, doseq=True)}
        for k, v in {**fwd, **headers}.items():
            extra["HTTP_" + k.upper().replace("-", "_")] = str(v)
        req = RequestFactory().generic(
            tool.method,
            fill_path(tool, path_args),
            data=json.dumps(body) if body is not None else "",
            content_type="application/json" if body is not None else "application/octet-stream",
            **extra,
        )
        req._dont_enforce_csrf_checks = True  # honoured by CsrfViewMiddleware
        resp = await self.get_response(req)
        if getattr(resp, "streaming", False):
            payload = "<streaming response not supported>"
        elif "json" in resp.get("Content-Type", ""):
            payload = json.loads(resp.content or b"null")
        else:
            payload = resp.content.decode(resp.charset or "utf-8", "replace")
        if resp.status_code >= 300:  # includes login redirects
            raise ToolError(resp.status_code, payload)
        return payload
