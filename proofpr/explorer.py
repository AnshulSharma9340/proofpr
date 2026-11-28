"""Explorer: crawls the running app in headless Chromium.

Only our own crawler code runs on the host; the target pages run inside
Chromium's sandbox, and the app itself runs in Docker.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urljoin, urlparse

from playwright.sync_api import sync_playwright

MAX_SCRIPT_CHARS = 40_000


def explore(base_url: str, shots_dir: Path, max_pages: int = 15, tag: str = "page") -> dict:
    shots_dir.mkdir(parents=True, exist_ok=True)
    origin = urlparse(base_url).netloc
    queue = [base_url.rstrip("/") + "/"]
    seen: set[str] = set()
    pages: list[dict] = []
    scripts: dict[str, str] = {}
    console: list[str] = []
    failed: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        page = context.new_page()
        page.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: console.append(f"uncaught: {e}"))
        page.on("requestfailed", lambda r: failed.append(f"{r.method} {r.url} failed: {r.failure}"))
        page.on("response", lambda r: failed.append(f"{r.request.method} {r.url} -> {r.status}") if r.status >= 400 else None)

        while queue and len(pages) < max_pages:
            url = queue.pop(0).split("#")[0]
            if url in seen:
                continue
            seen.add(url)
            console.clear()
            failed.clear()
            try:
                response = page.goto(url, wait_until="networkidle", timeout=20_000)
                status = response.status if response else None
            except Exception as e:
                pages.append({"url": url, "error": f"{type(e).__name__}: {e}"[:500]})
                continue

            shot = shots_dir / f"{tag}-{len(pages) + 1}.png"
            try:
                page.screenshot(path=str(shot), full_page=True)
            except Exception:
                shot = None

            for src in page.eval_on_selector_all("script[src]", "els => els.map(e => e.src)"):
                if urlparse(src).netloc == origin and src not in scripts:
                    try:
                        scripts[src] = context.request.get(src).text()[:MAX_SCRIPT_CHARS]
                    except Exception as e:
                        scripts[src] = f"(could not download: {e})"
            for i, code in enumerate(page.eval_on_selector_all("script:not([src])", "els => els.map(e => e.textContent)")):
                if code and code.strip():
                    scripts[f"inline script {i + 1} on {url}"] = code[:MAX_SCRIPT_CHARS]

            for href in page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)"):
                target = urljoin(url, href).split("#")[0]
                if urlparse(target).netloc == origin and target not in seen:
                    queue.append(target)

            pages.append({
                "url": url,
                "status": status,
                "title": page.title(),
                "console_errors": list(console),
                "failed_requests": list(failed),
                "screenshot": str(shot) if shot else None,
            })
        browser.close()

    return {"pages": pages, "scripts": [{"url": u, "content": c} for u, c in scripts.items()]}


def error_signatures(result: dict) -> set[str]:
    """Console errors and failed requests, for spotting new ones after a fix.
    Ports, ids and timestamps are normalised so only genuinely new errors count."""
    import re

    def norm(text: str) -> str:
        text = re.sub(r"https?://[^/\s]+", "", text)  # host:port changes between runs
        return re.sub(r"\d+", "N", text)[:300]

    sigs: set[str] = set()
    for page in result.get("pages", []):
        path = norm(page.get("url", ""))
        if "error" in page:
            sigs.add(f"page {path} failed to load")
        for e in page.get("console_errors", []):
            sigs.add(f"console: {norm(e)}")
        for e in page.get("failed_requests", []):
            sigs.add(f"request: {norm(e)}")
    return sigs
