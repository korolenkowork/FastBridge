# Security

FastBridge makes your endpoints reachable by models. It does not add a security
layer of its own, so the useful question is what it leaves to your app and what
it does for you.

## What stays in your app

Every tool call is a real request through your own stack, so **your existing
authentication, permissions, dependencies and validation decide the outcome.**
An endpoint that returns `403` to an anonymous caller returns `403` to a tool
call without credentials, and the model sees that as an `isError` result.

That is the main safety property, and it is also the reason to keep your auth
where it already is rather than rebuilding it around `/mcp`.

## What it forwards

`Authorization`, `Cookie` and `X-API-Key` from the MCP request are copied onto
the tool's internal request. Nothing else is forwarded. A caller who can send
valid credentials to `/mcp` can therefore do exactly what those credentials
allow on the underlying endpoints, no more.

## What `/mcp` and `/utcp` do not protect

!!! warning "The two endpoints have no authentication of their own"
    Anyone who can reach `/utcp` or `/mcp` can **list your tools**: their names,
    descriptions and input schemas. Calls are then subject to each endpoint's
    normal auth, but the *catalogue* is public.

To require authentication on both, pass `auth=` to `bridge()`: API tokens (one or
many, with per-token tool access) or your own scheme. See
[Authentication](authentication.md). You can also restrict who can reach those two
paths at the network or proxy layer, or serve them on an internal-only app.

## Decide what is exposed

`mode="all"` makes every route a tool, including `DELETE` and other state-changing
routes. Use [`mode="opt-in"`](exposure.md) for anything real, and `@hidden` or
`exclude=[...]` to keep a specific endpoint out regardless.

[Code Mode](code-mode.md) does not widen what is exposed (scripts call exactly the
endpoints `tools/list` would show, with the caller's credentials), but it makes
calling many of them in a row trivial. Exclude anything a model must not loop over.

An endpoint that is safe to call from a person in a browser is not automatically
safe to hand to a model that might call it repeatedly or with unexpected
arguments. Idempotency, rate limits and confirmation steps belong in the
endpoint.

## Cross-site requests

`/mcp` only accepts `Content-Type: application/json`; everything else gets `415`.
A cross-site HTML form cannot send that content type, and a cross-origin script
that does send it triggers a CORS preflight, which your app can refuse. This
closes the route by which another website could otherwise drive `/mcp` using a
visitor's cookies.

For Django, tool calls over MCP skip CSRF checking on the internal request. That
is safe only because of the content-type rule above. See [Django](django.md#csrf).

## Reporting a vulnerability

Please report security issues privately through the repository's
[security advisories](https://github.com/korolenkowork/FastBridge/security/advisories/new)
rather than a public issue.
