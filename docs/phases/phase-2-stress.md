# Phase 2 — Stress

**When:** January 2027
**Gate:** all 6 categories (Security, API, Operations, Database, Scale, Jobs) get a score on the benchmark apps.
**Depends on:** Phase 1 gate passed.

## Goal

Go beyond security. Prove the problems that only show up under pressure: many users, several servers, slow services, crashes in the middle of a request. This is the part no competitor we found does.

## Tasks

### Stress tooling in the sandbox
- [ ] Load generator image (k6 or autocannon)
- [ ] nginx load balancer in front of 2 or more copies of the app
- [ ] Toxiproxy to slow down or cut connections to databases and third-party stubs
- [ ] Harness tools: `load_test`, `scale_replicas`, `slow_dependency`, `kill_db`, `restart_app`

### Scale pack
- [ ] Load balancer test: run 2 replicas, replay a user journey (login, upload, use); fail if the session or files go missing
- [ ] Load test: ramp up users until errors or response times cross a limit; report "breaks at N users"
- [ ] Missing caching on hot endpoints

### Jobs and scheduling pack
- [ ] Detect in-process timers and cron libraries in the code
- [ ] Run 2 replicas and count how many times a scheduled job fires
- [ ] Restart the app and check whether scheduled jobs survive
- [ ] Slow work inside requests (email, AI calls, file processing) measured against a time limit
- [ ] Race conditions: fire many identical requests at once on stock, coupons and balances

### Timeouts
- [ ] Slow down third-party stubs; fail if the app hangs instead of timing out

### Database pack
- [ ] Seed large data and time the list and search endpoints
- [ ] Count queries per page load to catch N+1 queries
- [ ] Check query plans for missing indexes
- [ ] Kill the database in the middle of a multi-step write to catch missing transactions
- [ ] Connection pooling under load
- [ ] Migrations and backup setup present in the repo

### Platform support
- [ ] Supabase: run it locally in Docker; check Row Level Security and the public key's reach
- [ ] Firebase: run the emulator; check security rules
- [ ] Add Supabase and Firebase apps to the benchmark

## Deliverables

- Scale, Jobs, Database packs plus the timeout checks
- Supabase and Firebase support
- Benchmark report with all 6 categories scored

## Risks

- Load tests on a laptop are noisy: run each test 3 times and report the median.
- Chaos tests can leave containers in bad states: always tear down and rebuild between checks.
