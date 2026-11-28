# Phase 0 — MVP

**When:** tonight (2026-11-28), about 7 hours
**Gate:** `proofpr scan <demo-repo-url>` opens a PR that fixes at least 3 of the 5 planted bugs, each with a proof test that failed before the fix and passes after it.
**Depends on:** nothing. This is the first phase.

## Goal

Run the full loop once, end to end, on one stack: clone, boot, hunt, prove, fix, verify, publish. It doesn't need to be general yet; it needs to be real.

## Before we start

| Item | Status |
| --- | --- |
| Git 2.47, Python 3.12, Node 24, Docker 29.4 | Installed |
| GitHub CLI, logged in | Done |
| Docker Desktop running | Check at step 0.1 |
| Claude API key in `ANTHROPIC_API_KEY` | Needed (set it with `setx`, never paste it in chat or code) |
| Playwright with Chromium | Installed at step 0.1 |

## In scope

- One stack: Node + Express backend, plain HTML/JS frontend, SQLite.
- The 5 Phase 0 checks: leaked keys, IDOR, no rate limit, double-submit, crash on bad input.
- CLI only. Equal score weights for now.

## Out of scope

Dashboard, GitHub App, other frameworks, stress and chaos tests, Supabase and Firebase.

## The demo app (`proofpr-demo-app`)

A small notes-and-orders app, written the way a vibe coder would write it, with 5 planted bugs:

| # | Bug | Where | How ProofPR proves it |
| --- | --- | --- | --- |
| 1 | Leaked API key | A fake secret key inside the frontend JS | Download the JS the browser receives and find the key |
| 2 | IDOR | `GET /api/notes/:id` returns any user's note | Log in as user A, read user B's note |
| 3 | No rate limit | `POST /api/login` | 200 login attempts in 10 seconds, none blocked |
| 4 | Double-submit | `POST /api/orders` | Two identical requests at once create two orders |
| 5 | Crash on bad input | `POST /api/profile` | Send broken JSON and missing fields; the server returns 500 or dies |

The keys planted in the demo app are fake. The app gets a `Dockerfile` and a `/health` endpoint, and it is pushed to the user's GitHub as its own repo.

## Tasks

### 0.1 Setup (20 min)
- [ ] Create the `proofpr/` package layout from ARCHITECTURE.md section 7
- [ ] Create a virtual environment; install `anthropic`, `docker`, `playwright`, `typer`, `httpx`, `pytest`
- [ ] Run `playwright install chromium`
- [ ] Check that Docker is running and `ANTHROPIC_API_KEY` is set; fail with a clear message if not
- [ ] `git init`, `.gitignore` (venv, `.env`, scan folders)

### 0.2 Demo app (30 min)
- [ ] Build the app with the 5 planted bugs
- [ ] Add the `Dockerfile` and `/health`
- [ ] Push it to GitHub as `proofpr-demo-app`

### 0.3 Sandbox (1 h) — `sandbox/docker.py`
- [ ] Clone the target repo into a per-scan work folder
- [ ] Build the image (use the repo's `Dockerfile`, or generate one for Node)
- [ ] Create a per-scan Docker network; run the app with CPU and memory limits, no privileged mode
- [ ] Wait for `/health` (or `/`) to answer, with a timeout; capture logs on failure
- [ ] Start a runner container (Python + Playwright) on the same network for proof tests
- [ ] Tear down containers, network and image at the end

### 0.4 Harness core (1 h) — `harness/`
- [ ] `loop.py`: agent loop on the Messages API with tool use, streaming, adaptive thinking, effort high
- [ ] Tool registry with JSON schemas: `run_shell`, `read_file`, `search_code`, `edit_file`, `http_request`, `write_proof_test`, `run_proof_test`
- [ ] Guardrails: spending cap per scan, loop detector, tools always routed to the scan's containers
- [ ] `trace.py`: one JSONL line per model call and tool call (time, tokens, cost)

### 0.5 Hunters and checks (1.5 h)
- [ ] Mapper: list routes, pages and env vars from the code; write the app map
- [ ] Explorer: Playwright crawl of every page; console errors, failed requests, screenshots
- [ ] Attacker: run the 5 checks against the running app; for each suspect, write a proof test and run it
- [ ] Record findings as suspected, then proven or dropped

### 0.6 Fix and verify (1 h)
- [ ] Fixer: smallest patch per proven finding, inside the container's copy of the repo
- [ ] Rebuild and restart the app after each patch
- [ ] Verifier (separate context): rerun the proof test and the Explorer crawl; accept or reject
- [ ] Retry rejected fixes up to the scan's retry setting (default 3); then mark as not fixed

### 0.7 Publisher (30 min) — `publisher.py`
- [ ] Create the branch `proofpr/scan-<id>`, one commit per accepted fix
- [ ] Push and open the PR with `gh pr create`
- [ ] PR body: score, a table of findings, and for each fix a plain-English explanation, the failing output before and the passing output after

### 0.8 End to end (1 h)
- [ ] Run `proofpr scan <demo-repo-url>` and fix whatever breaks
- [ ] Check the gate: at least 3 of 5 bugs fixed with proof
- [ ] Note the cost and time of the run for the report

## Deliverables

- `proofpr scan <repo-url>` working on the demo app
- An open PR on `proofpr-demo-app` with proof inside
- The scan's trace file, with its cost and time

## Risks tonight

- Docker or Playwright problems on Windows: test the sandbox first and keep a 1-hour buffer.
- An agent going in circles: the loop detector and the spending cap stop it.
