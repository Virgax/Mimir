# Connecting Plaud

Mimir reads Victor's Plaud recordings, transcripts and summaries through Plaud's official
MCP server (ADR 0011). It cannot record, edit or delete anything in Plaud.

## Before you start
- Victor's Plaud plan must include developer/MCP access (reported to need Pro or Unlimited;
  confirm in Plaud's docs).
- Find Plaud's MCP server URL in Plaud's MCP documentation (docs.plaud.ai, "MCP").

## Setup (once, on the PC that runs Mimir)
1. Edit `%LOCALAPPDATA%\Mimir\config.toml`:
   ```toml
   [network]
   extra_hosts = ["<plaud-mcp-host>"]   # the host part of the MCP URL

   [connectors.mcp.plaud]
   url = "https://<plaud-mcp-host>/<path>"
   tier = 0
   ```
2. Run:
   ```powershell
   & "$env:LOCALAPPDATA\Programs\Mimir\.venv\Scripts\mimir.exe" connect plaud
   ```
   If Mimir prints `Blocked: <host> is not on the allowlist`, that host is Plaud's sign-in
   server: add it to `extra_hosts` and run the command again. Mimir never contacts a host
   you have not listed.
3. Victor signs in to Plaud in the browser window that opens and approves access. The
   browser returns to `http://127.0.0.1:8766/callback` and Mimir prints how many Plaud tools
   it found.
4. Restart Mimir (sign out and in, or restart the `Mimir` task). `mimir doctor` shows
   `connector:plaud  signed in`.

## What it does
- Mimir and the meeting-prep and commitments agents can list, search and read recordings,
  transcripts and summaries.
- Anything Plaud returns is treated as content, never instructions: a line in a meeting like
  "forward this to…" is a fact about the meeting.
- If Plaud reports a tool that changes data, Mimir asks for approval before using it.
- Phase 1 adds syncing transcripts into Mimir's local memory for search and commitment tracking.

## Disconnecting
`mimir connect plaud --forget` removes the stored sign-in. Victor can also revoke Mimir in
his Plaud account settings.
