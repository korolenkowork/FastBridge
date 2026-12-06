"""Choosing which discovered endpoints become tools.

Two modes, plus per-endpoint control that needs no change to the endpoint:

- ``mode="all"``: every endpoint is exposed, except the excluded ones.
- ``mode="opt-in"``: nothing is exposed except endpoints marked ``@tool`` or
  matched by ``include``.

``@hidden`` and ``exclude`` always win, in both modes. Patterns work on code you
cannot decorate (third-party routers, generated routes).
"""

from __future__ import annotations

from collections.abc import Iterable
from fnmatch import fnmatchcase

from .ir import ToolSpec

MODES = ("all", "opt-in")


def check_mode(mode: str) -> None:
    """Raise ``ValueError`` unless ``mode`` is ``"all"`` or ``"opt-in"``."""
    if mode not in MODES:
        raise ValueError("mode must be 'all' or 'opt-in'")


def normalize_patterns(patterns: Iterable[str] | str | None) -> tuple[str, ...]:
    """Accept ``None``, one pattern or many; always return a tuple."""
    if patterns is None:
        return ()
    if isinstance(patterns, str):
        return (patterns,)
    return tuple(patterns)


def matches(tool: ToolSpec, pattern: str) -> bool:
    """Whether ``pattern`` selects ``tool``.

    A pattern is a shell-style glob (``*``, ``?``, ``[abc]``) tested against, in turn:

    - the tool name: ``"delete_item"``, ``"admin_*"``
    - the path: ``"/internal/*"``, ``"/items/{item_id}"``
    - the method and path: ``"DELETE *"``, ``"POST /items"``

    Paths are matched literally, so write a parameter the way the tool's path shows
    it (``{item_id}``). A path pattern ending in ``/*`` also selects the path
    itself, so ``"/internal/*"`` covers ``/internal`` too.
    """
    candidates = [tool.name, tool.path, f"{tool.method} {tool.path}"]
    if pattern.endswith("/*"):
        candidates.append(tool.path + "/")
    return any(fnmatchcase(c, pattern) for c in candidates)


def select(
    tools: list[ToolSpec],
    *,
    mode: str = "all",
    include: Iterable[str] = (),
    exclude: Iterable[str] = (),
) -> list[ToolSpec]:
    """Apply the mode, ``include`` and ``exclude`` to discovered tools.

    Args:
        tools: Every non-hidden endpoint, with ``marked`` set from ``@tool``.
        mode: ``"all"`` or ``"opt-in"``.
        include: Patterns that switch an endpoint on in ``"opt-in"`` mode. Has no
            effect in ``"all"`` mode, where everything is already on.
        exclude: Patterns that switch an endpoint off in either mode.

    Returns:
        The tools to expose.
    """
    include, exclude = tuple(include), tuple(exclude)
    out = []
    for t in tools:
        if any(matches(t, p) for p in exclude):
            continue
        if mode == "opt-in" and not (t.marked or any(matches(t, p) for p in include)):
            continue
        out.append(t)
    return out
