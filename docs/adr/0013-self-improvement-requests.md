# ADR 0013: Self-improvement through reviewed GitHub requests

Date: 2026-12-02 · Status: accepted

The owner wants Mimir to improve itself from Victor's requests, with the developers
building and releasing the changes.

- Mimir never edits, merges, releases or installs its own code. It files a request; people
  build it (by hand or with Claude Code), review it, pass CI, release it, and install it with
  `installer/install.ps1`. This keeps spec 2.3/2.4 (no auto-update) and avoids an injected
  email turning into code.
- Before filing, Mimir checks whether an agent, schedule, skill or setting can do it.
- `improve.request` is always-confirm, never trustable, offered only while the user talks to
  Mimir directly: withdrawn once a run read untrusted content, absent in scheduled runs and
  sub-agents. Off by default (`[improve] enabled`).
- Personal data is removed before the approval card is built (`Tool.prepare`), so the text
  he approves is exactly the text sent: emails, links, ids, account and card numbers, phone
  numbers, money amounts, titled names, and operator-listed names (`redact_terms`, local
  config only). The card always asks him to check what remains.
- GitHub is reached through the allowlist (`api.github.com` in `extra_hosts`) with a
  fine-grained token limited to Issues on one repository, stored in the credential store
  via `mimir github-token` (verified before saving, never echoed).
- Status is read back every 6 hours and on request: label `in-progress`, label `released`
  plus a milestone named after the version. The UI shows each request and marks changes.
- At most `max_per_day` requests (default 10).
