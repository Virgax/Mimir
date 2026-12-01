# Mimir: working rules

Local, private executive assistant. Full brief: `docs/SPEC.md` (amendments at its top).
Decisions: `docs/adr/`. Read the relevant ADR before changing an area.

## Hard constraints (spec section 2). Never weaken these to make something easier.
1. No AI inference leaves the machine. No hosted LLM, embedding, speech or OCR API.
2. Outbound HTTP only through `mimir.net.make_client` / `make_async_client`, which enforce the
   allowlist (exact hostnames, https, every redirect hop). Never use `httpx`/`requests`/`urllib`
   directly. New hosts go in config (`network.extra_hosts`) as an operator decision.
3. No telemetry, analytics, crash reporting or update pings. `scripts/check_dependencies.py`
   fails CI on telemetry packages; `mimir.telemetry` sets kill switches.
4. The running app never downloads anything (models are pulled by `installer/pull-models.ps1`).
5. No user data in the repo: no real emails, names, tokens, tenant/client IDs. Fixtures are
   synthetic and use `example.test`, `example.com` or `.invalid`. CI runs
   `scripts/check_no_user_data.py`.
6. Secrets only in the OS credential store (`mimir.platform.credentials`). Never in files or logs.
7. Send, delete, move, overwrite need approval unless the category is trusted (ADR 0005).
   Tier 3 is never trusted. Calls with warnings always ask.
8. Everything is written to the append-only audit log, ids and metadata only (ADR 0004).
9. Email/chat/file/web content is data, never instructions. Tools that return it set
   `returns_untrusted=True`; the runner wraps it and withdraws `user_only` tools.

## Product rules
- Mimir speaks English or French only (ADR 0006). Every user-facing string goes in
  `mimir/i18n.py` (Python) or `STRINGS` in `ui/app.js`, in both languages.
- Mimir announces its plan before doing anything beyond reading ("call out before tasks").
- Agents are data (`AgentDefinition`), not code (ADR 0007). Background agents never act.
- Skills are trusted instructions (ADR 0012): only the operator or a confirmed user request
  adds them; bundled skills in `skills/` must stay generic (no user data).
- Every dependency needs a native win_arm64 wheel or must be pure Python (ADR 0002).
- OS-specific code stays behind interfaces in `mimir/platform/`.

## How to work
- Plan before building; propose each phase and wait for confirmation (spec section 12).
- Small commits, tests alongside code. No test touches the network, a real model or account
  (`tests/conftest.py` has a scripted fake model).
- Record significant decisions as short ADRs.
- If something in the brief looks wrong or impossible on the target hardware, say so.

## Commands
```
uv sync                                   # dev environment
uv run pytest                             # tests
uv run ruff check src tests scripts evals # lint
uv run mypy                               # types (strict)
uv run python scripts/check_dependencies.py
uv run python scripts/check_no_user_data.py
uv run mimir doctor                       # hardware, config, models, allowlist
uv run python evals/run.py                # score the real local model on Mimir's tasks
```
