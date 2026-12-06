# Code Mode

Normally a model calls one tool at a time and every result passes through its
context. When a task touches many endpoints ("find the three most expensive
items and fetch each one"), that is slow and wasteful.

**Code Mode** lets the model write a short script instead. Every exposed endpoint
is a function in that script; only the script's final value comes back.

```python
from fastbridge.fastapi import bridge

bridge(app, code_mode=True)
```

| `code_mode` | What `/mcp` offers |
|---|---|
| `False` (default) | One tool per endpoint, as before. |
| `True` | The normal tools **plus** `fastbridge_search` and `fastbridge_run_code`. |
| `"only"` | Just those two. Endpoints are reachable only from inside a script. |

UTCP is not affected: its clients call your endpoints directly, so there is
nothing to script.

Django: `FASTBRIDGE = {"code_mode": "only"}`.

## The two tools

**`fastbridge_search(query, limit)`** finds endpoints and returns each one's
function name, signature, description and input schema. Every word of the query
must match the name, path or description.

**`fastbridge_run_code(code)`** runs a script. When there are 25 endpoints or
fewer, their signatures are listed in the tool's description, so a model can
usually skip the search.

```python
items = list_items()
top = sorted(items, key=lambda i: -i["price"])[:3]
[get_item(item_id=i["id"]) for i in top]
```

The result is the value of a top-level `return`, or else of the last expression.
Output from `print()` is returned beside it.

```json
{ "result": [{"id": 5, "title": "item 5"}], "output": "", "calls": 4 }
```

## The language

Scripts are a small subset of Python.

| Allowed | |
|---|---|
| Statements | assignment (incl. unpacking and `x[k] = v`), `+=`, `if`, `for`, `while`, `break`, `continue`, `return`, `try`/`except` |
| Expressions | literals, f-strings, arithmetic, comparisons, `and`/`or`/`not`, conditional expressions, comprehensions, `lambda`, indexing and slicing |
| Builtins | `len range sum min max sorted reversed enumerate zip any all abs round str int float bool list dict set tuple print` |
| Methods | the usual ones on `str`, `list`, `dict`, `set` and `tuple`, e.g. `.split .join .get .items .append` |

Everything else is refused with a message that says why: imports, `def`,
`class`, `with`, `raise`, `await`, other attributes, and so on.

Call an endpoint with keyword arguments, or positionally in signature order
(required parameters first). It returns the decoded JSON response.

### Errors

An endpoint that answers `4xx` or `5xx` raises an error the script can catch:

```python
try:
    get_item(item_id=99)
except Exception as e:
    e["status"]  # 404
```

`e` has `type`, `message`, and for endpoint errors `status` and `error`. Without
a `try`, the script stops and the model gets the error with its line number. A
script **cannot** catch a sandbox rule or limit, so it cannot swallow them.

## Safety

!!! note "The script is not run by Python"
    It is parsed with `ast` and evaluated by a small interpreter that knows only
    the subset above. There is no `exec`, no `eval`, no `import`, and no way to
    reach an attribute, a module or a file that the interpreter does not hand out.
    A script can touch only values it built, the builtins above, and your exposed
    endpoints.

What a script can do is bounded by what the model could already do:

- **Same endpoints.** A script sees exactly what `tools/list` would show.
  [`mode`, `include`, `exclude`](exposure.md) and `@hidden` all apply.
- **Same credentials.** Calls forward the caller's `Authorization`, `Cookie` and
  `X-API-Key` and run through your app, so authentication, permissions and
  validation behave as for any tool call.
- **Limits.** Per run: 100,000 steps, 50 endpoint calls, 30 seconds, strings and
  collections up to 100,000 items, a 20,000 character result, 30 nested lambda
  calls. Hitting one stops the script.

Code Mode does make it **easier to call many endpoints quickly**, including
state-changing ones. A loop of `DELETE` calls is one script away. Exclude what a
model must never do, and prefer `mode="opt-in"`.

!!! warning "A restricted interpreter is not an OS sandbox"
    It is designed to give a script nothing dangerous to reach, and it is tested
    against a list of escape attempts, but it shares your process. If you let
    untrusted parties write scripts, treat Code Mode as defence in depth, not as
    isolation.

## Limits of this version

- Scripts are synchronous: no `await`, no parallel calls.
- No `def`; use `lambda` for small helpers.
- The limits above are fixed for `/mcp`. They are the `Limits` class in
  `fastbridge.codemode`.
