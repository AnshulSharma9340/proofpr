"""Static analysis and pack detectors: no Docker, no API key."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from proofpr.analysis import analyze, fake_env_value, static_map
from proofpr.packs import Probe, default_packs
from proofpr.packs.security import find_secrets
from proofpr.packs.stress import DatabasePack, JobsPack
from proofpr.sandbox.images import generate_dockerfile

DEMO = Path(__file__).resolve().parents[1] / "demo-app"


def _repo(tmp_path: Path, files: dict[str, str], track: bool = True) -> Path:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    if track:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    return tmp_path


def test_analyze_demo_app():
    facts = analyze(DEMO)
    assert facts.framework == "express" and facts.port == 3000
    paths = {(r["method"], r["path"]) for r in facts.routes}
    assert ("GET", "/api/notes/:id") in paths and ("POST", "/api/orders") in paths
    m = static_map(facts)
    assert m["health_path"] == "/health"


def test_nextjs_file_routes_and_client_code(tmp_path: Path):
    repo = _repo(tmp_path, {
        "package.json": json.dumps({"dependencies": {"next": "14"}}),
        "app/api/notes/[id]/route.js": "export async function GET(req, { params }) {}\nexport async function DELETE() {}",
        "app/(shop)/api/orders/route.ts": "export const POST = async () => {}",
        "pages/api/users/[userId].js": "export default function handler(req, res) {}",
        "app/page.js": "'use client';\nexport default function P() { fetch('https://api.example/x') }",
    }, track=False)
    facts = analyze(repo)
    routes = {(r["method"], r["path"]) for r in facts.routes}
    assert {("GET", "/api/notes/:id"), ("DELETE", "/api/notes/:id"), ("POST", "/api/orders"), ("ANY", "/api/users/:userId")} <= routes
    hints = {h.check for p in default_packs() for h in p.hints(facts, Probe(None, {}))}
    assert "idor" in hints and "missing_timeout" not in hints  # client-side fetch is not a server timeout problem


def test_env_vars_and_fake_values(tmp_path: Path):
    repo = _repo(tmp_path, {
        "package.json": json.dumps({"dependencies": {"express": "4", "pg": "8"}, "scripts": {"start": "node index.js"}}),
        "index.js": "const db = process.env.DATABASE_URL; const k = process.env['STRIPE_SECRET_KEY']; app.listen(process.env.PORT || 8080)",
        ".env.example": "MAILER_URL=\n",
    })
    facts = analyze(repo)
    assert facts.env_vars == ["DATABASE_URL", "MAILER_URL", "STRIPE_SECRET_KEY"]
    assert facts.port == 8080 and facts.data_stores == ["postgres"]
    assert fake_env_value("DATABASE_URL").startswith("postgres://")
    assert fake_env_value("MAILER_URL") == "http://proofpr-stub:8080"
    assert fake_env_value("STRIPE_SECRET_KEY").startswith("proofpr-fake-")


def test_find_secrets():
    js = 'const ADMIN_API_KEY = "demo_admin_key_7f3a9c2e1b5d4086"; const pk = "pk_live_abcdefghijklmnop"; const s = "sk_live_' + "a" * 24 + '"'
    labels = [f[0] for f in find_secrets(js)]
    assert any("ADMIN_API_KEY" in label for label in labels)
    assert "Stripe secret key" in labels
    assert not any("pk_live" in f[2] for f in find_secrets('const publishableKey = "pk_live_abcdefghijklmnop"'))


def test_demo_hints_and_advisories():
    facts = analyze(DEMO)
    packs = default_packs()
    explorer = {"scripts": [{"url": "/app.js", "content": (DEMO / "public" / "app.js").read_text()}]}
    hints = [h for p in packs for h in p.hints(facts, Probe(None, explorer))]
    checks = {h.check for h in hints}
    assert {"leaked_secret", "no_rate_limit", "idor", "double_submit", "crash_on_bad_input", "plaintext_passwords"} <= checks
    advisories = {a.check for p in packs for a in p.advisories(facts)}
    assert {"no_tests", "no_ci", "no_logging", "no_error_tracking"} <= advisories
    assert "no_health_check" not in advisories  # the demo has /health


def test_committed_env_file(tmp_path: Path):
    repo = _repo(tmp_path, {"package.json": "{}", ".env": "OPENAI_API_KEY=sk-123\n# comment\nDB=x\n", ".env.example": "A=\n"})
    advisories = [a for p in default_packs() for a in p.advisories(analyze(repo))]
    env = [a for a in advisories if a.check == "committed_env"]
    assert len(env) == 1 and "OPENAI_API_KEY" in env[0].evidence and "sk-123" not in env[0].evidence


def test_secret_still_in_git_history(tmp_path: Path):
    repo = _repo(tmp_path, {"package.json": "{}", "config.js": 'const key = "sk_live_' + "b" * 24 + '";\n'})
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(git + ["commit", "-q", "-m", "add key"], cwd=repo, check=True)
    (repo / "config.js").write_text("const key = process.env.STRIPE_KEY;\n")
    subprocess.run(git + ["commit", "-q", "-am", "move key to env"], cwd=repo, check=True)
    found = [a for p in default_packs() for a in p.advisories(analyze(repo)) if a.check == "secret_in_history"]
    assert len(found) == 1 and "config.js" in found[0].location and "b" * 24 not in found[0].evidence


def test_supabase_firebase_prisma_advisories(tmp_path: Path):
    repo = _repo(tmp_path, {
        "package.json": json.dumps({"dependencies": {"@supabase/supabase-js": "2", "@prisma/client": "5"}}),
        "supabase/migrations/001.sql": "create table profiles (id uuid);\ncreate table todos (id int);\n"
                                       "alter table profiles enable row level security;\n",
        "firestore.rules": "service cloud.firestore { match /{d=**} { allow read, write: if true; } }",
        "prisma/schema.prisma": 'datasource db { provider = "postgresql" }\n'
                                "model Post {\n  id Int @id\n  authorId Int\n  author User @relation(fields: [authorId], references: [id])\n}\n",
    })
    found = {a.check: a for a in DatabasePack().advisories(analyze(repo))}
    assert "todos" in found["supabase_rls_disabled"].evidence and "profiles" not in found["supabase_rls_disabled"].evidence
    assert "firebase_open_rules" in found
    assert "Post.authorId" in found["missing_fk_index"].evidence


def test_in_process_scheduler(tmp_path: Path):
    repo = _repo(tmp_path, {"package.json": json.dumps({"dependencies": {"express": "4"}}),
                            "jobs.js": "setInterval(sendDigestEmails, 3600000)"})
    assert [a.check for a in JobsPack().advisories(analyze(repo))] == ["in_process_scheduler"]


def test_sql_flavour_respects_prisma_provider(tmp_path: Path):
    from types import SimpleNamespace
    from proofpr.sandbox.docker import Sandbox
    sb = Sandbox.__new__(Sandbox)
    for provider, expected in (("sqlite", None), ("postgresql", "postgres"), ("mysql", "mysql")):
        repo = tmp_path / provider
        (repo / "prisma").mkdir(parents=True)
        (repo / "prisma" / "schema.prisma").write_text(f'datasource db {{\n  provider = "{provider}"\n  url = env("DATABASE_URL")\n}}\n')
        sb.repo_dir, sb.facts = repo, SimpleNamespace(data_stores=["prisma"])
        assert sb._sql_flavour() == expected


def test_generated_dockerfiles(tmp_path: Path):
    nxt = analyze(_repo(tmp_path / "n", {"package.json": json.dumps({"dependencies": {"next": "14"}, "scripts": {"build": "next build", "start": "next start"}})}, track=False))
    text = generate_dockerfile(nxt, 3000, {"NEXT_PUBLIC_X": "proofpr-test"})
    assert "RUN npm run build" in text and 'CMD ["npm", "start"]' in text and 'ENV NEXT_PUBLIC_X="proofpr-test"' in text
    vite = analyze(_repo(tmp_path / "v", {"package.json": json.dumps({"devDependencies": {"vite": "5"}, "scripts": {"build": "vite build"}})}, track=False))
    assert '"vite", "preview", "--host", "0.0.0.0"' in generate_dockerfile(vite, 4173, {})
    py = analyze(_repo(tmp_path / "p", {"requirements.txt": "fastapi\n", "main.py": "app = FastAPI()"}, track=False))
    assert '"uvicorn", "main:app"' in generate_dockerfile(py, 8000, {})
