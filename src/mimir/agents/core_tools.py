"""The orchestrator's own tools: time, agent management, delegation and trust.

Connector tools (mail, calendar, files, Office) are registered by their connectors in
phases 1 and 2. Every tool here is small, strictly typed and has a fixed tier.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from mimir.agents.definitions import (
    ORCHESTRATOR_ID,
    AgentDefinition,
    AgentStore,
)
from mimir.runtime.approvals import ApprovalPolicy, TrustError
from mimir.runtime.tools import Tier, Tool, ToolContext, ToolRegistry

if TYPE_CHECKING:
    from mimir.runtime.runner import Runner

_SCHEDULE_SCHEMA: dict[str, Any] = {
    "type": ["object", "null"],
    "additionalProperties": False,
    "required": ["cron"],
    "properties": {
        "cron": {"type": "string", "description": "5-field cron, e.g. '0 8 * * 1' = Mondays 8:00"},
        "timezone": {"type": ["string", "null"]},
        "catch_up": {"type": "boolean"},
    },
}

_DEFINITION_PROPS: dict[str, Any] = {
    "id": {"type": "string", "pattern": "^[a-z][a-z0-9-]{1,47}$"},
    "name": {"type": "string", "maxLength": 80},
    "goal": {"type": "string", "maxLength": 4000},
    "tools": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
    "max_tier": {"type": "integer", "minimum": 0, "maximum": 3,
                 "description": "0 read, 1 draft, 2 act (send/post), 3 destructive"},
    "data_scope": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
    "schedule": _SCHEDULE_SCHEMA,
    "output": {"enum": ["chat", "brief", "file", "draft"]},
    "model_role": {"enum": ["agent", "fast", "classifier"]},
    "language": {"enum": ["en", "fr", None]},
    "skills": {"type": "array", "items": {"type": "string"}, "maxItems": 50,
               "description": "Skill names this agent may use; [\"*\"] for all"},
}


def category_tier(registry: ToolRegistry, category: str) -> Tier:
    """Highest tier of any tool in a category; always-confirm categories count as tier 3."""
    tiers = [Tier.DESTRUCTIVE if t.always_confirm else t.tier
             for t in registry.all() if t.category == category]
    if not tiers:
        raise TrustError(f"unknown action category {category!r}")
    return max(tiers)


def build_core_tools(
    *,
    store: AgentStore,
    policy: ApprovalPolicy,
    registry: ToolRegistry,
    runner: Callable[[], Runner],
    timezone: str,
    on_agents_changed: Callable[[], None] = lambda: None,
) -> list[Tool]:
    def time_now(args: dict[str, Any], ctx: ToolContext) -> dict[str, str]:
        now = datetime.now(ZoneInfo(timezone))
        return {"now": now.isoformat(timespec="minutes"), "weekday": now.strftime("%A"),
                "timezone": timezone}

    def list_agents(args: dict[str, Any], ctx: ToolContext) -> list[dict[str, Any]]:
        return [
            {"id": d.id, "name": d.name, "goal": d.goal[:200], "enabled": enabled,
             "builtin": builtin, "schedule": d.schedule.cron if d.schedule else None,
             "tools": d.tools, "max_tier": int(d.max_tier)}
            for d, enabled, builtin in store.list() if d.id != ORCHESTRATOR_ID
        ]

    def _validated(args: dict[str, Any]) -> AgentDefinition:
        unknown = [n for n in args.get("tools", [])
                   if not n.endswith(".*") and registry.get(n) is None]
        if unknown:
            raise ValueError(f"unknown tools: {unknown}. Available: {registry.names()}")
        try:
            return AgentDefinition.model_validate(args)
        except ValidationError as exc:
            raise ValueError(str(exc)) from exc

    def create_agent(args: dict[str, Any], ctx: ToolContext) -> str:
        definition = store.create(_validated(args), actor="user")
        on_agents_changed()
        return f"Agent {definition.id} created and enabled."

    def update_agent(args: dict[str, Any], ctx: ToolContext) -> str:
        if args["id"] == ORCHESTRATOR_ID:
            raise ValueError("the orchestrator's own definition is changed in settings")
        current = store.get(args["id"])
        if current is None:
            raise ValueError(f"no agent {args['id']!r}")
        changes = {k: v for k, v in args.items() if k != "enabled"}
        merged = {**current.model_dump(mode="json"), **changes}
        store.update(_validated(merged), actor="user")
        if "enabled" in args:
            store.set_enabled(args["id"], bool(args["enabled"]), actor="user")
        on_agents_changed()
        return f"Agent {args['id']} updated."

    def delete_agent(args: dict[str, Any], ctx: ToolContext) -> str:
        store.delete(args["id"], actor="user")
        on_agents_changed()
        return f"Agent {args['id']} deleted."

    async def run_agent(args: dict[str, Any], ctx: ToolContext) -> Any:
        from mimir.runtime.runner import Untrusted

        target = store.get(args["id"])
        if target is None or args["id"] == ORCHESTRATOR_ID:
            raise ValueError(f"no agent {args['id']!r}")
        if not store.is_enabled(target.id):
            raise ValueError(f"agent {target.id} is disabled")
        outcome = await runner().run(target, args["task"], trigger="orchestrator",
                                     parent_run_id=ctx.run_id, depth=ctx.depth + 1,
                                     language="fr" if ctx.language == "fr" else "en")
        result = {"agent": target.id, "status": outcome.status, "answer": outcome.answer,
                  "pending_approvals": [e.data["approval_id"] for e in outcome.events
                                        if e.type == "approval"]}
        # A sub-agent that read mail or files returns untrusted content to the parent.
        return Untrusted(result) if outcome.read_untrusted else result

    def request_trust(args: dict[str, Any], ctx: ToolContext) -> str:
        tier = category_tier(registry, args["category"])
        state = policy.set_trusted(args["category"], tier, bool(args["trusted"]), actor="user")
        return f"Category {state.category} trusted={state.trusted}."

    return [
        Tool("system.time", "Current date, time and weekday in the user's timezone.",
             {"type": "object", "additionalProperties": False, "properties": {}},
             Tier.READ, time_now),
        Tool("agents.list", "List the user's agents with their goal, schedule and tools.",
             {"type": "object", "additionalProperties": False, "properties": {}},
             Tier.READ, list_agents),
        Tool("agents.create",
             "Create a new agent. The user sees the full definition and must confirm. Use a "
             "small toolset and the lowest max_tier that does the job.",
             {"type": "object", "additionalProperties": False,
              "required": ["id", "name", "goal"], "properties": _DEFINITION_PROPS},
             Tier.ACT, create_agent, category="agents.manage", user_only=True,
             always_confirm=True,
             describe=_describe_new_agent),
        Tool("agents.update",
             "Change an existing agent (goal, tools, schedule, enabled...). Only the fields "
             "given are changed. The user must confirm.",
             {"type": "object", "additionalProperties": False, "required": ["id"],
              "properties": {**_DEFINITION_PROPS, "enabled": {"type": "boolean"}}},
             Tier.ACT, update_agent, category="agents.manage", user_only=True,
             always_confirm=True,
             describe=lambda a: f"Update agent {a['id']}: " + ", ".join(
                 f"{k}={v}" for k, v in a.items() if k != "id")),
        Tool("agents.delete", "Delete an agent the user created. The user must confirm.",
             {"type": "object", "additionalProperties": False, "required": ["id"],
              "properties": {"id": {"type": "string"}}},
             Tier.DESTRUCTIVE, delete_agent, category="agents.delete", user_only=True,
             describe=lambda a: f"Delete agent {a['id']}"),
        Tool("agents.run",
             "Hand a task to one of the user's agents and get its result back.",
             {"type": "object", "additionalProperties": False, "required": ["id", "task"],
              "properties": {"id": {"type": "string"},
                             "task": {"type": "string", "maxLength": 2000}}},
             Tier.READ, run_agent,
             describe=lambda a: f"Ask agent {a['id']}: {a['task'][:120]}"),
        Tool("trust.request",
             "When the user explicitly says an action category no longer needs his "
             "approval (or needs it again), record that. Never call this on your own.",
             {"type": "object", "additionalProperties": False,
              "required": ["category", "trusted"],
              "properties": {"category": {"type": "string"}, "trusted": {"type": "boolean"}}},
             Tier.ACT, request_trust, category="trust.manage", user_only=True,
             always_confirm=True,
             describe=lambda a: ("Stop asking before: " if a["trusted"]
                                 else "Ask again before: ") + a["category"]),
    ]


def _ok(args: dict[str, Any]) -> bool:
    try:
        AgentDefinition.model_validate(args)
    except ValidationError:
        return False
    return True


def _describe_new_agent(args: dict[str, Any]) -> str:
    """Short, mostly language-neutral line; the exact payload is shown next to it."""
    if not _ok(args):
        return f"+ {args.get('name') or args.get('id')}"
    d = AgentDefinition.model_validate(args)
    parts = [f"+ {d.name} ({d.id})", f"tier: {Tier(d.max_tier).name.lower()}"]
    if d.schedule:
        parts.append(f"⏱ {d.schedule.cron}")
    if d.tools:
        parts.append("tools: " + ", ".join(d.tools))
    return " · ".join(parts)
