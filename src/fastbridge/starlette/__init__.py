"""Starlette adapter: `from fastbridge.starlette import bridge`.

FastAPI apps should use :mod:`fastbridge.fastapi`, which builds on this and adds
FastAPI's OpenAPI schemas.
"""

from .bridge import bridge

__all__ = ["bridge"]
