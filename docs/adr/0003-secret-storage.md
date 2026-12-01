# ADR 0003: Secret storage

Date: 2026-12-01 · Status: proposed (needs Jaime's OK for token caches)

- Small secrets (service API token, refresh tokens if they fit) go in the OS credential store
  through `keyring`: Windows Credential Manager (DPAPI-protected), macOS Keychain later.
  Insecure keyring fallbacks are refused at startup.
- Credential Manager entries are limited to about 2.5 KB; MSAL token caches are larger.
  Proposal for phase 1: store the MSAL cache in a DPAPI-encrypted file (msal-extensions'
  standard approach) in the user's data directory. The file is useless without the user's
  Windows login. This is a file, so it needs explicit approval against spec 2.6.
- The UI receives the API token in the URL fragment (never sent to the server, never logged)
  and keeps it in sessionStorage.
