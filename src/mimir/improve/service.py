"""Improvement requests: from Victor's words to a GitHub issue the developers build (ADR 0013).

Mimir never changes or deploys its own code. It files a clear, redacted request; people
build, review, release and install it; Mimir reports back when it ships.
"""

from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from mimir import __version__
from mimir.config import ImproveConfig
from mimir.improve import github
from mimir.improve.redact import redact
from mimir.memory.db import Database
from mimir.platform.credentials import CredentialStore
from mimir.runtime.audit import AuditLog
from mimir.runtime.tools import Tier, Tool, ToolContext

AREAS = ["chat", "brief", "agents", "skills", "mail", "calendar", "files", "plaud",
         "documents", "approvals", "voice", "ui", "other"]
_TEXT_FIELDS = ("title", "problem", "desired_outcome", "example")


class ImproveError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class ImprovementService:
    def __init__(self, cfg: ImproveConfig, db: Database, audit: AuditLog,
                 http: httpx.AsyncClient | None, store: CredentialStore | None) -> None:
        self.cfg = cfg
        self.db = db
        self.audit = audit
        self.http = http
        self.store = store

    # ---- redaction (runs before the approval card) -------------------------------------

    def prepare(self, args: dict[str, Any]) -> dict[str, Any]:
        out = dict(args)
        for key in _TEXT_FIELDS:
            if isinstance(out.get(key), str):
                out[key], _ = redact(out[key], self.cfg.redact_terms)
        if isinstance(out.get("acceptance_criteria"), list):
            out["acceptance_criteria"] = [redact(c, self.cfg.redact_terms)[0]
                                          for c in out["acceptance_criteria"]]
        return out

    @staticmethod
    def warnings(args: dict[str, Any]) -> list[str]:
        text = " ".join(str(v) for v in args.values())
        found = sorted({tok for tok in ("[name]", "[email]", "[phone]", "[amount]", "[link]",
                                        "[account]", "[number]", "[id]", "[secret]")
                        if tok in text})
        notes = ["This goes to the developers' GitHub. Check that no names, figures or "
                 "confidential details remain."]
        if found:
            notes.insert(0, "Personal details were removed: " + ", ".join(found))
        return notes

    # ---- filing ----------------------------------------------------------------------

    def _token(self) -> str:
        token = self.store.get(github.TOKEN_NAME) if self.store else None
        if not token:
            raise ImproveError("GitHub is not set up; the operator runs `mimir github-token`")
        return token

    async def file(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.cfg.repo or self.http is None:
            raise ImproveError("improvement requests are not configured")
        since = (datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="seconds")
        row = self.db.one("SELECT COUNT(*) AS n FROM improvement_requests WHERE created_at > ?",
                          (since,))
        if row and int(row["n"]) >= self.cfg.max_per_day:
            raise ImproveError("daily limit of improvement requests reached")
        request_id = uuid.uuid4().hex[:12]
        issue = await github.create_issue(self.http, self._token(), self.cfg.repo,
                                          args["title"], issue_body(args, request_id),
                                          [self.cfg.label, f"area:{args['area']}"])
        now = _now()
        self.db.execute(
            "INSERT INTO improvement_requests (id, title, issue_number, issue_url, status,"
            " created_at, updated_at) VALUES (?,?,?,?, 'sent', ?, ?)",
            (request_id, args["title"], issue.number, issue.url, now, now))
        self.audit.record("user", "improve.requested", "ok", tier=int(Tier.ACT),
                          target=request_id, detail={"issue": issue.number,
                                                     "area": args["area"]})
        return {"request": request_id, "issue": issue.number, "status": "sent"}

    # ---- status ----------------------------------------------------------------------

    def all(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.query(
            "SELECT * FROM improvement_requests ORDER BY created_at DESC LIMIT 100")]

    async def sync(self) -> int:
        """Refresh open requests from GitHub. Returns how many changed status."""
        if not self.cfg.repo or self.http is None:
            return 0
        token = self._token()
        changed = 0
        for row in self.db.query("SELECT * FROM improvement_requests WHERE status IN "
                                 "('sent', 'in_progress') AND issue_number IS NOT NULL"):
            issue = await github.get_issue(self.http, token, self.cfg.repo,
                                           int(row["issue_number"]))
            status, released_in = github.status_of(issue)
            if status != row["status"]:
                self.db.execute(
                    "UPDATE improvement_requests SET status=?, released_in=?, seen=0,"
                    " updated_at=? WHERE id=?", (status, released_in, _now(), row["id"]))
                self.audit.record("system", "improve.status", status, target=row["id"],
                                  detail={"issue": issue.number})
                changed += 1
        return changed

    def mark_seen(self) -> None:
        self.db.execute("UPDATE improvement_requests SET seen=1 WHERE seen=0")

    # ---- tools -----------------------------------------------------------------------

    def tools(self) -> list[Tool]:
        async def request(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
            return await self.file(args)

        async def status(args: dict[str, Any], ctx: ToolContext) -> list[dict[str, Any]]:
            # On failure, report what is known locally.
            with contextlib.suppress(ImproveError, github.GitHubError, httpx.HTTPError):
                await self.sync()
            return [{"title": r["title"], "status": r["status"],
                     "released_in": r["released_in"], "since": r["updated_at"]}
                    for r in self.all()]

        text = {"type": "string", "maxLength": 2000}
        return [
            Tool(
                "improve.request",
                "Send a request to Mimir's developers for a new feature or a change that "
                "needs new code. First check whether an agent, a schedule, a skill or a "
                "setting can already do it; only file a request when it cannot. Write it "
                "in English, describe the behaviour wanted, not the user's private data.",
                {"type": "object", "additionalProperties": False,
                 "required": ["title", "problem", "desired_outcome", "acceptance_criteria",
                              "area"],
                 "properties": {
                     "title": {"type": "string", "maxLength": 120},
                     "problem": {**text, "description": "What the user wants and why"},
                     "desired_outcome": {**text, "description": "What Mimir should do"},
                     "example": {**text, "description": "A concrete, anonymised example"},
                     "acceptance_criteria": {"type": "array", "minItems": 1, "maxItems": 8,
                                             "items": {"type": "string", "maxLength": 300}},
                     "area": {"enum": AREAS}}},
                Tier.ACT, request, category="improve.request", user_only=True,
                always_confirm=True, prepare=self.prepare, warnings=self.warnings,
                describe=lambda a: f"Send improvement request to the developers: {a['title']}"),
            Tool("improve.status",
                 "Status of the improvement requests the user has sent: sent, in progress, "
                 "released (with version) or closed.",
                 {"type": "object", "additionalProperties": False, "properties": {}},
                 Tier.READ, status),
        ]


def issue_body(args: dict[str, Any], request_id: str) -> str:
    criteria = "\n".join(f"- [ ] {c}" for c in args["acceptance_criteria"])
    example = args.get("example") or "_None given._"
    return (
        f"## Request\n{args['problem']}\n\n"
        f"## What Mimir should do\n{args['desired_outcome']}\n\n"
        f"## Example\n{example}\n\n"
        f"## Done when\n{criteria}\n\n"
        f"## Area\n`{args['area']}`\n\n"
        "---\n"
        f"_Filed by Mimir {__version__} at the user's request and approved by the user. "
        "Personal details are removed automatically before sending; anything in [brackets] "
        f"was redacted. Ref `{request_id}`._\n\n"
        "When building: add the `in-progress` label; when shipped, add `released` and set "
        "the milestone to the version, so Mimir can tell the user."
    )
