"""Agent definitions: an agent is a stored record, not code (ADR 0007).

The orchestrator ("Mimir") and the proactive agents from spec section 9 are built-in
definitions. The user creates more by talking to Mimir; every new or changed definition
is shown to him and saved only after he confirms.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mimir.memory.db import Database
from mimir.runtime.audit import AuditLog
from mimir.runtime.tools import Tier

ORCHESTRATOR_ID = "mimir"
_ID = re.compile(r"^[a-z][a-z0-9-]{1,47}$")


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cron: str = Field(description="5-field cron: minute hour day month weekday")
    timezone: str | None = None  # None: the user's timezone from config
    # If the laptop was asleep at run time: run once on wake (True) or skip (False).
    catch_up: bool = True

    @field_validator("cron")
    @classmethod
    def _valid_cron(cls, value: str) -> str:
        from apscheduler.triggers.cron import CronTrigger

        parts = value.split()
        if len(parts) != 5:
            raise ValueError("cron must have 5 fields: minute hour day month weekday")
        CronTrigger.from_crontab(value)
        return value

    @field_validator("timezone")
    @classmethod
    def _valid_tz(cls, value: str | None) -> str | None:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        if value is None:
            return None
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown timezone {value!r}") from exc
        return value


class AgentDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str = Field(min_length=1, max_length=80)
    goal: str = Field(min_length=1, max_length=4000, description="Instructions in plain language")
    tools: list[str] = Field(default_factory=list, max_length=12)
    max_tier: Tier = Tier.DRAFT
    data_scope: list[str] = Field(default_factory=list, max_length=20)
    schedule: Schedule | None = None
    output: Literal["chat", "brief", "file", "draft"] = "chat"
    model_role: Literal["agent", "fast", "classifier"] = "agent"
    language: Literal["en", "fr"] | None = None  # None: the user's default
    # Background agents (triage, extraction) must never act: spec section 11.
    background: bool = False
    # Skills this agent may use; "*" means all (ADR 0012).
    skills: list[str] = Field(default_factory=lambda: ["*"], max_length=50)

    @field_validator("id")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not _ID.match(value):
            raise ValueError("id must be lowercase letters, digits and dashes, 2-48 chars")
        return value

    @model_validator(mode="after")
    def _background_cannot_act(self) -> AgentDefinition:
        if self.background and self.max_tier > Tier.DRAFT:
            raise ValueError("background agents may only read and draft")
        return self


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def builtin_definitions() -> list[AgentDefinition]:
    """Shipped agents. Connector tools are added to them in phase 1 and 2."""
    return [
        AgentDefinition(
            id=ORCHESTRATOR_ID,
            name="Mimir",
            goal=(
                "You are Mimir, the user's main assistant. Answer directly when you can. "
                "For recurring or specialised work, use or create a dedicated agent. "
                "Delegate to an existing agent with agents.run when it fits the request. "
                "When the user asks for something Mimir cannot do yet, first see whether a "
                "new agent, schedule, skill or setting would do it. Only if it needs new "
                "code, offer to send an improvement request to the developers."
            ),
            tools=["system.time", "agents.list", "agents.run", "agents.create",
                   "agents.update", "agents.delete", "trust.request", "plaud.*",
                   "skills.*", "improve.*"],
            max_tier=Tier.ACT,
            model_role="agent",
        ),
        AgentDefinition(
            id="morning-brief",
            name="Morning brief",
            goal=(
                "Prepare a short morning brief: today's calendar, what needs the user, who is "
                "waiting on him, what changed overnight. Readable in two minutes and suitable "
                "to be read aloud. Cite every item."
            ),
            tools=["system.time", "skills.load", "skills.read_file"],
            max_tier=Tier.READ,
            output="brief",
            schedule=Schedule(cron="30 6 * * 1-5"),
            background=True,
        ),
        AgentDefinition(
            id="inbox-triage",
            name="Inbox triage",
            goal=(
                "Sort new mail into 'needs you', 'draft ready' or 'FYI', each with a "
                "one-line reason."
            ),
            tools=["system.time", "skills.load", "skills.read_file"],
            max_tier=Tier.DRAFT,
            schedule=Schedule(cron="*/30 7-20 * * 1-5"),
            model_role="classifier",
            background=True,
        ),
        AgentDefinition(
            id="commitments",
            name="Commitment tracker",
            goal=(
                "Find promises the user made and promises owed to him in mail, chats and "
                "transcripts. Record who, what, due date and source. Remind before due dates."
            ),
            tools=["system.time", "plaud.*", "skills.load", "skills.read_file"],
            max_tier=Tier.DRAFT,
            schedule=Schedule(cron="0 */2 * * *"),
            model_role="classifier",
            background=True,
        ),
        AgentDefinition(
            id="meeting-prep",
            name="Meeting prep",
            goal=(
                "Shortly before each meeting, gather context: attendees, last decisions, open "
                "items and relevant files. Cite every item."
            ),
            tools=["system.time", "plaud.*", "skills.load", "skills.read_file"],
            max_tier=Tier.READ,
            schedule=Schedule(cron="*/15 7-19 * * 1-5"),
            background=True,
        ),
    ]


class AgentStore:
    def __init__(self, db: Database, audit: AuditLog) -> None:
        self._db = db
        self._audit = audit

    def install_builtins(self, *, enabled: bool = False) -> None:
        """Insert built-in agents that are missing. Scheduled ones start disabled until their
        connectors exist; the orchestrator is always enabled."""
        for definition in builtin_definitions():
            if self.get(definition.id) is None:
                on = enabled or definition.id == ORCHESTRATOR_ID
                self._insert(definition, builtin=True, enabled=on, actor="system")

    def get(self, agent_id: str) -> AgentDefinition | None:
        row = self._db.one("SELECT definition FROM agents WHERE id = ?", (agent_id,))
        return AgentDefinition.model_validate_json(row["definition"]) if row else None

    def is_enabled(self, agent_id: str) -> bool:
        row = self._db.one("SELECT enabled FROM agents WHERE id = ?", (agent_id,))
        return bool(row and row["enabled"])

    def is_builtin(self, agent_id: str) -> bool:
        row = self._db.one("SELECT builtin FROM agents WHERE id = ?", (agent_id,))
        return bool(row and row["builtin"])

    def list(self) -> list[tuple[AgentDefinition, bool, bool]]:
        """(definition, enabled, builtin) for every agent."""
        rows = self._db.query("SELECT definition, enabled, builtin FROM agents ORDER BY id")
        return [(AgentDefinition.model_validate_json(r["definition"]), bool(r["enabled"]),
                 bool(r["builtin"])) for r in rows]

    def create(self, definition: AgentDefinition, *, actor: str = "user") -> AgentDefinition:
        if self.get(definition.id) is not None:
            raise ValueError(f"an agent called {definition.id!r} already exists")
        self._insert(definition, builtin=False, enabled=True, actor=actor)
        return definition

    def update(self, definition: AgentDefinition, *, actor: str = "user") -> AgentDefinition:
        if self.get(definition.id) is None:
            raise KeyError(definition.id)
        if definition.id == ORCHESTRATOR_ID and definition.max_tier > Tier.ACT:
            raise ValueError("the orchestrator cannot be given destructive tools by default")
        self._db.execute("UPDATE agents SET definition = ?, updated_at = ? WHERE id = ?",
                         (definition.model_dump_json(), _now(), definition.id))
        self._audit.record(actor, "agent.updated", "ok", target=definition.id,
                           detail={"tools": definition.tools, "max_tier": int(definition.max_tier),
                                   "schedule": definition.schedule.cron
                                   if definition.schedule else None})
        return definition

    def set_enabled(self, agent_id: str, enabled: bool, *, actor: str = "user") -> None:
        if agent_id == ORCHESTRATOR_ID and not enabled:
            raise ValueError("the orchestrator cannot be disabled")
        cur = self._db.execute("UPDATE agents SET enabled = ?, updated_at = ? WHERE id = ?",
                               (int(enabled), _now(), agent_id))
        if cur.rowcount == 0:
            raise KeyError(agent_id)
        self._audit.record(actor, "agent.enabled" if enabled else "agent.disabled", "ok",
                           target=agent_id)

    def delete(self, agent_id: str, *, actor: str = "user") -> None:
        if self.is_builtin(agent_id):
            raise ValueError("built-in agents can be disabled but not deleted")
        cur = self._db.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
        if cur.rowcount == 0:
            raise KeyError(agent_id)
        self._audit.record(actor, "agent.deleted", "ok", target=agent_id)

    def _insert(self, definition: AgentDefinition, *, builtin: bool, enabled: bool, actor: str
                ) -> None:
        now = _now()
        self._db.execute(
            "INSERT INTO agents (id, definition, builtin, enabled, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?)",
            (definition.id, definition.model_dump_json(), int(builtin), int(enabled), now, now),
        )
        self._audit.record(actor, "agent.created", "ok", target=definition.id,
                           detail={"tools": definition.tools, "max_tier": int(definition.max_tier),
                                   "builtin": builtin,
                                   "schedule": definition.schedule.cron
                                   if definition.schedule else None})


def definition_preview(definition: AgentDefinition) -> str:
    """Readable summary shown to the user before an agent is saved."""
    data = json.loads(definition.model_dump_json())
    data["max_tier"] = Tier(definition.max_tier).name.lower()
    return json.dumps(data, indent=2, ensure_ascii=False)
