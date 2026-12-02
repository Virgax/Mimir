# Self-improvement loop

Victor asks Mimir for something it cannot do; Mimir sends a request to the developers;
you build and release it; Mimir tells him when it is available.

```
Victor (chat) ──► Mimir: can an agent, schedule, skill or setting do it?
                     │ yes → does it (with approval)
                     │ no  → drafts a request, removes personal details
                     ▼
               approval card (exact text) ──► GitHub issue [mimir-request, area:*]
                                                   │ you: in-progress → PR → CI → merge
                                                   │ you: release vX.Y.Z (tag) + install
                                                   ▼
               Mimir reads the status ◄── label `released`, milestone `vX.Y.Z`
```

## Setup (once)
1. In GitHub, create labels `mimir-request`, `in-progress`, `released` in the repository.
2. Create a **fine-grained personal access token**: repository access = only this repo;
   permissions = Issues: Read and write; nothing else; set an expiry.
3. In `%LOCALAPPDATA%\Mimir\config.toml`:
   ```toml
   [network]
   extra_hosts = ["api.github.com"]   # plus any others you already have

   [improve]
   enabled = true
   repo = "owner/name"
   redact_terms = ["names of colleagues, clients, suppliers"]
   ```
4. Run `mimir github-token` and paste the token (hidden). Mimir checks it against the repo
   before saving it in Windows Credential Manager.
5. Restart Mimir. `mimir doctor` shows `improve  requests go to owner/name`.

## Building a request
Each issue has: the request, what Mimir should do, an example, a "done when" checklist and
the area. Anything in [brackets] was redacted.
- With Claude Code: open a session on the repo and ask it to implement the issue (link or
  number), following `CLAUDE.md`. Review the pull request as usual.
- By hand: same flow.

While you work on it, add the `in-progress` label. When it ships, add `released` and set
the milestone to the version tag (e.g. `v0.3.0`); Victor sees "Available in v0.3.0".
Close with no `released` label to mark it as not planned; he sees "Closed".

## What Mimir will not do
- Write, merge, release or install code itself.
- File a request from anything it read in an email, file or recording, or from a
  scheduled agent.
- Send a request he has not approved, or send more than 10 a day.
