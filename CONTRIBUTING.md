# Adding a check or a pack

Every check follows **Detect → Prove → Fix → Verify**. Most new checks need only a few lines.

## 1. A check the Tester proves at runtime

Add a `Check` to a pack in `proofpr/packs/` (or a new pack):

```python
Check("open_redirect", "security", "Login redirects to any website",
      "Call the login flow with `?next=https://attacker.example` and prove the response redirects there.",
      "medium")
```

- `guidance` is what the Tester reads: what to look for and **how to prove it** with a test.
- Keep proofs behavioural and generous: assert what any reasonable fix would satisfy.
- If the bug only appears under special conditions, use a directive (`# proofpr: replicas=2`, `dependency_delay_ms`, `dependency_status`), or add a new one in `Sandbox.apply_directives`.

## 2. Deterministic leads (optional, recommended)

Override `hints(facts, probe)` in the pack to return `Hint(check, where, evidence)` items from code patterns (`facts.grep(...)`), the JavaScript the browser downloads (`probe.explorer["scripts"]`), or a few safe HTTP probes (`probe.http`). Leads are suspicions; the Tester still has to prove them.

## 3. Configuration findings

When the evidence is in the repo itself (a missing file, an open rules file), override `advisories(facts)` and return an `Advisory` with the evidence and a recommendation. Advisories are reported and scored, never auto-fixed.

## 4. Register and test

- Add the pack to `default_packs()` in `proofpr/packs/__init__.py`.
- Add a unit test in `tests/test_packs.py` with a tiny repo built in `tmp_path`.
- For a runtime check, add a benchmark app or a planted bug in `bench/apps/`, a truth test in `bench/make_truth.py`, and an entry in `bench/apps.json`. Then run `python -m bench.run validate --apps <app>`; every truth test must FAIL on the app as shipped.

## Rules

- Never send traffic anywhere except the sandboxed app and the stub.
- No destructive payloads in proofs (no DROP, DELETE or mass updates of real-looking data).
- Plain-English explanations: the reader is a founder, not a security engineer.
