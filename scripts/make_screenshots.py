"""Regenerate docs/mcp.png and docs/utcp.png from a *live* run of examples/fastapi_app.py.

    PYTHONPATH=src python scripts/make_screenshots.py

Needs: uvicorn, httpx, fastapi (see pyproject extras) and Google Chrome (headless screenshot).
"""

import html
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
PORT = 8011
BASE = f"http://127.0.0.1:{PORT}"
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

CSS = """
body{font:14px/1.5 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#fff;color:#1f2328;margin:0;padding:28px 32px}
h1{font-size:20px;margin:0 0 4px} .sub{color:#656d76;margin-bottom:20px}
.card{border:1px solid #d0d7de;border-radius:8px;margin-bottom:16px;overflow:hidden}
.card h2{font-size:12px;color:#656d76;background:#f6f8fa;margin:0;padding:8px 14px;border-bottom:1px solid #d0d7de}
.card h2 b{color:#0969da;font-weight:600}
pre{margin:0;padding:12px 14px;font:12.5px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap;word-break:break-word}
table{border-collapse:collapse;width:100%} td,th{padding:7px 14px;text-align:left;border-bottom:1px solid #eaeef2;vertical-align:top}
th{font-size:12px;color:#656d76;font-weight:600} tr:last-child td{border-bottom:0}
code{font:12.5px ui-monospace,Menlo,monospace;background:#eff1f3;padding:1px 5px;border-radius:4px}
.k{color:#0550ae}.s{color:#0a3069}.n{color:#953800}.b{color:#cf222e}
.ok{color:#1a7f37;font-weight:600}.err{color:#cf222e;font-weight:600}
"""


def colour(obj) -> str:
    """Tiny JSON syntax highlighter."""
    out = html.escape(json.dumps(obj, indent=2))
    import re

    out = re.sub(r"(&quot;[^&]*?&quot;)(\s*:)", r'<span class="k">\1</span>\2', out)
    out = re.sub(r"(: )(&quot;.*?&quot;)", r'\1<span class="s">\2</span>', out)
    out = re.sub(r"(: )(-?\d+\.?\d*)", r'\1<span class="n">\2</span>', out)
    out = re.sub(r"(: )(true|false|null)", r'\1<span class="b">\2</span>', out)
    return out


def page(title: str, sub: str, body: str) -> str:
    return f"<!doctype html><meta charset=utf-8><style>{CSS}</style><h1>{title}</h1><div class=sub>{sub}</div>{body}"


def card(head: str, content: str, raw: bool = False) -> str:
    return f"<div class=card><h2>{head}</h2>{content if raw else f'<pre>{content}</pre>'}</div>"


def shot(html_text: str, out: Path, height: int):
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html_text)
    subprocess.run(
        [
            CHROME,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=2",
            f"--window-size=980,{height}",
            f"--screenshot={out}",
            f"file://{f.name}",
        ],
        check=True,
        capture_output=True,
    )
    os.unlink(f.name)


def main():
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    srv = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "fastapi_app:app",
            "--app-dir",
            str(ROOT / "examples"),
            "--port",
            str(PORT),
            "--log-level",
            "warning",
        ],
        env=env,
    )
    try:
        for _ in range(50):
            try:
                httpx.get(BASE + "/utcp")
                break
            except httpx.TransportError:
                time.sleep(0.2)

        # ---- UTCP: one GET, a manual comes back; clients then call the endpoints directly
        manual = httpx.get(BASE + "/utcp").json()
        rows = "".join(
            f"<tr><td><code>{html.escape(t['name'])}</code></td>"
            f"<td><code>{t['tool_call_template']['http_method']} {html.escape(t['tool_call_template']['url'].replace(BASE, ''))}</code></td>"
            f"<td>{html.escape(t['description'])}</td></tr>"
            for t in manual["tools"]
        )
        first = dict(manual, tools=manual["tools"][:1])
        body = card(
            "<b>GET</b> /utcp &nbsp;→&nbsp; tools",
            f"<table><tr><th>name</th><th>how a client calls it</th><th>description</th></tr>{rows}</table>",
            raw=True,
        ) + card("<b>GET</b> /utcp &nbsp;→&nbsp; raw manual (first tool)", colour(first))
        shot(
            page(
                "UTCP manual",
                "FastAPI example · <code>bridge(app)</code> · clients call the endpoints directly, no proxy",
                body,
            ),
            ROOT / "docs" / "utcp.png",
            990,
        )

        # ---- MCP: JSON-RPC over POST /mcp, replayed exactly as a client would send it
        def rpc(method, params=None, id_=1):
            req = {"jsonrpc": "2.0", "id": id_, "method": method, **({"params": params} if params else {})}
            return req, httpx.post(BASE + "/mcp", json=req).json()

        _, listed = rpc("tools/list")
        names = "".join(
            f"<tr><td><code>{html.escape(t['name'])}</code></td>"
            f"<td>{html.escape(', '.join(t['inputSchema']['properties']))}</td><td>{html.escape(t['description'])}</td></tr>"
            for t in listed["result"]["tools"]
        )
        call_req, call = rpc("tools/call", {"name": "get_item", "arguments": {"item_id": 1}}, 2)
        bad_req, bad = rpc("tools/call", {"name": "get_item", "arguments": {"item_id": 99}}, 3)

        def payload(r):
            return json.loads(r["result"]["content"][0]["text"])

        def flag(r):
            if r["result"]["isError"]:
                return "<span class=err>isError: true</span>"
            return "<span class=ok>isError: false</span>"

        body = (
            card(
                "<b>tools/list</b> &nbsp;→&nbsp; tools",
                f"<table><tr><th>name</th><th>inputs</th><th>description</th></tr>{names}</table>",
                raw=True,
            )
            + card(f"<b>tools/call</b> get_item &nbsp;{flag(call)}", colour(call_req) + "\n\n" + colour(payload(call)))
            + card(
                f"<b>tools/call</b> get_item (missing) &nbsp;{flag(bad)}",
                colour(bad_req["params"]) + "\n\n" + colour(payload(bad)),
            )
        )
        shot(
            page("MCP server", "FastAPI example · <code>POST /mcp</code> · JSON-RPC, Streamable HTTP", body),
            ROOT / "docs" / "mcp.png",
            1060,
        )
    finally:
        srv.terminate()


if __name__ == "__main__":
    main()
