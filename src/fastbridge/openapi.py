"""Turn an OpenAPI operation into our IR. Shared by every framework that can emit OpenAPI."""

from __future__ import annotations

from .ir import Param


def resolve(node, components: dict, depth: int = 0):
    """Inline #/components/schemas refs (depth-limited to survive recursive models)."""
    if isinstance(node, list):
        return [resolve(n, components, depth) for n in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if ref and depth < 6:
        target = components.get(ref.rsplit("/", 1)[-1])
        if target is not None:
            return resolve(target, components, depth + 1)
    return {k: resolve(v, components, depth) for k, v in node.items() if k != "$ref" or depth >= 6}


def from_openapi(op: dict, components: dict) -> tuple[list[Param], dict | None, bool]:
    """-> (params, body schema, body required)."""
    params = [
        Param(p["name"], p["in"], resolve(p.get("schema", {}), components), p.get("required", False))
        for p in op.get("parameters", [])
        if p["in"] in ("path", "query", "header")
    ]
    body, required = None, False
    rb = op.get("requestBody")
    if rb:
        schema = rb.get("content", {}).get("application/json", {}).get("schema")
        if schema is not None:
            body, required = resolve(schema, components), rb.get("required", False)
    return params, body, required
