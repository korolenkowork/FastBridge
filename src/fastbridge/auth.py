"""Authentication for ``/mcp`` and ``/utcp`` themselves.

Without it, anyone who can reach those two paths can list your tools. Describe how
your callers prove who they are by writing a class:

```python
from fastbridge import Auth


class MyAuth(Auth):
    async def authenticate(self, request):
        user = await db.user_for_key(request.headers.get("x-api-key"))
        return user  # any object; None means "not authenticated"

    def allows(self, principal, tool):
        return not (tool.method == "DELETE" and not principal.is_admin)


bridge(app, auth=MyAuth())
```

For plain API tokens, :class:`TokenAuth` already does it, with any number of tokens.
"""

from __future__ import annotations

import hmac
import inspect
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .ir import ToolSpec
from .selection import matches, normalize_patterns


@dataclass(frozen=True)
class AuthRequest:
    """What an :class:`Auth` sees of the request to ``/mcp`` or ``/utcp``.

    Attributes:
        headers: Request headers, names lower-cased.
        method: HTTP method.
        path: Request path.
        query: Query-string parameters (first value of each).
        client: Client IP address, if known.
    """

    headers: Mapping[str, str]
    method: str = "POST"
    path: str = ""
    query: Mapping[str, str] = field(default_factory=dict)
    client: str | None = None

    def bearer(self) -> str | None:
        """The token from ``Authorization: Bearer <token>``, or ``None``."""
        scheme, _, value = self.headers.get("authorization", "").partition(" ")
        return value.strip() or None if scheme.lower() == "bearer" else None


class AuthError(Exception):
    """Raise from :meth:`Auth.authenticate` to refuse with a specific status.

    Returning ``None`` means ``401``. Raise this for ``403`` or a custom message.
    """

    def __init__(self, message: str = "Unauthorized", status: int = 401):
        super().__init__(message)
        self.message, self.status = message, status


class Auth:
    """Base class: describe how callers authenticate by overriding what you need.

    Only :meth:`authenticate` is required. Pass an instance as ``bridge(app, auth=...)``
    (Django: ``FASTBRIDGE = {"auth": MyAuth()}`` or a dotted path to the class).
    The same check guards ``/mcp`` and ``/utcp``.

    Attributes:
        forward_credentials: Whether ``Authorization``, ``Cookie`` and ``X-API-Key``
            from the request are still copied onto the internal request when a
            tool is called. Set it to ``False`` when the bridge's token is not
            one your endpoints understand, and supply what they need with
            :meth:`upstream_headers`.
    """

    forward_credentials: bool = True

    def authenticate(self, request: AuthRequest) -> Any:
        """Identify the caller. May be ``async``.

        Args:
            request: The incoming request.

        Returns:
            The caller's identity (any object, e.g. a user or a name), which is
            then given to :meth:`allows` and :meth:`upstream_headers`. Return
            ``None`` to refuse with ``401``.

        Raises:
            AuthError: To refuse with another status or message.
        """
        raise NotImplementedError("subclass Auth and implement authenticate()")

    def allows(self, principal: Any, tool: ToolSpec) -> bool:
        """Whether ``principal`` may see and call ``tool``. Default: yes."""
        return True

    def upstream_headers(self, principal: Any) -> Mapping[str, str]:
        """Headers to add to the internal request when ``principal`` calls a tool.

        Use it to authenticate to your endpoints as that caller. Default: none.
        """
        return {}


@dataclass(frozen=True)
class Token:
    """A token's identity and, optionally, which tools it may use.

    Attributes:
        name: Who or what the token belongs to (shown to your code as the principal's name).
        allow: Patterns of tools this token may use (empty: all). Same form as
            ``include``/``exclude``: tool name, path or ``"METHOD /path"`` globs.
        deny: Patterns this token may never use. Wins over ``allow``.
    """

    name: str
    allow: tuple[str, ...] = ()
    deny: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "allow", normalize_patterns(self.allow))
        object.__setattr__(self, "deny", normalize_patterns(self.deny))

    def permits(self, tool: ToolSpec) -> bool:
        """Whether this token may use ``tool``."""
        if any(matches(tool, p) for p in self.deny):
            return False
        return not self.allow or any(matches(tool, p) for p in self.allow)


