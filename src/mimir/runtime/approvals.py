"""Permission tiers, approvals, and earned trust (spec section 10, amended by ADR 0005).

Rules, in order:
1. Tier 0 (read) and tier 1 (draft) run without approval. Drafts never leave the machine
   or the mailbox's Drafts folder until a tier 2 action sends them.
2. Tier 3 (destructive) always needs approval, with a preview. It can never be trusted.
3. Any call with warnings (unknown recipient, external domain, attachment leaving the
   organisation) always needs approval, even in a trusted category.
4. A tier 2 call needs approval unless its category is trusted.
5. A category becomes trusted only by the user: either Mimir asks after `trust_threshold`
   approved, successful runs, or the user says so directly.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from mimir.memory.db import Database
from mimir.runtime.audit import AuditLog
from mimir.runtime.tools import Tier, Tool, ToolContext


class Decision(StrEnum):
    ALLOW = "allow"
    NEEDS_APPROVAL = "needs_approval"


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reason: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Approval:
    id: str
    run_id: str
    category: str
    tier: int
    tool: str
    payload: dict[str, Any]
    warnings: list[str]
    status: str
    created_at: str
    decided_at: str | None


@dataclass(frozen=True)
class TrustPrompt:
    """Mimir asking: 'I've done this 3 times with your OK. Trust me with it from now on?'"""

    category: str
    approved_count: int


@dataclass(frozen=True)
class TrustState:
    category: str
    approved_count: int
    trusted: bool
    asked_at: str | None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class TrustError(ValueError):
    pass


