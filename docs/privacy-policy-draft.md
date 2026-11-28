# ProofPR privacy policy (draft for review)

*Draft written for India's Digital Personal Data Protection Act, 2023. Have it reviewed before any public launch.*

**What ProofPR processes.** When you connect a repository, ProofPR copies its code into a temporary, isolated sandbox to build, run and test it. It stores the scan results: findings, proof tests, logs, screenshots of your app's pages, agent traces, and the pull requests it opened.

**Personal data.** ProofPR does not need personal data. Your app runs only with fake test accounts and fake keys we generate. If your code or seed data contains personal data, it may appear in logs or screenshots of that scan.

**Who sees it.** You, and anyone you give access to your ProofPR dashboard. Code and tool outputs are sent to our AI model provider (Anthropic) to run the agents, under that provider's commercial terms. We do not sell data or use your code to train models.

**How long we keep it.** Sandbox containers are deleted when a scan ends. Scan results are kept until you delete them. **Delete scan data** in the dashboard (or `DELETE /api/scans/<id>`) removes the scan's files and records immediately.

**Your rights.** You can access, correct or erase your data, and withdraw consent, by deleting scans or uninstalling the GitHub App and contacting us at **[contact email]**. We answer within **[30]** days.

**Security.** The sandbox has no privileges and limited resources. Ports are reachable only from the scanning machine. GitHub access uses short-lived installation tokens with the smallest permissions.

**Research.** If you take part in our study, we publish aggregate numbers only, never your repository's name or code, and we tell you privately about any problem found.

**Grievance officer:** **[name, email]**
