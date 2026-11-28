"""Tools that talk to the running app inside the sandbox."""

from __future__ import annotations

import httpx

from . import Tool, ToolError, obj
from ...context import ScanContext

SHOWN_HEADERS = ("content-type", "set-cookie", "location", "access-control-allow-origin", "retry-after", "x-ratelimit-remaining")


def app_tools(ctx: ScanContext) -> list[Tool]:
    def http_request(inp: dict) -> str:
        sb = ctx.sandbox
        sb.ensure_running()
        path = inp["path"]
        if path.startswith(("http://", "https://")):  # accept a full URL, but only ever call the sandboxed app
            from urllib.parse import urlsplit
            parts = urlsplit(path)
            path = parts.path + (f"?{parts.query}" if parts.query else "")
        if not path.startswith("/"):
            path = "/" + path
        url = sb.host_url + path
        kwargs = {"headers": inp.get("headers", {}), "timeout": 15, "follow_redirects": False}
        if "json_body" in inp:
            kwargs["json"] = inp["json_body"]
        elif "raw_body" in inp:
            kwargs["content"] = inp["raw_body"].encode("utf-8")
        try:
            r = httpx.request(inp["method"], url, **kwargs)
            shown = "\n".join(f"{k}: {v}" for k, v in r.headers.items() if k.lower() in SHOWN_HEADERS)
            result = f"HTTP {r.status_code}\n{shown}\n\n{r.text[:30000]}"
        except httpx.HTTPError as e:
            result = f"Request failed: {type(e).__name__}: {e}"
        if sb.ensure_running():
            result += (
                "\n\n[harness] The app process crashed during this request and was restarted with fresh state. "
                "Use get_app_logs to see the crash."
            )
        return result

    def get_app_logs(inp: dict) -> str:
        logs = ctx.sandbox.logs(inp.get("tail", 100))
        if ctx.sandbox.crash_count:
            last = ctx.evidence_dir / f"crash-{ctx.sandbox.crash_count}.log"
            if last.exists():
                logs = f"--- log of the last crash ---\n{last.read_text(encoding='utf-8')}\n--- current app log ---\n{logs}"
        return logs or "(no output)"

    return [
        Tool(
            "http_request",
            "Send one HTTP request to the app running in the sandbox. Use a path like /api/login, not a full URL.",
            obj({
                "method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]},
                "path": {"type": "string"},
                "headers": {"type": "object"},
                "json_body": {"description": "A JSON body. Sets content-type to application/json."},
                "raw_body": {"type": "string", "description": "A raw body, e.g. malformed JSON. Set content-type yourself."},
            }, ["method", "path"]),
            http_request,
        ),
        Tool(
            "get_app_logs",
            "Read the app's server log (including the log of its last crash, if it crashed).",
            obj({"tail": {"type": "integer", "description": "Number of lines. Default 100."}}),
            get_app_logs,
        ),
    ]


def shell_tool(ctx: ScanContext) -> Tool:
    def run_shell(inp: dict) -> str:
        if ctx.sandbox is None:
            raise ToolError("The sandbox is not running.")
        code, output = ctx.sandbox.run_shell(inp["command"], timeout=inp.get("timeout_seconds", 120))
        return f"exit code {code}\n{output[-20000:]}"

    return Tool(
        "run_shell",
        "Run a shell command in a throwaway container with the repo at /work (no network). "
        "Good for syntax checks such as `node --check server.js`.",
        obj({
            "command": {"type": "string"},
            "timeout_seconds": {"type": "integer"},
        }, ["command"]),
        run_shell,
    )
