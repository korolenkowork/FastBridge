"""Framework-neutral tool description shared by every protocol output."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Param:
    """One declared input of an endpoint.

    Attributes:
        name: Parameter name.
        location: ``"path"``, ``"query"`` or ``"header"``.
        schema: JSON Schema of the value.
        required: Whether the caller must supply it.
    """

    name: str
    location: str  # "path" | "query" | "header"
    schema: dict
    required: bool = False


@dataclass
class ToolSpec:
    """A framework-neutral description of one endpoint, shared by MCP and UTCP.

    Each framework adapter produces these; the protocol layers consume them.

    Attributes:
        name: Tool name shown to the model.
        description: Tool description, usually the endpoint docstring.
        method: HTTP method.
        path: Full path including any mounts, e.g. ``/items/{item_id}``.
        params: Declared path, query and header inputs.
        body: JSON Schema of the request body, if any.
        body_required: Whether the body must be supplied.
        free_query: The framework declares no query schema, so accept a
            free-form ``query`` object.
        utcp_callable: Whether a UTCP client could call the endpoint directly.
        marked: Whether the endpoint carries ``@tool``. Only used to apply
            ``mode="opt-in"``; see :mod:`fastbridge.selection`.
    """

    name: str
    description: str
    method: str
    path: str  # full path incl. mounts, e.g. "/items/{item_id}"
    params: list[Param] = field(default_factory=list)
    body: dict | None = None  # JSON Schema of the request body, if any
    body_required: bool = False
    # No declared query schema (plain Starlette/Django): accept an optional free-form `query` object.
    free_query: bool = False
    # UTCP clients call the endpoint directly, not via our middleware.
    # False when that would be rejected (e.g. Django CSRF).
    utcp_callable: bool = True
    marked: bool = False

    # -- helpers -----------------------------------------------------------
    @property
    def body_is_flat(self) -> bool:
        """Object bodies are merged into the top level of the tool input."""
        return self.body is not None and self.body.get("type") == "object" and "properties" in self.body

    def input_schema(self, *, flatten_body: bool = True, free_query: bool = True) -> dict:
        """Build the JSON Schema for the tool's input.

        Args:
            flatten_body: Merge an object body's properties into the top level
                (MCP). When ``False`` the body stays nested under ``body`` (UTCP,
                which sends the body as a single field).
            free_query: Include the free-form ``query`` object when the
                framework declares no query schema.

        Returns:
            A JSON Schema object.
        """
        props = {p.name: p.schema for p in self.params}
        required = [p.name for p in self.params if p.required]
        if self.free_query and free_query:
            props["query"] = {"type": "object", "description": "Query-string parameters", "additionalProperties": True}
        if self.body:
            if flatten_body and self.body_is_flat:
                props.update(self.body["properties"])
                if self.body_required:
                    required += self.body.get("required", [])
            else:
                props["body"] = self.body
                if self.body_required:
                    required.append("body")
        schema: dict = {"type": "object", "properties": props}
        if required:
            schema["required"] = required
        return schema
