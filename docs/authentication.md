# Authentication

By default `/mcp` and `/utcp` have no authentication: anyone who can reach them
can list your tools. Pass an `auth` to `bridge()` to require one. It guards both
paths.

```python
from fastbridge import TokenAuth
from fastbridge.fastapi import bridge

bridge(app, auth=TokenAuth("s3cret"))
```

A caller sends the token as `Authorization: Bearer s3cret` or in `X-API-Key`.
Anything else gets `401` with `WWW-Authenticate: Bearer`.

Django: `FASTBRIDGE = {"auth": TokenAuth("s3cret")}`, or a dotted path to your own
class, `"myapp.auth.MyAuth"`.

## Many tokens

```python
from fastbridge import Token, TokenAuth

bridge(
    app,
    auth=TokenAuth(
        {
            "k-admin": "admin",
            "k-reader": Token("reader", allow=["GET *"], deny=["/internal/*"]),
        }
    ),
)
```

Pass a list for tokens that are all equal, or a mapping from token to identity.
An identity can be a name, any object you want your code to receive, or a
`Token`, which also limits the tools that token may use. `allow` and `deny` are
the same [patterns](exposure.md#without-touching-the-endpoint) as `include` and
`exclude`; `deny` wins, and an empty `allow` means everything.

Tools a token may not use are not listed and cannot be called, over MCP, in the
UTCP manual, or inside a [Code Mode](code-mode.md) script. Tokens are compared in
constant time.

## Describe your own scheme

Subclass `Auth` and say how callers prove who they are. Only `authenticate` is
required; it may be `async`.

```python
from fastbridge import Auth, AuthError


class MyAuth(Auth):
    async def authenticate(self, request):
        key = request.headers.get("x-api-key")
        user = await db.user_for_key(key)  # your lookup: database, JWT, cache...
        if user and user.suspended:
            raise AuthError("account suspended", 403)
        return user  # any object; None means 401

    def allows(self, principal, tool):
        return principal.is_admin or tool.method == "GET"

    def upstream_headers(self, principal):
        return {"X-User-Id": str(principal.id)}


bridge(app, auth=MyAuth())
```

| Method | Purpose | Default |
|---|---|---|
| `authenticate(request)` | Identify the caller. Return their identity, `None` for `401`, or raise `AuthError(message, status)`. | required |
| `allows(principal, tool)` | May this caller see and call this tool? | yes |
| `upstream_headers(principal)` | Headers added to the internal request when this caller runs a tool. | none |
| `forward_credentials` | Still copy `Authorization`, `Cookie` and `X-API-Key` onto it? | `True` |

`request` has `headers` (names lower-cased), `method`, `path`, `query` and
`client`; `request.bearer()` returns a bearer token or `None`.

## Two layers of auth

The bridge's token and your endpoints' own authentication are separate. By default
the caller's `Authorization`, `Cookie` and `X-API-Key` are forwarded, so an
endpoint sees the same credentials the bridge did, which suits "the token is the
user's own API key".

When the bridge's token means nothing to your endpoints, set
`forward_credentials = False` and return what they need from `upstream_headers`
(a service credential, or the user's id). The endpoint then runs as whatever you
decide, with its normal checks.

## Limits

- Authentication is checked before anything else, but `/mcp` and `/utcp` remain
  ordinary routes: rate limiting and TLS are your proxy's job.
- The UTCP manual is protected, but UTCP clients then call your endpoints
  **directly**, with their own credentials, which are your endpoints' concern.
- Tokens given to `TokenAuth` are held in memory in plain text; load them from
  the environment or a secret store, not from source code.
