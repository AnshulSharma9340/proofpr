"""Helper images ProofPR builds once: the proof-test runner and the third-party stub server.
Also generates a Dockerfile for repos that don't ship one."""

from __future__ import annotations

import io
import re
import tarfile

RUNNER_DOCKERFILE = """FROM python:3.12-slim
RUN pip install --no-cache-dir pytest==8.3.4 httpx==0.28.1
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /proofs
"""

STUB_SERVER = r'''
import json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

STATE = {"delay_ms": 0, "status": 200, "log": []}
LOCK = threading.Lock()

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle(self):
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        url = urlparse(self.path)
        if url.path == "/__proofpr/config":
            q = parse_qs(url.query)
            with LOCK:
                if "delay_ms" in q: STATE["delay_ms"] = int(q["delay_ms"][0])
                if "status" in q: STATE["status"] = int(q["status"][0])
            return self._send(200, {k: v for k, v in STATE.items() if k != "log"})
        if url.path == "/__proofpr/log":
            with LOCK:
                return self._send(200, STATE["log"][-200:])
        if url.path == "/__proofpr/reset":
            with LOCK:
                STATE.update(delay_ms=0, status=200, log=[])
            return self._send(200, {"reset": True})
        with LOCK:
            STATE["log"].append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body[:5000], "at": time.time()})
            del STATE["log"][:-500]
            delay, status = STATE["delay_ms"], STATE["status"]
        time.sleep(delay / 1000)
        self._send(status, {"ok": status < 400, "id": "stub_" + str(int(time.time() * 1000)), "status": "succeeded" if status < 400 else "failed"})

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

    def log_message(self, *args):
        pass

ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
'''

STUB_DOCKERFILE = """FROM python:3.12-slim
COPY stub.py /stub.py
EXPOSE 8080
CMD ["python", "-u", "/stub.py"]
"""

LOADGEN = r'''
"""ProofPR load generator: ramps concurrency and reports latency and errors per step."""
import argparse, asyncio, json, statistics, time
import httpx

async def worker(client, args, stop, results):
    while time.monotonic() < stop:
        t = time.monotonic()
        try:
            r = await client.request(args.method, args.url, content=args.body.encode() if args.body else None,
                                     headers={"content-type": "application/json", **json.loads(args.headers)})
            results.append((time.monotonic() - t, r.status_code))
        except Exception as e:
            results.append((time.monotonic() - t, type(e).__name__))

async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url"); p.add_argument("--method", default="GET"); p.add_argument("--body", default="")
    p.add_argument("--headers", default="{}"); p.add_argument("--steps", default="5,10,25,50,100")
    p.add_argument("--seconds", type=float, default=5)
    args = p.parse_args()
    report = []
    async with httpx.AsyncClient(timeout=10, limits=httpx.Limits(max_connections=1000)) as client:
        for users in [int(s) for s in args.steps.split(",")]:
            results = []
            stop = time.monotonic() + args.seconds
            await asyncio.gather(*(worker(client, args, stop, results) for _ in range(users)))
            lat = sorted(r[0] * 1000 for r in results) or [0]
            errors = sum(1 for r in results if not isinstance(r[1], int) or r[1] >= 500)
            report.append({
                "users": users, "requests": len(results), "rps": round(len(results) / args.seconds, 1),
                "p50_ms": round(statistics.median(lat), 1), "p95_ms": round(lat[int(len(lat) * 0.95) - 1], 1),
                "error_rate": round(errors / max(1, len(results)), 3),
                "errors": sorted({str(r[1]) for r in results if not isinstance(r[1], int) or r[1] >= 500})[:5],
            })
    print(json.dumps(report))

asyncio.run(main())
'''


def context_tar(files: dict[str, str]) -> io.BytesIO:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, text in files.items():
            data = text.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    buf.seek(0)
    return buf


def generate_dockerfile(facts, port: int, env: dict[str, str]) -> str:
    """A best-effort Dockerfile for a repo that has none."""
    env_lines = "\n".join(f"ENV {k}={_quote(v)}" for k, v in sorted(env.items()) if re.fullmatch(r"[A-Z][A-Z0-9_]*", k))
    if facts is not None and facts.language == "python":
        return _python_dockerfile(facts, port, env_lines)
    scripts = facts.scripts if facts is not None else {}
    framework = facts.framework if facts is not None else "express"
    files = set(facts.files) if facts is not None else set()
    if "pnpm-lock.yaml" in files and "package-lock.json" not in files:
        install = "RUN corepack enable && pnpm install --no-frozen-lockfile"
    elif "yarn.lock" in files and "package-lock.json" not in files:
        install = "RUN corepack enable && yarn install"
    else:
        install = "RUN npm install"
    prisma = facts is not None and facts.has_dep("prisma", "@prisma/client")
    build_steps = []
    if prisma:
        build_steps.append("RUN npx prisma generate || true")
    if "build" in scripts:
        build_steps.append("RUN npm run build")
    if framework == "vite" and "start" not in scripts:
        start = f'["npx", "vite", "preview", "--host", "0.0.0.0", "--port", "{port}"]'
    elif "start" in scripts:
        start = '["npm", "start"]'
    else:
        main = facts.package.get("main") if facts is not None else None
        entry = main or next((f for f in ("server.js", "index.js", "app.js", "src/index.js", "src/server.js") if f in files), "index.js")
        start = f'["node", "{entry}"]'
    if prisma:
        start = f'["sh", "-c", "npx prisma db push --skip-generate --accept-data-loss || true; exec {" ".join(_unjson(start))}"]'
    return "\n".join([
        "FROM node:22-alpine",
        "WORKDIR /app",
        # Nothing about a scanned app should leave the sandbox, including build telemetry.
        "ENV NEXT_TELEMETRY_DISABLED=1 NUXT_TELEMETRY_DISABLED=1 ASTRO_TELEMETRY_DISABLED=1 DO_NOT_TRACK=1",
        "COPY package*.json yarn.lock* pnpm-lock.yaml* ./",
        install,
        "COPY . .",
        env_lines,
        *build_steps,
        f"ENV PORT={port} HOST=0.0.0.0 HOSTNAME=0.0.0.0",
        f"EXPOSE {port}",
        f"CMD {start}",
        "",
    ])


def _python_dockerfile(facts, port: int, env_lines: str) -> str:
    files = set(facts.files)
    module = next((m for m in ("main", "app", "server", "api") if f"{m}.py" in files), "main")
    if facts.framework == "fastapi":
        start = f'["uvicorn", "{module}:app", "--host", "0.0.0.0", "--port", "{port}"]'
    elif facts.framework == "flask":
        start = f'["flask", "--app", "{module}", "run", "--host", "0.0.0.0", "--port", "{port}"]'
    elif facts.framework == "django":
        start = f'["python", "manage.py", "runserver", "0.0.0.0:{port}"]'
    else:
        start = f'["python", "{module}.py"]'
    install = "RUN pip install --no-cache-dir -r requirements.txt" if "requirements.txt" in files else "RUN pip install --no-cache-dir ."
    extra = " uvicorn" if facts.framework == "fastapi" else ""
    return "\n".join([
        "FROM python:3.12-slim",
        "WORKDIR /app",
        "COPY . .",
        install + (f" && pip install --no-cache-dir{extra}" if extra else ""),
        env_lines,
        f"ENV PORT={port}",
        f"EXPOSE {port}",
        f"CMD {start}",
        "",
    ])


def _quote(value: str) -> str:
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unjson(start: str) -> list[str]:
    import json
    return json.loads(start)
