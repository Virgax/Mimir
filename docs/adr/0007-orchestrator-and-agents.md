# ADR 0007: Orchestrator and user-created agents (adds spec section 9a)

Date: 2026-12-01 · Status: accepted

The user wants one main assistant that can create other agents for tasks, with their own
schedules, and that he talks to normally.

- An agent is a stored `AgentDefinition`: id, name, goal, small toolset, max tier, data
  scope, optional cron schedule (in his timezone), output, model role, language.
- The orchestrator ("Mimir") is a built-in definition. It answers directly or delegates with
  `agents.run`. Sub-agents cannot delegate further (depth 1).
- The proactive agents from section 9 (brief, triage, commitments, meeting prep) ship as
  built-in definitions, disabled until their connectors exist. Background agents may only
  read and draft.
- Creating, changing or deleting agents always needs confirmation, is offered only when the
  user is talking to Mimir directly, and is withdrawn once a run has read untrusted content
  or when nobody is watching (scheduled runs). An email cannot create an agent.
- One local GPU: runs queue (`max_concurrent_runs`, default 1).
- Schedules live in SQLite with the definition; APScheduler is rebuilt from them at start.
  Missed runs (laptop asleep) run once on wake within 6 hours, or are skipped, per agent.
