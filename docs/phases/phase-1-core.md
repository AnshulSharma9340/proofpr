# Phase 1 — Core

**When:** December 2026
**Gate:** the seeded-bug benchmark runs end to end and prints its metrics report.
**Depends on:** Phase 0 gate passed.

## Goal

Turn the one-night demo into a solid, extensible core: a real pack interface, the full Security, API and Operations packs, a first score, and a benchmark that tells us whether changes make ProofPR better or worse.

## Tasks

### Pack interface
- [ ] `packs/base.py`: `detect`, `prove`, `fix_hint`, `verify` for every pack
- [ ] Pack registry and per-pack settings (on/off, severity overrides)
- [ ] Move the 5 Phase 0 checks into packs

### Security pack (complete)
- [ ] Keys leaked in the browser bundle
- [ ] IDOR with two test users
- [ ] API routes without auth
- [ ] No rate limit on login, signup and AI endpoints
- [ ] Open CORS
- [ ] Plain-text passwords in the database
- [ ] Invented or malicious packages: check each dependency exists, is old enough and has real downloads
- [ ] Committed `.env` files and secrets in git history

### API pack
- [ ] Crash on bad input (fuzzed bodies, wrong types, huge payloads)
- [ ] Missing validation and wrong status codes
- [ ] No pagination on list endpoints
- [ ] Double-submit on create and payment endpoints
- [ ] Unverified webhooks (fake "payment succeeded" accepted)

### Operations pack (config checks)
- [ ] Logging, error tracking and monitoring present
- [ ] Health check endpoint
- [ ] Dev/prod split in config
- [ ] Tests and CI present

### Mapper v2
- [ ] Recognise Next.js, Vite + React and Express apps
- [ ] Infer required env vars and generate fake values
- [ ] Local Postgres container when the app needs a database

### Scoring v1
- [ ] Severity levels and weights per pack
- [ ] Per-pack score and overall Production Readiness Score in the PR

### Seeded benchmark
- [ ] At least 10 small apps across the supported stacks, each with planted bugs and a ground-truth file
- [ ] `benchmark/run.py`: scans every app and reports recall, proof rate, fix rate, regression rate, cost and time

### Reliability
- [ ] Retries on API errors and rate limits
- [ ] Resume a crashed scan from its last finished step
- [ ] Unit tests for tools, guardrails, store and scoring

## Deliverables

- Security, API and Operations packs working on the benchmark apps
- Score v1 in every PR
- First benchmark report (the baseline for every later change)

## Risks

- Apps that won't boot: Mapper v2 plus the static-only fallback.
- Benchmark apps that are too easy: plant bugs the way real vibe-coded apps have them, not textbook versions.
