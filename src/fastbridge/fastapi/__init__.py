"""FastAPI adapter: `from fastbridge.fastapi import bridge`.

Built on :mod:`fastbridge.starlette`; adds FastAPI's OpenAPI schemas and support for
``include_router``.
"""

from .bridge import bridge

__all__ = ["bridge"]
