"""Append-only audit log (spec section 2.8).

Each entry is hash-chained to the previous one, so tampering with the file is detectable
by `verify()`. Entries hold ids and metadata only, never message bodies, so that
"forget this" can delete content without rewriting the audit trail (ADR 0004).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from mimir.memory.db import Database

GENESIS = "0" * 64
# Keys that must never appear in audit detail, because they carry content.
_FORBIDDEN_DETAIL_KEYS = frozenset({"body", "content", "text", "html", "message", "prompt"})


@dataclass(frozen=True)
class AuditEntry:
    seq: int
    ts: str
    actor: str
    action: str
    tier: int | None
    target: str | None
    outcome: str
    detail: dict[str, Any]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _digest(prev_hash: str, fields: list[Any]) -> str:
    payload = json.dumps([prev_hash, *fields], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, db: Database) -> None:
        self._db = db

    def record(
        self,
        actor: str,
        action: str,
        outcome: str,
        *,
        tier: int | None = None,
        target: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> int:
        detail = dict(detail or {})
        leaked = _FORBIDDEN_DETAIL_KEYS & set(detail)
        if leaked:
            raise ValueError(f"audit detail must not carry content fields: {sorted(leaked)}")
        detail_json = json.dumps(detail, sort_keys=True, ensure_ascii=False)
        with self._db.transaction() as db:
            last = db.one("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1")
            prev = last["hash"] if last else GENESIS
            ts = _now()
            fields = [ts, actor, action, tier, target, outcome, detail_json]
            digest = _digest(prev, fields)
            cur = db.execute(
                "INSERT INTO audit_log (ts, actor, action, tier, target, outcome, detail,"
                " prev_hash, hash) VALUES (?,?,?,?,?,?,?,?,?)",
                (*fields, prev, digest),
            )
            return int(cur.lastrowid or 0)

    def entries(self, limit: int = 200, before: int | None = None) -> list[AuditEntry]:
        sql = "SELECT * FROM audit_log"
        params: tuple[object, ...] = ()
        if before is not None:
            sql += " WHERE seq < ?"
            params = (before,)
        sql += " ORDER BY seq DESC LIMIT ?"
        rows = self._db.query(sql, (*params, limit))
        return [
            AuditEntry(
                seq=r["seq"],
                ts=r["ts"],
                actor=r["actor"],
                action=r["action"],
                tier=r["tier"],
                target=r["target"],
                outcome=r["outcome"],
                detail=json.loads(r["detail"]),
            )
            for r in rows
        ]

    def verify(self) -> tuple[bool, int | None]:
        """Walk the chain. Returns (ok, first_bad_seq)."""
        prev = GENESIS
        for r in self._db.query("SELECT * FROM audit_log ORDER BY seq ASC"):
            fields = [r["ts"], r["actor"], r["action"], r["tier"], r["target"], r["outcome"],
                      r["detail"]]
            if r["prev_hash"] != prev or _digest(prev, fields) != r["hash"]:
                return False, int(r["seq"])
            prev = r["hash"]
        return True, None
