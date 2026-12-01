# ADR 0011: Plaud, through a generic remote-MCP connector (amends spec 7.4 and 2.2)

Date: 2026-12-01 · Status: accepted (approved by the owner: "full integration, we are good with Plaud")

The brief said Mimir does not call the Plaud cloud. The owner has approved full integration.

- Plaud's sanctioned third-party access is its official MCP server with OAuth (no public REST
  API). Unofficial consumer-token tools are not used.
- Mimir implements a standards-based remote MCP client (Streamable HTTP, JSON-RPC) with the
  MCP authorization flow: protected-resource metadata, authorization-server metadata,
  dynamic client registration when no client id is configured, OAuth 2.1 authorization code
  with PKCE S256, a loopback redirect, and refresh tokens.
- All of it goes through the allowlisted HTTP client. The Plaud MCP and sign-in hosts are added
  to `network.extra_hosts` by the operator; `mimir connect plaud` names any host that is
  missing instead of reaching it.
- Only the refresh token and client id are persisted, in the OS credential store. Access
  tokens live in memory.
- Each configured server's tools are discovered at start-up and registered as
  `<connector>.<tool>`, with the tier set in config (Plaud: 0, read-only, as Plaud's MCP cannot
  record or edit). Tools from a server whose tier is not set default to tier 2 (approval).
- Everything returned is untrusted content: wrapped as data, and it withdraws agent management
  from the run (spec section 11).
- No inference leaves the machine: Plaud has already transcribed in its own cloud; Mimir only
  fetches results. The same connector can add other MCP services later, each as an explicit
  operator decision.
- Phase 1 adds syncing transcripts into local memory; until then tools query on demand.
