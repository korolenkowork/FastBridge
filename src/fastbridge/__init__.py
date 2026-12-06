"""FastBridge: expose web endpoints as MCP and UTCP tools.

This package is framework-neutral and only holds the markers. Each framework
adapter lives in its own subpackage and is imported explicitly:

- ``fastbridge.starlette``
- ``fastbridge.fastapi`` (built on the Starlette adapter, adds OpenAPI schemas)
- ``fastbridge.django``
- ``fastbridge.litestar``
- ``fastbridge.flask``
"""

from .auth import Auth, AuthError, AuthRequest, Token, TokenAuth
from .decorators import hidden, tool

__version__ = "0.1.0"

__all__ = ["Auth", "AuthError", "AuthRequest", "Token", "TokenAuth", "__version__", "hidden", "tool"]
