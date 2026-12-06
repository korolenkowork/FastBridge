# Compatibility

The table below is what the test suite has been run against. The minimums are
checked by installing exactly those versions and running the suite; nothing here
is inferred from changelogs.

## Supported versions

| | Minimum | Newest tested |
|---|---|---|
| **Python** | 3.10 | **3.14** |
| **Starlette** | 0.36.3 | **1.10.0** |
| **FastAPI** | 0.110 | **0.165.0** |
| **Django** | 4.2 | **6.1.3** |
| **Flask** | 3.0 | **3.1.3** |
| **Litestar** | 2.4 | **2.25.0** |

Only `httpx` is required. Each framework is an optional extra
(`fastbridge[fastapi]`, `[starlette]`, `[flask]`, `[django]`, `[litestar]`), so installing
FastBridge never pulls in a framework you do not use.

!!! note "Protocol clients"
    The real-client tests ran against the official MCP Python SDK **2.3.0** and
    `python-utcp` **1.2.0**. Those are test tools, not dependencies: the library
    never imports them.

## How each bound is verified

| CI job | What it pins | What it proves |
|---|---|---|
| `test` | nothing, resolves current | Works on Python 3.10 to 3.14, on Linux, macOS and Windows |
| `floor` | the minimums in the table, per framework | The declared minimums are real |
| `ceiling` | the newest-tested versions in the table | The documented maximums are real |
| `isolation` | one framework installed alone | Each adapter works without the others, and the core imports none of them |
| `clients` | the official MCP and UTCP clients | The protocol output works with real clients, not only with our own parsing |
| `upstream` | latest, unpinned, non-blocking | Warns when a newer release lands |

The `ceiling` and `floor` jobs confirm the pins actually resolved to the requested
versions, so a silent change cannot make them pass for the wrong reason.

!!! info "What has run where"
    Python 3.12 and 3.14 were exercised while developing. The rest of the Python
    range, macOS and Windows are covered by the CI matrix on each run.

## Why there is no upper bound in the metadata

`pyproject.toml` declares minimums only, even though a tested ceiling is recorded
above. That is deliberate.

An upper bound in package metadata propagates into every downstream resolution.
If this package capped Django at 6.1, then the day 6.2 ships, every application
depending on both would have to hold Django back or drop this library, and only a
new release here could unblock them. A stale line in this table is a much cheaper
mistake.

So the ceiling lives in CI, where it is a *claim about what has been tested*
rather than a *constraint on what may be installed*. Newer versions very likely
work; they just have not been verified yet.

## When a newer release appears

The `upstream` job runs weekly against the latest releases and may fail without
blocking anything. Two outcomes:

- **It passes** and reports drift. Bump the `CEILING_*` values in
  [`.github/workflows/ci.yml`](https://github.com/korolenkowork/FastBridge/blob/main/.github/workflows/ci.yml)
  and the table above in one commit, backed by that passing run.
- **It fails.** Upstream changed something. The frozen `ceiling` job still
  passes, so released versions keep working while the break is fixed.

## Version-specific notes

### FastAPI pins Starlette narrowly

Each FastAPI release constrains Starlette to a tight range, so the two minimums
cannot be chosen independently. FastAPI 0.110 is the first release that allows
Starlette 0.36.3. If you see a resolver conflict that mentions both, this is why.

### Old test clients and httpx

Only relevant if you run FastBridge's own tests against an old framework:
Starlette's and Litestar's older `TestClient` used the `app=` shortcut that
`httpx` removed in 0.28, so the `floor` jobs install `httpx<0.28`. Starlette 1.0
and later use `httpx2` instead.

### Litestar below 2.4

Not supported. The suite fails on Litestar 2.0, and nothing between 2.0 and 2.4
has been checked, so the minimum is set at the oldest version that passes.

### Django and Python

Django 6 needs Python 3.12 or newer. Django 4.2 supports 3.10. The resolver picks
a compatible pair on its own.