class ApprovalPolicy:
    def __init__(self, db: Database, audit: AuditLog, trust_threshold: int = 3) -> None:
        self._db = db
        self._audit = audit
        self.trust_threshold = trust_threshold

    # ---- deciding -----------------------------------------------------------------

    def evaluate(self, tool: Tool, args: dict[str, Any], ctx: ToolContext) -> Verdict:
        warnings = tuple(tool.warnings(args) if tool.warnings else ())
        if tool.always_confirm:
            return Verdict(Decision.NEEDS_APPROVAL, "this always needs your confirmation",
                           warnings)
        if tool.tier <= Tier.DRAFT:
            return Verdict(Decision.ALLOW, "read or draft", warnings)
        if tool.tier == Tier.DESTRUCTIVE:
            return Verdict(Decision.NEEDS_APPROVAL, "destructive actions always need approval",
                           warnings)
        if warnings:
            return Verdict(Decision.NEEDS_APPROVAL, "this action has warnings", warnings)
        if self.is_trusted(tool.category):
            return Verdict(Decision.ALLOW, f"category {tool.category} is trusted", warnings)
        return Verdict(Decision.NEEDS_APPROVAL, "needs your approval", warnings)

    # ---- approval queue ---------------------------------------------------------------

    def request(self, run_id: str, tool: Tool, args: dict[str, Any], warnings: tuple[str, ...]
                ) -> Approval:
        approval_id = uuid.uuid4().hex
        created = _now()
        self._db.execute(
            "INSERT INTO approvals (id, run_id, category, tier, tool, payload, warnings, status,"
            " created_at) VALUES (?,?,?,?,?,?,?, 'pending', ?)",
            (approval_id, run_id, tool.category, int(tool.tier), tool.name,
             json.dumps(args, ensure_ascii=False), json.dumps(list(warnings)), created),
        )
        self._audit.record("system", "approval.requested", "pending", tier=int(tool.tier),
                           target=approval_id, detail={"run": run_id, "tool": tool.name,
                                                       "category": tool.category,
                                                       "warnings": len(warnings)})
        found = self.get(approval_id)
        assert found is not None
        return found

    def get(self, approval_id: str) -> Approval | None:
        row = self._db.one("SELECT * FROM approvals WHERE id = ?", (approval_id,))
        return _approval(row) if row else None

    def pending(self) -> list[Approval]:
        rows = self._db.query(
            "SELECT * FROM approvals WHERE status = 'pending' ORDER BY created_at")
        return [_approval(r) for r in rows]

    def decide(self, approval_id: str, approved: bool, *, actor: str = "user") -> Approval:
        row = self._db.one("SELECT * FROM approvals WHERE id = ?", (approval_id,))
        if row is None:
            raise KeyError(approval_id)
        if row["status"] != "pending":
            raise ValueError(f"approval {approval_id} is already {row['status']}")
        status = "approved" if approved else "denied"
        self._db.execute("UPDATE approvals SET status = ?, decided_at = ? WHERE id = ?",
                         (status, _now(), approval_id))
        self._audit.record(actor, f"approval.{status}", status, tier=row["tier"],
                           target=approval_id, detail={"tool": row["tool"],
                                                       "category": row["category"]})
        decided = self.get(approval_id)
        assert decided is not None
        return decided

    # ---- trust --------------------------------------------------------------------

    def _state_row(self, category: str) -> TrustState:
        row = self._db.one("SELECT * FROM trust WHERE category = ?", (category,))
        if row is None:
            return TrustState(category, 0, False, None)
        return TrustState(category, row["approved_count"], bool(row["trusted"]), row["asked_at"])

    def trust_state(self, category: str) -> TrustState:
        return self._state_row(category)

    def all_trust(self) -> list[TrustState]:
        return [TrustState(r["category"], r["approved_count"], bool(r["trusted"]), r["asked_at"])
                for r in self._db.query("SELECT * FROM trust ORDER BY category")]

    def is_trusted(self, category: str) -> bool:
        return self._state_row(category).trusted

    def record_success(self, tool: Tool) -> TrustPrompt | None:
        """Call after an approved tier 2 action ran successfully. May return a trust prompt."""
        if tool.tier != Tier.ACT or tool.always_confirm:
            return None
        now = _now()
        self._db.execute(
            "INSERT INTO trust (category, approved_count, updated_at) VALUES (?, 1, ?)"
            " ON CONFLICT(category) DO UPDATE SET approved_count = approved_count + 1,"
            " updated_at = excluded.updated_at",
            (tool.category, now),
        )
        state = self._state_row(tool.category)
        if not state.trusted and state.approved_count >= self.trust_threshold:
            self._db.execute("UPDATE trust SET asked_at = ? WHERE category = ?",
                             (now, tool.category))
            self._audit.record("system", "trust.asked", "pending", tier=int(tool.tier),
                               target=tool.category,
                               detail={"approved_count": state.approved_count})
            return TrustPrompt(tool.category, state.approved_count)
        return None

    def pending_trust_prompts(self) -> list[TrustPrompt]:
        rows = self._db.query(
            "SELECT * FROM trust WHERE trusted = 0 AND asked_at IS NOT NULL"
            " AND approved_count >= ? ORDER BY asked_at", (self.trust_threshold,))
        return [TrustPrompt(r["category"], r["approved_count"]) for r in rows]

    def set_trusted(self, category: str, tier: Tier, trusted: bool, *, actor: str = "user"
                    ) -> TrustState:
        """The user grants or revokes trust. Tier 3 categories can never be trusted."""
        if trusted and tier >= Tier.DESTRUCTIVE:
            raise TrustError("destructive actions can never run without approval")
        if trusted and tier < Tier.ACT:
            raise TrustError("read and draft actions do not need trust")
        now = _now()
        self._db.execute(
            "INSERT INTO trust (category, approved_count, trusted, updated_at) VALUES (?,0,?,?)"
            " ON CONFLICT(category) DO UPDATE SET trusted = excluded.trusted,"
            " updated_at = excluded.updated_at",
            (category, int(trusted), now),
        )
        self._audit.record(actor, "trust.granted" if trusted else "trust.revoked", "ok",
                           tier=int(tier), target=category)
        return self._state_row(category)

    def decline_trust(self, category: str, *, actor: str = "user") -> None:
        """'Keep asking me.' Resets the counter so Mimir asks again after another N runs."""
        self._db.execute(
            "UPDATE trust SET approved_count = 0, asked_at = NULL, declined_at = ?,"
            " updated_at = ? WHERE category = ?", (_now(), _now(), category))
        self._audit.record(actor, "trust.declined", "ok", target=category)


def _approval(row: Any) -> Approval:
    return Approval(
        id=row["id"], run_id=row["run_id"], category=row["category"], tier=row["tier"],
        tool=row["tool"], payload=json.loads(row["payload"]), warnings=json.loads(row["warnings"]),
        status=row["status"], created_at=row["created_at"], decided_at=row["decided_at"],
    )
