"""GitHub App support: webhook signatures, app JWTs, installation tokens, and REST calls.

Registering the app needs the owner's GitHub account (docs/github-app.md has the steps);
everything else is here. Required env vars when running as an app:
  GITHUB_APP_ID, GITHUB_APP_PRIVATE_KEY (PEM text or a path to the .pem), GITHUB_WEBHOOK_SECRET
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time
from pathlib import Path

import httpx
import jwt

API = "https://api.github.com"
HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}

# The smallest permissions ProofPR needs, for the app's registration manifest.
MANIFEST_PERMISSIONS = {"contents": "write", "pull_requests": "write", "metadata": "read"}
MANIFEST_EVENTS = ["push", "installation", "installation_repositories"]


def verify_signature(secret: str, body: bytes, signature_header: str | None) -> bool:
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def _private_key() -> str:
    raw = os.environ.get("GITHUB_APP_PRIVATE_KEY", "")
    if raw and not raw.lstrip().startswith("-----BEGIN") and Path(raw).exists():
        return Path(raw).read_text(encoding="utf-8")
    return raw


def app_jwt(app_id: str | None = None, private_key: str | None = None, now: int | None = None) -> str:
    now = now or int(time.time())
    payload = {"iat": now - 60, "exp": now + 9 * 60, "iss": str(app_id or os.environ["GITHUB_APP_ID"])}
    return jwt.encode(payload, private_key or _private_key(), algorithm="RS256")


def installation_token(installation_id: int, client: httpx.Client | None = None) -> str:
    c = client or httpx.Client(timeout=15)
    r = c.post(f"{API}/app/installations/{installation_id}/access_tokens",
               headers={**HEADERS, "Authorization": f"Bearer {app_jwt()}"})
    r.raise_for_status()
    return r.json()["token"]



def open_pull_request(owner_repo: str, token: str, head: str, base: str, title: str, body: str,
                      client: httpx.Client | None = None) -> str:
    """Open the PR, or update the open one for this branch (a resumed scan adds commits to it)."""
    c = client or httpx.Client(timeout=30)
    auth = {**HEADERS, "Authorization": f"Bearer {token}"}
    owner = owner_repo.split("/")[0]
    existing = c.get(f"{API}/repos/{owner_repo}/pulls", headers=auth, params={"head": f"{owner}:{head}", "state": "open"})
    if existing.status_code == 200 and existing.json():
        pr = existing.json()[0]
        c.patch(f"{API}/repos/{owner_repo}/pulls/{pr['number']}", headers=auth, json={"title": title, "body": body}).raise_for_status()
        return pr["html_url"]
    r = c.post(f"{API}/repos/{owner_repo}/pulls", headers=auth,
               json={"title": title, "head": head, "base": base, "body": body, "maintainer_can_modify": True})
    r.raise_for_status()
    return r.json()["html_url"]


def manifest(base_url: str, name: str = "ProofPR") -> dict:
    """The GitHub App manifest (https://docs.github.com/apps/sharing-github-apps/registering-a-github-app-from-a-manifest)."""
    return {
        "name": name,
        "url": base_url,
        "hook_attributes": {"url": f"{base_url}/webhooks/github"},
        "redirect_url": f"{base_url}/github/app-created",
        "public": False,
        "default_permissions": MANIFEST_PERMISSIONS,
        "default_events": MANIFEST_EVENTS,
    }
