# How it works

```text
framework adapter ──► ToolSpec (shared IR) ──┬──► MCP   POST /mcp
 (discover routes)    name, description,     └──► UTCP  GET  /utcp
                      JSON Schema, method, path
                              │
              execute by dispatching a real request
              through your app's own stack
```

Every adapter does the same three jobs: **discover** the endpoints, **describe**
each one as a `ToolSpec`, and **execute** a tool call by sending a real request
to your app. The two protocol layers only ever see `ToolSpec`s, which is why
adding a framework never touches MCP or UTCP.

## Discovery

Discovery runs on **every request** to `/mcp` or `/utcp`, so routes added after
`bridge(app)` are still picked up. How the endpoints are found depends on the
framework:

| Framework | How routes are found | Where schemas come from |
|---|---|---|
| FastAPI | walks `app.routes`, including `include_router` | `app.openapi()` |
| Starlette | walks `app.routes`, including `Mount` | inferred from the route |
| Litestar | walks route handlers | the app's generated OpenAPI |
| Django | walks the URL resolver | inferred from the URL pattern |

The FastAPI adapter is the Starlette adapter plus those two FastAPI-only pieces, so
the route walking is shared.

OpenAPI references (`$ref`) are inlined, so a Pydantic model or dataclass body
arrives as a plain object schema rather than a pointer the model cannot follow.

## Tool names and descriptions

The name is the endpoint's function name (FastAPI, Starlette, Litestar) or its
URL name (Django). The description is the docstring. If two endpoints would
share a name, or one has no name, the tool falls back to a slug of the method
and path such as `get_items_item_id`.

## Inputs

A tool's input is one JSON object. Path parameters, query parameters and headers
are top-level properties. A request body that is an object has its properties
**merged into the top level** for MCP, which is how models naturally call tools:

```json
{ "item_id": 1, "verbose": true }
```

UTCP sends the body as a single field, so there the body stays nested under
`body`. The two protocols therefore describe the same endpoint with slightly
different input shapes; that is a property of the protocols, not a bug.

Where the framework declares no schema (plain Starlette, Django) the tool gets an
optional free-form `query` object and, for `POST`, `PUT` and `PATCH`, a free-form
`body` object. See the [framework pages](starlette.md) for the exact coverage.

## Execution

A `tools/call` becomes a real HTTP request to your own app, in-process:

- FastAPI, Starlette and Litestar are dispatched over ASGI with `httpx`, no
  network involved.
- Django runs the request through the rest of the middleware chain.

Because the request goes through your normal stack, **middleware, dependencies,
authentication, permissions and validation all still run.** FastBridge does not
call your function directly and cannot bypass any of them.

Three headers from the MCP request are forwarded onto the tool's request:
`Authorization`, `Cookie` and `X-API-Key`.

## Errors

An endpoint that answers with status 400 or above is a **tool result**, not a
protocol error:

```json
{ "isError": true, "content": [{ "type": "text", "text": "{\"status\": 404, ...}" }] }
```

The model sees the status and the response body and can react. Protocol errors
(unknown tool, malformed JSON-RPC) use JSON-RPC error codes instead.

## What is not covered

- MCP resources and prompts. Only tools are served.
- Streaming and SSE responses from endpoints; a streaming Django response is
  replaced by a short placeholder string.
- MCP sessions. The server is stateless: each POST stands alone.
- WebSocket routes.
