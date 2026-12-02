"""Wires the pieces together. One instance per service process."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from mimir import config as config_mod
from mimir import paths
from mimir.agents.core_tools import build_core_tools
from mimir.agents.definitions import ORCHESTRATOR_ID, AgentDefinition, AgentStore
from mimir.agents.scheduler import AgentScheduler
from mimir.connectors.mcp.bridge import McpConnector
from mimir.improve.service import ImprovementService
from mimir.memory.db import Database
from mimir.models.gateway import ModelGateway
from mimir.net import allowlist
from mimir.platform.credentials import CredentialStore
from mimir.runtime.approvals import ApprovalPolicy
from mimir.runtime.audit import AuditLog
from mimir.runtime.runner import Runner, RunOutcome
from mimir.runtime.tools import Tool, ToolRegistry
from mimir.skills.library import SkillLibrary, Source
from mimir.skills.tools import build_skill_tools

HISTORY_TURNS = 12


@dataclass
class ChatReply:
    conversation_id: str
    outcome: RunOutcome

    def to_dict(self) -> dict[str, Any]:
        return {"conversation_id": self.conversation_id, **self.outcome.to_dict()}


class Mimir:
    def __init__(
        self,
        cfg: config_mod.MimirConfig,
        *,
        db_path: str | None = None,
        model_transport: httpx.AsyncBaseTransport | None = None,
        extra_tools: list[Tool] | None = None,
        credential_store: CredentialStore | None = None,
        connector_transport: httpx.AsyncBaseTransport | None = None,
        skill_folders: list[tuple[Source, Path]] | None = None,
        user_skills_dir: Path | None = None,
        improve_store: CredentialStore | None = None,
        improve_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.cfg = cfg
        self.db = Database(db_path or str(paths.database_path()))
        self.audit = AuditLog(self.db)
        self.agents = AgentStore(self.db, self.audit)
        self.policy = ApprovalPolicy(self.db, self.audit, cfg.runtime.trust_threshold)
        self.gateway = ModelGateway(cfg, transport=model_transport)
        self.registry = ToolRegistry()
        self.scheduler = AgentScheduler(self.agents, self._scheduled_run, cfg.user.timezone)
        for tool in build_core_tools(store=self.agents, policy=self.policy,
                                     registry=self.registry, runner=lambda: self.runner,
                                     timezone=cfg.user.timezone,
                                     on_agents_changed=self.scheduler.sync):
            self.registry.register(tool)
        self.skills: SkillLibrary | None = None
        if cfg.skills.enabled:
            user_dir = user_skills_dir or paths.user_skills_dir()
            folders: list[tuple[Source, Path]] = skill_folders if skill_folders is not None else [
                ("bundled", paths.bundled_skills_dir()),
                *[("extra", Path(d)) for d in cfg.skills.extra_dirs],
                ("user", user_dir),
            ]
            self.skills = SkillLibrary(folders, user_dir=user_dir)
            for tool in build_skill_tools(self.skills, self.agents):
                self.registry.register(tool)
        self.improve: ImprovementService | None = None
        if cfg.improve.enabled:
            from mimir.platform.credentials import default_store

            self._improve_http = allowlist.make_async_client(
                allowlist.from_config(cfg), transport=improve_transport, timeout=30.0)
            self.improve = ImprovementService(
                cfg.improve, self.db, self.audit, self._improve_http,
                improve_store or credential_store or default_store())
            for tool in self.improve.tools():
                self.registry.register(tool)
            self.scheduler.add_system_job("improve-sync", self.improve.sync, hours=6)
        for tool in extra_tools or []:
            self.registry.register(tool)
        self.runner = Runner(
            db=self.db, gateway=self.gateway, registry=self.registry, policy=self.policy,
            audit=self.audit, agents=self.agents, max_steps=cfg.runtime.max_steps,
            max_tool_retries=cfg.runtime.max_tool_retries,
            max_concurrent_runs=cfg.runtime.max_concurrent_runs,
            max_subagent_depth=cfg.runtime.max_subagent_depth,
            default_language=cfg.language.default, timezone=cfg.user.timezone,
            skills=self.skills,
        )
        self.agents.install_builtins()
        self.connectors: dict[str, McpConnector] = {}
        self.connector_status: dict[str, Any] = {}
        enabled = {n: c for n, c in cfg.connectors.mcp.items() if c.enabled}
        if enabled:
            from mimir.platform.credentials import default_store

            store = credential_store or default_store()
            self._connector_http = allowlist.make_async_client(
                allowlist.from_config(cfg), transport=connector_transport, timeout=60.0)
            for name, ccfg in enabled.items():
                self.connectors[name] = McpConnector(name, ccfg, self._connector_http, store)

    async def load_connectors(self) -> dict[str, Any]:
        """Register each connected server's tools. A failing connector never blocks start-up."""
        for name, conn in self.connectors.items():
            if not conn.connected:
                self.connector_status[name] = {"connected": False,
                                               "detail": f"run `mimir connect {name}`"}
                continue
            try:
                tools = await conn.tools()
            except Exception as exc:  # offline, expired sign-in, host not allowlisted...
                self.connector_status[name] = {"connected": True, "error": str(exc)[:300]}
                self.audit.record("system", "connector.failed", "error", target=name,
                                  detail={"error": type(exc).__name__})
                continue
            for tool in tools:
                if self.registry.get(tool.name) is None:
                    self.registry.register(tool)
            self.connector_status[name] = {"connected": True, "tools": [t.name for t in tools]}
            self.audit.record("system", "connector.loaded", "ok", target=name,
                              detail={"tools": len(tools)})
        return self.connector_status

    # ---- chat with the orchestrator ------------------------------------------------------

    async def chat(self, message: str, conversation_id: str | None = None) -> ChatReply:
        conv = conversation_id or uuid.uuid4().hex
        now = datetime.now(UTC).isoformat(timespec="seconds")
        self.db.execute("INSERT OR IGNORE INTO conversations (id, created_at, updated_at)"
                        " VALUES (?,?,?)", (conv, now, now))
        history = [{"role": r["role"], "content": r["content"]} for r in reversed(self.db.query(
            "SELECT role, content FROM messages WHERE conversation_id = ?"
            " ORDER BY seq DESC LIMIT ?", (conv, HISTORY_TURNS)))]
        orchestrator = self.agents.get(ORCHESTRATOR_ID)
        assert orchestrator is not None
        self._append(conv, "user", message, None)
        outcome = await self.runner.run(orchestrator, message, trigger="user", history=history,
                                        conversation_id=conv)
        if outcome.answer:
            self._append(conv, "assistant", outcome.answer, outcome.run_id)
        return ChatReply(conv, outcome)

    async def decide(self, approval_id: str, approve: bool) -> RunOutcome:
        self.policy.decide(approval_id, approve)
        outcome = await self.runner.resume(approval_id)
        row = self.db.one("SELECT conversation_id FROM runs WHERE id = ?", (outcome.run_id,))
        if row and row["conversation_id"] and outcome.answer:
            self._append(row["conversation_id"], "assistant", outcome.answer, outcome.run_id)
        return outcome

    def forget_conversation(self, conversation_id: str) -> None:
        """'Forget this' actually deletes. Audit entries keep ids only."""
        self.db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        self.db.execute("UPDATE runs SET state = NULL, result = NULL, plan = NULL"
                        " WHERE conversation_id = ?", (conversation_id,))
        self.audit.record("user", "memory.forget", "ok", target=conversation_id,
                          detail={"kind": "conversation"})

    def _append(self, conv: str, role: str, content: str, run_id: str | None) -> None:
        with self.db.transaction() as db:
            row = db.one("SELECT COALESCE(MAX(seq), 0) AS s FROM messages"
                         " WHERE conversation_id = ?", (conv,))
            seq = int(row["s"] if row else 0) + 1
            now = datetime.now(UTC).isoformat(timespec="seconds")
            db.execute("INSERT INTO messages (conversation_id, seq, role, content, run_id, ts)"
                       " VALUES (?,?,?,?,?,?)", (conv, seq, role, content, run_id, now))
            db.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conv))

    # ---- scheduled and manual agent runs -----------------------------------------------

    async def _scheduled_run(self, definition: AgentDefinition) -> RunOutcome:
        return await self.runner.run(definition, definition.goal, trigger="schedule")

    async def run_agent_now(self, agent_id: str, task: str | None = None) -> RunOutcome:
        definition = self.agents.get(agent_id)
        if definition is None:
            raise KeyError(agent_id)
        return await self.runner.run(definition, task or definition.goal, trigger="user")

    def recent_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT id, agent_id, trigger, status, result, stopped_at, plan, started_at,"
            " finished_at FROM runs WHERE parent_run_id IS NULL ORDER BY started_at DESC"
            " LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    async def aclose(self) -> None:
        self.scheduler.shutdown()
        await self.gateway.aclose()
        if self.connectors:
            await self._connector_http.aclose()
        if self.improve is not None:
            await self._improve_http.aclose()
        self.db.close()
