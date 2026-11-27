# Testing

A bridged app is still just your app, so you test it with the tools you already
use. The only new thing is the JSON-RPC envelope.

## A small helper

```python
def rpc(client, method, params=None, id=1, **kwargs):
    """POST one MCP JSON-RPC request and return the decoded reply."""
    body = {"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, **kwargs).json()
```

For Django's test client use `data=json.dumps(body), content_type="application/json"`
instead of `json=`.

## What to assert

### The set of tools

The most valuable test is the one that pins down **what is exposed**. It fails
when someone adds an endpoint and forgets to mark it, or removes a `@hidden`.

```python
from starlette.testclient import TestClient


def test_exposed_tools():
    client = TestClient(app)
    names = {t["name"] for t in rpc(client, "tools/list")["result"]["tools"]}
    assert names == {"get_item", "create_item"}
```

### A call

```python
def test_get_item():
    reply = rpc(client, "tools/call", {"name": "get_item", "arguments": {"item_id": 1}})
    result = reply["result"]
    assert result["isError"] is False
    assert result["structuredContent"]["id"] == 1
```

### Auth is enforced

Credentials ride on the MCP request and are forwarded, so test both sides:

```python
def test_me_requires_a_token():
    assert rpc(client, "tools/call", {"name": "me"})["result"]["isError"] is True

    ok = rpc(client, "tools/call", {"name": "me"}, headers={"Authorization": "Bearer secret"})
    assert ok["result"]["isError"] is False
```

### The UTCP manual

```python
def test_utcp_manual():
    manual = client.get("/utcp").json()
    assert {t["name"] for t in manual["tools"]} == {"get_item", "create_item"}
```

## Against real clients

The repository's own suite also runs the official MCP SDK client and
`python-utcp` against a live server (`tests/test_real_clients.py`). To try your
own app the same way:

```bash
uvicorn myapp:app --port 8000
python examples/verify_clients.py http://127.0.0.1:8000
```

`examples/verify_clients.py` expects the example's tool names; copy it and change
the names to match yours.

## Running FastBridge's own tests

```bash
git clone https://github.com/korolenkowork/FastBridge
cd FastBridge
poetry install --with dev
poetry run pytest
```

Tests for a framework that is not installed skip themselves, so a partial
environment still runs the rest.
