# Mimir

A local, private executive assistant: one main assistant (the orchestrator) that answers,
acts with approval, and creates and schedules its own agents. All models run on the user's
machine. It speaks English and French.

- Install on Windows: [docs/install.md](docs/install.md)
- Brief and amendments: [docs/SPEC.md](docs/SPEC.md)
- Decisions: [docs/adr/](docs/adr/)
- Working rules for contributors: [CLAUDE.md](CLAUDE.md)

Development: `uv sync && uv run pytest && uv run mimir doctor`.
