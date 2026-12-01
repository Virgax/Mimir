# ADR 0012: Agent Skills (SKILL.md) for local models

Date: 2026-12-01 · Status: accepted

The owner wants the Claude-style skills experience inside Mimir, locally.

- Mimir reads the open Agent Skills format: a folder per skill with a `SKILL.md` (YAML front
  matter `name`, `description`; optional `license`) and optional reference files. The name
  must match the folder; descriptions are at most 1024 characters.
- Folders, lowest to highest priority: bundled (`skills/` in the repo, shipped in releases),
  operator-installed (`[skills] extra_dirs`), user (`%LOCALAPPDATA%\Mimir\skills`). A user
  skill overrides a bundled one with the same name.
- Progressive disclosure: an agent's system prompt lists only names and descriptions of the
  skills it may use (`AgentDefinition.skills`, default all). `skills.load` returns the full
  instructions when needed; `skills.read_file` reads text reference files inside the skill
  folder only (no path escapes, text types only, size-capped).
- Skills are trusted instructions, unlike email or file content. Therefore only trusted
  parties add them: the operator (files) or the user through `skills.create`, which always
  needs his confirmation and is offered only while he is talking to Mimir directly, never
  after a run has read untrusted content and never in scheduled runs.
- Third-party skills (including Anthropic's published ones) are installed by the operator
  after reading them, as code would be, and only where their licence allows.
- Skill scripts are not executed yet. Running them needs a sandbox with no network and an
  approval step; until then Mimir tells the model to do the steps with its own tools.
