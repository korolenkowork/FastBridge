"""Optional markers. Level 0 (`bridge(app)`) needs none of these."""

from __future__ import annotations

from typing import TypeVar

F = TypeVar("F")


def tool(fn: F) -> F:
    """Mark an endpoint for exposure when the app is bridged with ``mode="opt-in"``.

    Takes no arguments and returns the endpoint unchanged, so it composes with
    any other decorator. Place it **below** the framework's route decorator;
    above it, the router would already have registered the unmarked function.

    Example:
        ```python
        @app.get("/items/{item_id}")
        @tool
        def get_item(item_id: int): ...
        ```

    Args:
        fn: The endpoint function, or a class-based view.

    Returns:
        ``fn``, with a marker attribute set.
    """
    fn.__fastbridge__ = True  # type: ignore[attr-defined]
    return fn


def hidden(fn: F) -> F:
    """Never expose this endpoint, in any mode.

    Use it to keep an endpoint out of MCP and UTCP when the app is bridged with
    the default ``mode="all"``. Place it below the framework's route decorator.

    Args:
        fn: The endpoint function, or a class-based view.

    Returns:
        ``fn``, with a marker attribute set.
    """
    fn.__fastbridge_hidden__ = True  # type: ignore[attr-defined]
    return fn
