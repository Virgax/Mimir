# Skills

Skills are reusable instructions Mimir and its agents follow: a writing style, a document
template, a checklist. Mimir uses the open Agent Skills format (`SKILL.md`), the same one
Claude uses, so skills written for Claude work here too (scripts excepted, see below).

## Included skills
| Skill | Use |
|---|---|
| `executive-email` | Email drafts and replies in English or French |
| `board-memo` | Board / leadership memos |
| `weekly-report` | Weekly status summary from mail, meetings, Plaud, commitments |
| `meeting-brief` | Pre-meeting brief |

They are starting points. Edit them to match Victor's real style once you have examples.

## Adding skills
- **Victor, by asking:** "Save a skill for how I answer supplier price increases: firm,
  short, always propose a call." Mimir drafts it and saves it after he approves.
- **Operator, by copying a folder** into `%LOCALAPPDATA%\Mimir\skills\<name>\SKILL.md`:
  ```markdown
  ---
  name: supplier-price-reply
  description: Reply to supplier price increase notices. Use when a supplier announces new prices.
  ---

  Instructions...
  ```
  The folder name must equal `name` (lowercase letters, digits, hyphens). Reference files
  (`.md`, `.txt`, `.csv`, `.json`...) can sit next to `SKILL.md`.
- **Shared folder:** list extra folders under `[skills] extra_dirs` in config.

`mimir doctor` and the Agents tab show which skills loaded and why any did not.

## Limiting skills per agent
An agent definition has `skills`, default `["*"]` (all). Give a focused agent only what it
needs, e.g. `["board-memo"]`.

## Third-party skills
Read a skill before installing it: its instructions are trusted. Check the licence; some
published skills (including some of Anthropic's document skills) are source-available, not
open source, and may not be redistributed. Skills that include `scripts/` load, but Mimir
does not run the scripts yet.
