# MCP and UTCP

The same tools are served two ways. Both screenshots below are real responses
from [`examples/fastapi_app.py`](https://github.com/korolenkowork/FastBridge/blob/main/examples/fastapi_app.py).

## UTCP

`GET /utcp` returns a **manual**: a list of tools, each with a JSON Schema for
its inputs and a call template saying how to call it. The client then calls your
endpoints **directly**; FastBridge is not in the request path after discovery.

![UTCP manual: a table of tools and the raw manual JSON](utcp.png)

```json
{
  "name": "get_item",
  "description": "Fetch one item by id.",
  "inputs": { "type": "object", "properties": { "item_id": { "type": "integer" } }, "required": ["item_id"] },
  "tool_call_template": {
    "call_template_type": "http",
    "http_method": "GET",
    "url": "http://localhost:8000/items/{item_id}"
  }
}
```

Things worth knowing:

- **Bodies stay nested.** UTCP sends the body as one field, so a `POST` tool has
  `body_field: "body"` in its template and a nested `body` input.
- **Free-form `query` is omitted.** UTCP's HTTP template cannot express an
  arbitrary query string, so only declared query parameters appear.
- **Some tools are left out.** A Django `POST` view that is protected by CSRF
  would reject a direct call, so it is not listed in the manual. It remains
  available over MCP. See [Django](django.md#csrf).
- **Authentication is the client's job.** The client calls your endpoints
  itself, so it must send its own credentials; there is nothing to forward.

## MCP

`POST /mcp` speaks JSON-RPC over HTTP (the Streamable HTTP transport, in its
stateless JSON-response form).

![MCP server: tools/list, a successful call and a failed call](mcp.png)

| Method | Behaviour |
|---|---|
| `initialize` | Returns capabilities (`tools`) and server info. |
| `ping` | Returns `{}`. |
| `tools/list` | One tool per exposed endpoint, with the input schema. |
| `tools/call` | Runs the endpoint through your app and returns its response. |
| notifications | Answered with `202`, no body. |

A successful call carries the response both as text and, when it is a JSON
object, as `structuredContent`. An endpoint error comes back as a normal result
with `isError: true`:

```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "result": {
    "isError": true,
    "content": [{ "type": "text", "text": "{\"status\": 404, \"error\": {\"detail\": \"no such item\"}}" }]
  }
}
```

### Code Mode

With [Code Mode](code-mode.md) on, `tools/list` also returns `fastbridge_search`
and `fastbridge_run_code` (and only those with `code_mode="only"`).

### Forwarded headers

`Authorization`, `Cookie` and `X-API-Key` on the MCP request are copied onto the
internal request, so an endpoint that checks them sees the caller's credentials.
Tool arguments that correspond to declared header parameters are sent as well.

### Not implemented

Sessions, SSE streaming, resources and prompts. The server only does what is in
the table above.

## Which should I use?

| | UTCP | MCP |
|---|---|---|
| Request path | Client → your endpoint | Client → `/mcp` → your app |
| Auth | The client's own | Forwarded from the MCP request |
| Works with CSRF-protected Django `POST` | No | Yes |
| Body shape | Nested under `body` | Merged into the top level |

Both can run at once; they do not interfere.