class TokenAuth(Auth):
    """API tokens: one or many, optionally with different permissions.

    A caller sends a token as ``Authorization: Bearer <token>`` or in the
    ``X-API-Key`` header (names configurable). Comparison is constant-time.

    Args:
        tokens: One token, a list of tokens, or a mapping of token to identity.
            An identity is a name, a :class:`Token` (to restrict its tools), or
            any object you want your own code to receive as the principal.
        headers: Extra header names to read a token from, besides
            ``Authorization: Bearer``. Default: ``("x-api-key",)``.
        forward_credentials: See :class:`Auth`.

    Example:
        ```python
        bridge(
            app,
            auth=TokenAuth(
                {
                    "s3cret-admin": "admin",
                    "s3cret-reader": Token("reader", allow=["GET *"], deny=["/internal/*"]),
                }
            ),
        )
        ```
    """

    def __init__(
        self,
        tokens: str | Iterable[str] | Mapping[str, Any],
        *,
        headers: Iterable[str] = ("x-api-key",),
        forward_credentials: bool = True,
    ):
        if isinstance(tokens, str):
            tokens = [tokens]
        if isinstance(tokens, Mapping):
            self._tokens = {str(k): v for k, v in tokens.items()}
        else:
            self._tokens = {str(t): f"token-{i + 1}" for i, t in enumerate(tokens)}
        if not self._tokens or any(not t for t in self._tokens):
            raise ValueError("TokenAuth needs at least one non-empty token")
        self._headers = tuple(h.lower() for h in headers)
        self.forward_credentials = forward_credentials

    def authenticate(self, request: AuthRequest) -> Any:
        """Look the presented token up; ``None`` if absent or unknown."""
        presented = [request.bearer(), *(request.headers.get(h) for h in self._headers)]
        found: Any = None
        for candidate in filter(None, presented):
            for token, identity in self._tokens.items():  # no early exit: constant-time
                if hmac.compare_digest(candidate.encode(), token.encode()):
                    found = identity if found is None else found
        return found

    def allows(self, principal: Any, tool: ToolSpec) -> bool:
        """Apply a :class:`Token`'s ``allow``/``deny``; any other identity may use everything."""
        return principal.permits(tool) if isinstance(principal, Token) else True


def check_auth(auth: object) -> Auth | None:
    """Validate the ``auth`` argument: ``None`` or an :class:`Auth` instance."""
    if auth is None or isinstance(auth, Auth):
        return auth
    if isinstance(auth, type) and issubclass(auth, Auth):
        raise TypeError(f"auth must be an instance: pass {auth.__name__}(), not {auth.__name__}")
    raise TypeError("auth must be an fastbridge.Auth instance")


class Session:
    """The outcome of a successful authentication, used by the adapters."""

    def __init__(self, auth: Auth | None, principal: Any):
        self.auth, self.principal = auth, principal

    def visible(self, tools: list[ToolSpec]) -> list[ToolSpec]:
        """The tools this caller may see and call."""
        if self.auth is None:
            return tools
        return [t for t in tools if self.auth.allows(self.principal, t)]

    def upstream(self, forwarded: dict[str, str]) -> dict[str, str]:
        """Headers for the internal request: forwarded credentials plus ``upstream_headers``."""
        if self.auth is None:
            return forwarded
        base = forwarded if self.auth.forward_credentials else {}
        return {**base, **{k.lower(): str(v) for k, v in self.auth.upstream_headers(self.principal).items()}}


async def authenticate(auth: Auth | None, request: AuthRequest) -> Session | AuthError:
    """Run ``auth`` on ``request``.

    Returns:
        A :class:`Session` on success, or the :class:`AuthError` to answer with.
    """
    if auth is None:
        return Session(None, None)
    try:
        principal = auth.authenticate(request)
        if inspect.isawaitable(principal):
            principal = await principal
    except AuthError as e:
        return e
    if principal is None or principal is False:
        return AuthError()
    return Session(auth, principal)


def unauthorized_headers(error: AuthError) -> dict[str, str]:
    """``WWW-Authenticate`` for a ``401``, so clients know to send a bearer token."""
    return {"WWW-Authenticate": "Bearer"} if error.status == 401 else {}
