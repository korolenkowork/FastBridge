# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-06

### Added

- Flask support: `from fastbridge.flask import bridge` (`pip install "fastbridge[flask]"`, Flask 3.0 or newer).
  Routes, blueprints, `MethodView` classes and typed path converters are discovered; calls
  run through the app's own WSGI stack. Takes the same `mode`, `include`, `exclude`,
  `code_mode` and `auth` as the other adapters.
- Authentication for `/mcp` and `/utcp`: `bridge(app, auth=...)` (Django: `FASTBRIDGE["auth"]`).
  `TokenAuth` takes one or many API tokens, optionally with per-token tool access
  (`Token(name, allow=, deny=)`). Subclass `Auth` to describe your own scheme: `authenticate`
  (sync or async), `allows` per tool, `upstream_headers`, `forward_credentials`.
- `exclude=` and `include=` on every `bridge()` (and `FASTBRIDGE["exclude"]` /
  `["include"]` for Django): switch endpoints off, or on in `opt-in` mode, by
  tool name, path or `"METHOD /path"` glob, without touching the endpoint. Both modes
  work with them; `@hidden` and `exclude` always win.
- Code Mode, `code_mode=True` or `"only"`: MCP offers `fastbridge_search` and
  `fastbridge_run_code`, so a model can run one script that calls many endpoints. The
  script runs in a restricted interpreter with step, call, size and time limits. See
  [Code Mode](https://korolenkowork.github.io/FastBridge/code-mode/).
- `fastbridge.starlette`: the generic Starlette adapter now has its own entry point,
  `from fastbridge.starlette import bridge`.

### Changed

- `mode` is now applied after discovery, in one place (`fastbridge.selection`), instead of
  inside each framework's discovery. Behaviour is unchanged.
- `fastbridge.fastapi` is now a thin layer over the Starlette adapter. It supplies only
  what FastAPI adds: OpenAPI schemas and `include_router` support. Behaviour is
  unchanged, and `from fastbridge.fastapi import bridge` keeps working for plain
  Starlette apps as it did in 0.1.0.

### Fixed

- FastAPI 0.165 and newer keep routers added with `include_router` in a lazy wrapper
  instead of flattening them, so those routes were not discovered. They are now.

## [0.1.0] - 2026-11-27

First release.

### Added

- `bridge(app)` for **FastAPI** and **Starlette** (`fastbridge.fastapi`) and
  **Litestar** (`fastbridge.litestar`): adds `POST /mcp` and `GET /utcp` to an
  existing app without touching its endpoints.
- A Django adapter (`fastbridge.django`): add it to `INSTALLED_APPS` and nothing
  else. It installs a middleware that serves both endpoints and runs tool calls
  through the rest of the middleware chain.
- **MCP** over Streamable HTTP (stateless JSON): `initialize`, `ping`,
  `tools/list` and `tools/call`. Endpoint errors are returned as results with
  `isError: true`.
- **UTCP** manual generation with an HTTP call template per tool.
- `mode="opt-in"` with the parameter-less `@tool` marker, and `@hidden`, to
  control what is exposed. The default `mode="all"` exposes every endpoint.
- Schemas from OpenAPI on FastAPI and Litestar; inferred from the route on
  Starlette and Django, with an optional free-form `query` and `body`.
- `Authorization`, `Cookie` and `X-API-Key` are forwarded from the MCP request.
- Django: tool calls over MCP skip CSRF on the internal request, and views that
  UTCP could not call directly (CSRF-protected `POST`) are left out of the
  manual.
- Each framework is an optional extra: `fastbridge[fastapi]`,
  `[starlette]`, `[django]`, `[litestar]`. The core depends only on `httpx`.
- A documentation site, and a CI/CD pipeline covering lint, types, the Python
  3.10 to 3.14 matrix, framework minimums and maximums, per-framework isolation,
  real MCP and UTCP clients, and release to PyPI with Trusted Publishing.

[Unreleased]: https://github.com/korolenkowork/FastBridge/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/korolenkowork/FastBridge/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/korolenkowork/FastBridge/releases/tag/v0.1.0
