# Flask

```bash
pip install "fastbridge[flask]"
```

```python
from flask import Flask
from fastbridge.flask import bridge

app = Flask(__name__)


@app.get("/items/<int:item_id>")
def get_item(item_id):
    """Fetch one item by id."""
    return {"id": item_id}


bridge(app)  # adds POST /mcp and GET /utcp
```

`bridge(app)` registers `/mcp` and `/utcp` as ordinary routes. It takes the same
[`mode`, `include`, `exclude`](exposure.md), [`code_mode`](code-mode.md) and
[`auth`](authentication.md) as every other adapter.

## What is discovered

FastBridge walks `app.url_map`, so blueprints and routes added after `bridge()` are
found too.

| | Handled |
|---|---|
| `@app.get`, `@app.route(methods=[...])` | one tool per HTTP method (`HEAD` and `OPTIONS` are skipped) |
| Path converters | `<int:id>`, `<float:x>`, `<uuid:u>`, `<path:p>` and plain `<name>` become typed path parameters |
| Blueprints | yes, with their prefix; the tool is named `<blueprint>_<function>` |
| `MethodView` classes | one tool per method the class defines, described by that method's docstring |
| `static` | never exposed |

The tool name is the endpoint name (the function's name, unless you set
`endpoint=`); a route with several methods gets `<name>_<method>`. The description
is the view's docstring.

## Inputs

Flask declares no schema, so a tool accepts its path parameters, an optional
free-form `query` object, and for `POST`/`PUT`/`PATCH` a free-form `body` object:

```json
{ "name": "create_item", "arguments": { "body": { "title": "pen" } } }
```

Use `@tool` / `@hidden` under the route decorator, as with the other frameworks.

## How calls run

A tool call is a real request through the app's own WSGI stack, using Flask's test
client against the incoming host. `before_request` hooks, error handlers,
extensions and your authentication all run, and `Authorization`, `Cookie` and
`X-API-Key` are forwarded. An endpoint that answers `4xx`/`5xx`, or raises, becomes
an MCP result with `isError: true`.

## Things to know

- **Flask is synchronous, so the MCP route is too.** Each MCP request occupies a
  worker thread, and a tool call runs on a second thread; Code Mode scripts and
  their calls do the same. Run Flask under a threaded or multi-worker server
  (Gunicorn, Waitress), not a single-threaded one.
- **CSRF extensions.** Flask-WTF's `CSRFProtect` rejects `POST`s without a token.
  Tool calls carry none, so exempt the endpoints you expose or they will answer
  `400`.
- **`TRUSTED_HOSTS` and `SERVER_NAME`.** Calls use the host of the MCP request, so
  an app that restricts hosts accepts them as long as it accepts that request.
