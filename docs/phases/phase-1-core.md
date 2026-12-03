# Phase 1 — Core

**When:** December 2026
**Gate:** the seeded-bug benchmark runs end to end and prints its metrics report.
**Depends on:** Phase 0 gate passed.

## Goal

Turn the one-night demo into a solid, extensible core: a real pack interface, the full Security, API and Operations packs, a first score, and a benchmark that tells us whether changes make ProofPR better or worse.

## Tasks

### Pack interface
- [x] `packs/base.py`: every pack gives Tester guidance (prove), deterministic leads (detect) and configuration findings; fix and verify are shared by the harness
- [x] Pack registry and per-pack on/off (`--packs`); severity overrides not yet
- [x] Move the 5 Phase 0 checks into packs

### Security pack (complete)
- [x] Keys leaked in the browser bundle
- [x] IDOR with two test users
- [x] API routes without auth
- [x] No rate limit on login, signup and AI endpoints
- [x] Open CORS
- [x] Plain-text passwords in the database
- [x] Invented or malicious packages: check each dependency exists, is old enough and has real downloads
- [x] Committed `.env` files and secrets in git history

### API pack
- [x] Crash on bad input (fuzzed bodies, wrong types, huge payloads)
- [x] Missing validation and wrong status codes
- [x] No pagination on list endpoints
- [x] Double-submit on create and payment endpoints
- [x] Unverified webhooks (fake "payment succeeded" accepted)

### Operations pack (config checks)
- [x] Logging, error tracking and monitoring present
- [x] Health check endpoint
- [ ] Dev/prod split in config (not yet; `env_not_documented` covers part of it)
- [x] Tests and CI present

### Mapper v2
- [x] Recognise Next.js, Vite + React and Express apps
- [x] Infer required env vars and generate fake values
- [x] Local Postgres container when the app needs a database

### Scoring v1
- [x] Severity levels and weights per pack
- [x] Per-pack score and overall Production Readiness Score in the PR

### Seeded benchmark
- [ ] At least 10 small apps across the supported stacks, each with planted bugs and a ground-truth file (6 done: 18 planted bugs + 1 control app)
- [x] `bench/run.py`: validate and scan modes; reports recall, oracle fix rate (independent truth tests), unmatched findings, cost (proof rate and regression rate not yet)

### Reliability
- [x] Retries on API errors and rate limits
- [x] Resume a crashed scan from its last finished step (`proofpr resume <scan_id>`, checkpoint after the Tester and after every fix)
- [x] Unit tests for tools, guardrails, store and scoring

## Deliverables

- Security, API and Operations packs working on the benchmark apps
- Score v1 in every PR
- First benchmark report (the baseline for every later change)

## Risks

- Apps that won't boot: Mapper v2 plus the static-only fallback.
- Benchmark apps that are too easy: plant bugs the way real vibe-coded apps have them, not textbook versions.
