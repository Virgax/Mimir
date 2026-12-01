# Changelog

## 0.1.0 (phase 0)
- Service on 127.0.0.1 with bearer token, Host/Origin checks, strict CSP.
- Allowlisted HTTP client; telemetry kill switches; dependency and user-data checks in CI.
- Orchestrator with user-created agents, schedules, delegation, plan announcements.
- Approval tiers with earned trust after 3 approvals; tier 3 never trusted.
- Append-only, hash-chained audit log (metadata only); "forget this conversation".
- English/French web UI: chat, approvals, trust, agents, activity, audit.
- `mimir doctor`, `mimir inventory`, Windows installer, firewall rules, model pull script.
- Eval harness with synthetic tasks, including an injection test.
