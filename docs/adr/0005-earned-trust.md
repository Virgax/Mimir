# ADR 0005: Earned trust per action category (amends spec section 10)

Date: 2026-12-01 · Status: accepted

The user asked that Mimir "call out before tasks" and, after performing a task 3 times,
ask for trust on that action, or accept trust when he says so.

- Before doing anything beyond reading, Mimir announces a plan (summary, steps, risks).
  If the model cannot produce one, a plan is built from the pending calls; Mimir never acts
  unannounced.
- Tier 2 actions need approval per action. After `trust_threshold` (default 3) approved,
  successful runs of a category, Mimir asks once whether to stop asking. "Keep asking"
  resets the count.
- The user can grant or revoke trust directly (Approvals tab, or by saying so in chat, which
  creates a confirmation he must approve).
- Never trustable: tier 3 (delete, overwrite, bulk) and "always confirm" categories
  (creating/changing agents, changing trust).
- Even in a trusted category, any call with a warning (unknown recipient, external domain,
  attachment leaving the organisation) asks again.
- Unattended scheduled runs follow the same rules; their approvals wait in the queue.
