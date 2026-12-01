# ADR 0004: Audit log holds metadata only

Date: 2026-12-01 · Status: accepted

The spec requires both an append-only audit log and a "forget this" that actually deletes.
Both hold if the audit log never contains content.

- Entries record who, what action, tier, target ids, outcome and small metadata.
  `AuditLog.record` rejects detail keys like `body`, `content`, `text`, `prompt`.
- SQLite triggers abort UPDATE and DELETE on `audit_log`. Each entry carries a SHA-256 hash
  chained to the previous one; `mimir audit-verify` and the UI detect tampering by anyone
  who edits the file directly.
- Forgetting a conversation deletes its messages and clears run state/results; the audit
  keeps only that a forget happened.
