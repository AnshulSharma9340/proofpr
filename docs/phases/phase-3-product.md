# Phase 3 — Product

**When:** January to February 2027 (overlaps Phases 2 and 4)
**Gate:** a person outside the team installs ProofPR on their own repo and gets a scan and a PR without our help.
**Depends on:** Phase 1 gate passed. Phase 2 packs plug in as they are ready.

## Goal

Turn the CLI into something a vibe coder can use with two clicks: install a GitHub App, get scans and PRs, see results on a dashboard.

## Tasks

### GitHub App
- [ ] Register the app with the smallest permissions: contents (write), pull requests (write), metadata (read)
- [ ] Webhooks: installation, push, pull request
- [ ] Scan on install and on every push to the default branch
- [ ] Diff-aware rescans: rerun only the checks touched by the changed files when possible

### Backend
- [ ] FastAPI service for webhooks, scans and results
- [ ] Job queue (Redis plus a worker library) so scans run in the background
- [ ] Worker machine with Docker for the sandboxes
- [ ] Move the store to Postgres and evidence files to object storage

### Dashboard (React)
- [ ] Sign in with GitHub
- [ ] Repo list with the latest Production Readiness Score
- [ ] Scan page: findings, screenshots, logs, proof tests, PR links
- [ ] Trace viewer: replay what each agent did, step by step
- [ ] Score trend over time

### Product basics
- [ ] Free vs paid flag: free shows the top 3 proven issues, paid opens the fix PRs
- [ ] Per-repo settings: spending cap, retries, deep mode, packs on or off
- [ ] Optional auto-merge for low-risk fixes, off by default
- [ ] Privacy policy and data deletion (DPDP Act 2023)

## Deliverables

- GitHub App installable from a link
- Hosted backend, workers and dashboard
- At least one outside user's scan completed without help

## Risks

- Hosting cost for sandboxes: one worker machine to start, scans queued.
- Running strangers' code on our servers: the same sandbox rules as local, plus per-scan time and resource limits.
