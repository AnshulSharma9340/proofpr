# Running ProofPR as a GitHub App

The code for the app is done (`proofpr/server/`). Registering it needs the owner's GitHub account, so these steps are manual.

## 1. Host the server

The webhook URL must be reachable by GitHub over HTTPS.

- **For testing:** run `python -m proofpr serve` and expose it with a tunnel (for example `cloudflared tunnel --url http://127.0.0.1:8765`).
- **For real use:** a small VM with Docker. Set `PROOFPR_DASHBOARD_TOKEN` and put the server behind HTTPS. The server refuses to listen beyond localhost without that token.

## 2. Register the app

1. GitHub → Settings → Developer settings → GitHub Apps → **New GitHub App**.
2. Homepage URL: your server. Webhook URL: `https://<your-host>/webhooks/github`. Webhook secret: a long random string.
3. Repository permissions (the smallest set ProofPR needs):

   | Permission | Access |
   | --- | --- |
   | Contents | Read and write |
   | Pull requests | Read and write |
   | Metadata | Read |

4. Subscribe to events: **Push**, **Installation**, **Installation repositories**.
5. Create the app, then generate a private key (a `.pem` file).

`GET /api/github/manifest?base_url=https://<your-host>` returns the same settings as a GitHub App manifest, for the manifest registration flow.

## 3. Configure the server

```bash
setx GITHUB_APP_ID "<app id>"
setx GITHUB_APP_PRIVATE_KEY "C:\path\to\proofpr.private-key.pem"
setx GITHUB_WEBHOOK_SECRET "<the webhook secret>"
setx ANTHROPIC_API_KEY "<your key>"
```

## 4. What happens

- **Install** the app on a repo → a scan is queued for each repo.
- **Push** to the default branch → a rescan (turn it off per repo with `PUT /api/settings`).
- Pushes to `proofpr/*` branches never trigger scans, so ProofPR can't loop on its own PRs.
- Plan `free` = find and prove only (no fixes, no PR). Plan `paid` = fixes and a PR. Set it with `PUT /api/settings {"repo_url": ..., "plan": "paid"}`.
- Cloning, pushing and the PR use a short-lived installation token, never your personal credentials.
