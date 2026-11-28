# Phase 3 — Product

**When:** January to February 2027 (overlaps Phases 2 and 4)
**Gate:** a person outside the team installs ProofPR on their own repo and gets a scan and a PR without our help.
**Depends on:** Phase 1 gate passed. Phase 2 packs plug in as they are ready.

## Goal

Turn the CLI into something a vibe coder can use with two clicks: install a GitHub App, get scans and PRs, see results on a dashboard.

## Tasks

### GitHub App
- [ ] Register the app with the smallest permissions (needs the owner's GitHub account; manifest and steps ready in docs/github-app.md)
- [x] Webhooks: installation, installation_repositories, push (pull_request not needed yet)
- [x] Scan on install and on every push to the default branch
- [ ] Diff-aware rescans: rerun only the checks touched by the changed files when possible

### Backend
- [x] FastAPI service for webhooks, scans and results
- [x] Job queue so scans run in the background (SQLite-backed, one worker; Redis when there are several machines)
- [ ] Worker machine with Docker for the sandboxes
- [ ] Move the store to Postgres and evidence files to object storage

### Dashboard (React)
- [ ] Sign in with GitHub
- [x] Repo list with the latest Production Readiness Score
- [x] Scan page: findings, screenshots, logs, proof tests, PR links
- [x] Trace viewer: replay what each agent did, step by step
- [ ] Score trend over time

### Product basics
- [x] Free vs paid flag: free shows the top 3 proven issues, paid opens the fix PRs
- [x] Per-repo settings: spending cap, retries, deep mode, packs on or off (API; no settings screen yet)
- [ ] Optional auto-merge for low-risk fixes, off by default
- [ ] Privacy policy and data deletion (DPDP Act 2023): deletion done (API + dashboard); policy text not yet

## Deliverables

- GitHub App installable from a link
- Hosted backend, workers and dashboard
- At least one outside user's scan completed without help

## Risks

- Hosting cost for sandboxes: one worker machine to start, scans queued.
- Running strangers' code on our servers: the same sandbox rules as local, plus per-scan time and resource limits.
