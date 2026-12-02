# Changelog

## Unreleased
- Self-improvement loop: Victor's requests become redacted, confirmed GitHub issues;
  status (in progress, available in vX) is read back and shown (ADR 0013).
- Agent Skills (SKILL.md) support: bundled, installed and user skills, loaded on demand;
  `skills.create` with confirmation; four starter skills (ADR 0012).
- Plaud integration through a generic remote-MCP connector: OAuth with PKCE and dynamic
  client registration, Streamable HTTP, all through the allowlist (ADR 0011).
- `mimir connect <name>`, connector status in `mimir doctor` and `/api/connectors`.
- Agents can name a whole connector's tools with `plaud.*`.

## 0.1.0 (phase 0)
- Service on 127.0.0.1 with bearer token, Host/Origin checks, strict CSP.
- Allowlisted HTTP client; telemetry kill switches; dependency and user-data checks in CI.
- Orchestrator with user-created agents, schedules, delegation, plan announcements.
- Approval tiers with earned trust after 3 approvals; tier 3 never trusted.
- Append-only, hash-chained audit log (metadata only); "forget this conversation".
- English/French web UI: chat, approvals, trust, agents, activity, audit.
- `mimir doctor`, `mimir inventory`, Windows installer, firewall rules, model pull script.
- Eval harness with synthetic tasks, including an injection test.
