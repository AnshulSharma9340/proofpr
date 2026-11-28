# Live demo script (5 minutes)

## Before the presentation (the night before)

1. Docker Desktop running; `python -m proofpr doctor` all green.
2. Reset the demo repo: delete old `proofpr/scan-*` branches and close old PRs on `proofpr-demo-app`.
3. Do one full real run so a finished PR and a dashboard entry exist as a backup:
   `python -m proofpr scan https://github.com/<you>/proofpr-demo-app --max-cost 10`
4. Run `python -m proofpr demo` once (offline replay) as a second backup that needs no internet.
5. Record the screen of a full run as a video: the third backup.
6. Start the dashboard: `python -m proofpr serve`, open http://127.0.0.1:8765.

## On stage

1. **The app (30 s).** Open QuickNotes. "Built the way AI builders write apps. Looks fine."
2. **Start the scan (30 s).** In the dashboard, paste the repo URL, cap $5, "Find, fix and open a PR". Or in the terminal: `python -m proofpr scan <url>`. Point at the 8 steps as they print.
3. **While it runs (2 min), open the finished backup scan in the dashboard:**
   - **Score** 80 → 95 and the pack bars.
   - **F1 IDOR → Show proof.** "This test failed: Alice read Bob's private note. After the fix the same test passes."
   - **F2 crash.** "One bad request killed the server; the harness saw the crash and restarted it."
   - **Agent timeline.** "Every step the agents took, with its cost. The Verifier rejected one fix; it was rolled back and redone."
   - **Configuration tab.** "No tests, no CI, no error tracking: facts from the repo itself."
4. **The PR (1 min).** Open the PR on GitHub: one commit per fix, proof tests in `proofpr-tests/`, before/after evidence in the description. "A human still merges."
5. **Close (30 s).** "Static tools caught 2 of our 18 planted bugs. ProofPR proves them, fixes them and shows its work."

## If something fails

| Problem | Do this |
| --- | --- |
| No internet / API error | Show the backup scan in the dashboard and the existing PR |
| Docker won't start | Play the recorded video |
| Scan takes too long | Keep talking over the backup scan; come back to the live one at the end |
