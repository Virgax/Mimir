"""The agent loop: plan, announce, act within limits, pause for approval, resume.

Designed for local models (spec section 6): strict validation of every tool call, the
error fed back to the model, a bounded number of retries, a hard cap on steps, and a clean
"here is where I stopped" when it cannot finish.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from mimir import i18n
from mimir.agents.definitions import AgentDefinition, AgentStore
from mimir.memory.db import Database
from mimir.models.gateway import ChatResult, ModelError, ModelGateway, ToolCall
from mimir.runtime import prompts
from mimir.runtime.approvals import ApprovalPolicy, Decision
from mimir.runtime.audit import AuditLog
from mimir.runtime.tools import Tier, Tool, ToolArgumentError, ToolContext, ToolRegistry
from mimir.skills.library import SkillLibrary

EventType = Literal["plan", "message", "tool", "approval", "trust", "stopped", "error"]
Trigger = Literal["user", "schedule", "orchestrator"]


@dataclass
class RunEvent:
    type: EventType
    data: dict[str, Any]


@dataclass
class RunOutcome:
    run_id: str
    agent_id: str
    status: str  # done, waiting_approval, stopped, failed
    answer: str = ""
    events: list[RunEvent] = field(default_factory=list)
    read_untrusted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "agent_id": self.agent_id,
            "status": self.status,
            "answer": self.answer,
            "events": [asdict(e) for e in self.events],
        }


@dataclass
class _State:
    """Everything needed to resume a run after an approval decision."""

    messages: list[dict[str, Any]]
    steps: int = 0
    failures: int = 0
    planned: bool = False
    read_untrusted: bool = False
    unattended: bool = False
    depth: int = 0
    pending_call: dict[str, Any] | None = None  # the tool call waiting for approval
    remaining_calls: list[dict[str, Any]] = field(default_factory=list)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Runner:
    def __init__(
        self,
        *,
        db: Database,
        gateway: ModelGateway,
        registry: ToolRegistry,
        policy: ApprovalPolicy,
        audit: AuditLog,
        agents: AgentStore,
        max_steps: int = 12,
        max_tool_retries: int = 2,
        max_concurrent_runs: int = 1,
        max_subagent_depth: int = 1,
        default_language: i18n.Lang = "en",
        timezone: str = "UTC",
        skills: SkillLibrary | None = None,
    ) -> None:
        self.db = db
        self.gateway = gateway
        self.registry = registry
        self.policy = policy
        self.audit = audit
        self.agents = agents
        self.max_steps = max_steps
        self.max_tool_retries = max_tool_retries
        self.max_subagent_depth = max_subagent_depth
        self.default_language = default_language
        self.timezone = timezone
        self.skills = skills
        # One local GPU: runs queue rather than compete. Sub-agent runs reuse the
        # parent's slot, so they do not take the semaphore again.
        self._slots = asyncio.Semaphore(max_concurrent_runs)

    # ---- public API -------------------------------------------------------------------

    async def run(
        self,
        agent: AgentDefinition,
        task: str,
        *,
        trigger: Trigger = "user",
        history: list[dict[str, str]] | None = None,
        conversation_id: str | None = None,
        parent_run_id: str | None = None,
        depth: int = 0,
        language: i18n.Lang | None = None,
    ) -> RunOutcome:
        lang: i18n.Lang = language or agent.language or (
            i18n.detect(task, self.default_language) if trigger == "user"
            else self.default_language)
        run_id = uuid.uuid4().hex
        unattended = trigger == "schedule"
        system = prompts.system_prompt(agent.name, agent.goal, lang, self._now_local(),
                                       agent.data_scope)
        if self.skills is not None and "skills.load" in self.registry.expand(agent.tools):
            index = self.skills.index_text(agent.skills)
            if index:
                system += "\n\n" + index
        state = _State(
            messages=[
                {"role": "system", "content": system},
                *(history or []),
                {"role": "user", "content": task},
            ],
            unattended=unattended,
            depth=depth,
        )
        self.db.execute(
            "INSERT INTO runs (id, agent_id, parent_run_id, conversation_id, trigger, status,"
            " language, state, started_at) VALUES (?,?,?,?,?, 'running', ?, ?, ?)",
            (run_id, agent.id, parent_run_id, conversation_id, trigger, lang,
             self._dump(state), _now()),
        )
        actor = "user" if trigger == "user" else f"agent:{agent.id}"
        self.audit.record(actor, "run.started", "ok", target=run_id,
                          detail={"agent": agent.id, "trigger": trigger, "depth": depth})
        outcome = RunOutcome(run_id, agent.id, "running")
        if depth > 0:
            return await self._loop(agent, state, outcome, lang)
        async with self._slots:
            return await self._loop(agent, state, outcome, lang)

    async def resume(self, approval_id: str) -> RunOutcome:
        """Continue a run after the user decided on its pending approval."""
        approval = self.policy.get(approval_id)
        if approval is None:
            raise KeyError(approval_id)
        if approval.status == "pending":
            raise ValueError("approval has not been decided yet")
        row = self.db.one("SELECT * FROM runs WHERE id = ?", (approval.run_id,))
        if row is None or row["status"] != "waiting_approval":
            raise ValueError("run is not waiting for an approval")
        agent = self.agents.get(row["agent_id"])
        if agent is None:
            raise KeyError(row["agent_id"])
        state = self._load(row["state"])
        lang: i18n.Lang = "fr" if row["language"] == "fr" else "en"
        outcome = RunOutcome(row["id"], agent.id, "running", read_untrusted=state.read_untrusted)
        call = state.pending_call
        state.pending_call = None
        assert call is not None
        self._set_status(outcome.run_id, "running", state)
        async with self._slots:
            if approval.status == "approved":
                tool = self.registry.get(call["name"])
                assert tool is not None
                ctx = self._ctx(outcome, agent, state, lang)
                await self._execute(tool, approval.payload, call, ctx, state, outcome, lang,
                                    approved=True)
            else:
                state.messages.append(self._tool_message(
                    call, "The user declined this action. Do not retry it. Tell the user "
                    "briefly what you did not do."))
                outcome.events.append(RunEvent("message", {"text": i18n.t("denied", lang)}))
            # Calls the model made in the same turn as the approved one still need handling.
            pending = state.remaining_calls
            state.remaining_calls = []
            stop = await self._handle_calls(agent, [_call_from(c) for c in pending], state,
                                            outcome, lang)
            if stop:
                return outcome
            return await self._loop(agent, state, outcome, lang, slot_held=True)

    # ---- the loop -----------------------------------------------------------------

    async def _loop(self, agent: AgentDefinition, state: _State, outcome: RunOutcome,
                    lang: i18n.Lang, *, slot_held: bool = True) -> RunOutcome:
        del slot_held  # callers hold the slot; kept for readability at call sites
        while state.steps < self.max_steps:
            state.steps += 1
            tools = self._toolset(agent, state)
            try:
                result = await self.gateway.chat(
                    agent.model_role, state.messages,
                    tools=[t.openai_schema() for t in tools] or None)
            except ModelError as exc:
                return self._stop(outcome, state, lang, f"model error: {exc}", failed=True)

            if not result.tool_calls:
                return self._finish(outcome, state, result.content)

            state.messages.append(_assistant_message(result))
            if not state.planned and self._needs_plan(result.tool_calls):
                await self._announce_plan(agent, state, outcome, lang, result.tool_calls)
            stop = await self._handle_calls(agent, result.tool_calls, state, outcome, lang)
            if stop:
                return outcome
        return self._stop(outcome, state, lang, i18n.t("run.step_limit", lang))

    async def _handle_calls(self, agent: AgentDefinition, calls: list[ToolCall], state: _State,
                            outcome: RunOutcome, lang: i18n.Lang) -> bool:
        """Process the model's tool calls in order. Returns True if the run must pause/stop."""
        for index, call in enumerate(calls):
            tool = self.registry.get(call.name)
            allowed = {t.name for t in self._toolset(agent, state)}
            if tool is None or tool.name not in allowed:
                if self._failed(state, call, f"tool {call.name!r} is not available to you."):
                    self._stop(outcome, state, lang, f"unavailable tool {call.name}")
                    return True
                continue
            try:
                args = tool.validate(call.arguments)
                if tool.prepare is not None:
                    args = tool.validate(tool.prepare(args))
            except ToolArgumentError as exc:
                if self._failed(state, call, f"{exc}. Fix the arguments and try again."):
                    self._stop(outcome, state, lang, f"invalid arguments for {tool.name}")
                    return True
                continue

            ctx = self._ctx(outcome, agent, state, lang)
            verdict = self.policy.evaluate(tool, args, ctx)
            if verdict.decision == Decision.NEEDS_APPROVAL:
                if not state.planned:
                    await self._announce_plan(agent, state, outcome, lang, calls)
                approval = self.policy.request(outcome.run_id, tool, args, verdict.warnings)
                state.pending_call = {"id": call.id, "name": call.name}
                state.remaining_calls = [asdict(c) for c in calls[index + 1:]]
                outcome.events.append(RunEvent("approval", {
                    "approval_id": approval.id, "tool": tool.name, "tier": int(tool.tier),
                    "category": tool.category, "summary": tool.summary(args), "payload": args,
                    "warnings": list(verdict.warnings), "reason": verdict.reason,
                    "text": i18n.t("approval.needed", lang),
                }))
                outcome.status = "waiting_approval"
                self._set_status(outcome.run_id, "waiting_approval", state)
                return True
            await self._execute(tool, args, {"id": call.id, "name": call.name}, ctx, state,
                                outcome, lang, approved=False)
        return False

    async def _execute(self, tool: Tool, args: dict[str, Any], call: dict[str, Any],
                       ctx: ToolContext, state: _State, outcome: RunOutcome, lang: i18n.Lang,
                       *, approved: bool) -> None:
        actor = f"agent:{ctx.agent_id}"
        try:
            value = tool.handler(args, ctx)
            if inspect.isawaitable(value):
                value = await value
        except Exception as exc:  # a tool failure is reported back, never crashes the run
            self.audit.record(actor, "tool.call", "error", tier=int(tool.tier),
                              target=tool.name, detail={"run": ctx.run_id,
                                                        "error": type(exc).__name__})
            outcome.events.append(RunEvent("tool", {"tool": tool.name, "ok": False,
                                                    "summary": tool.summary(args)}))
            state.messages.append(self._tool_message(call, f"Tool failed: {exc}"))
            state.failures += 1
            return
        self.audit.record(actor, "tool.call", "ok", tier=int(tool.tier), target=tool.name,
                          detail={"run": ctx.run_id, "approved": approved,
                                  "category": tool.category})
        outcome.events.append(RunEvent("tool", {"tool": tool.name, "ok": True,
                                                "summary": tool.summary(args)}))
        if tool.returns_untrusted or getattr(value, "untrusted", False):
            state.read_untrusted = True
            outcome.read_untrusted = True
            content = prompts.wrap_untrusted(tool.name, _plain(value))
        else:
            content = _plain(value) if isinstance(_plain(value), str) else json.dumps(
                _plain(value), ensure_ascii=False, default=str)
        state.messages.append(self._tool_message(call, content))
        if approved:
            prompt = self.policy.record_success(tool)
            if prompt is not None:
                outcome.events.append(RunEvent("trust", {
                    "category": prompt.category, "count": prompt.approved_count,
                    "text": i18n.t("trust.ask", lang, category=prompt.category,
                                   count=prompt.approved_count),
                }))

    # ---- planning ("call out before tasks") ----------------------------------------------

    def _needs_plan(self, calls: list[ToolCall]) -> bool:
        """Announce a plan whenever the model is about to do more than read."""
        for call in calls:
            tool = self.registry.get(call.name)
            if tool is not None and (tool.tier >= Tier.DRAFT or tool.always_confirm
                                     or tool.name == "agents.run"):
                return True
        return len(calls) > 2

    async def _announce_plan(self, agent: AgentDefinition, state: _State, outcome: RunOutcome,
                             lang: i18n.Lang, calls: list[ToolCall]) -> None:
        state.planned = True
        proposed = []
        for call in calls:
            tool = self.registry.get(call.name)
            try:
                proposed.append(tool.summary(tool.validate(call.arguments)) if tool else call.name)
            except ToolArgumentError:
                proposed.append(call.name)
        plan: dict[str, Any]
        # Ask for the plan from the conversation as it stood before the pending tool calls,
        # so the request never contains a tool call without its result.
        cut = len(state.messages)
        for i in range(len(state.messages) - 1, -1, -1):
            if state.messages[i].get("role") == "assistant" and state.messages[i].get("tool_calls"):
                cut = i
                break
        try:
            result = await self.gateway.chat(
                agent.model_role,
                [*state.messages[:cut], {"role": "user",
                                         "content": prompts.plan_request(lang, proposed)}],
                json_schema=prompts.PLAN_SCHEMA, temperature=0.0)
            plan = json.loads(result.content)
            if not isinstance(plan, dict) or "summary" not in plan:
                raise ValueError("plan missing summary")
        except (ModelError, ValueError):
            # Fall back to a plan built from the calls themselves; never act unannounced.
            plan = {"summary": "; ".join(proposed), "steps": proposed, "risks": []}
        plan["text"] = i18n.t("plan.announce", lang)
        outcome.events.append(RunEvent("plan", plan))
        self.db.execute("UPDATE runs SET plan = ? WHERE id = ?",
                        (json.dumps(plan, ensure_ascii=False), outcome.run_id))
        self.audit.record(f"agent:{agent.id}", "run.plan", "announced", target=outcome.run_id,
                          detail={"steps": len(plan.get("steps", [])),
                                  "risks": len(plan.get("risks", []))})

    # ---- helpers --------------------------------------------------------------------

    def _toolset(self, agent: AgentDefinition, state: _State) -> list[Tool]:
        tools = self.registry.select(agent.tools, max_tier=agent.max_tier)
        result = []
        for tool in tools:
            if tool.user_only and (state.unattended or state.read_untrusted or state.depth > 0):
                continue
            if tool.name == "agents.run" and state.depth >= self.max_subagent_depth:
                continue
            result.append(tool)
        return result

    def _ctx(self, outcome: RunOutcome, agent: AgentDefinition, state: _State, lang: str
             ) -> ToolContext:
        return ToolContext(run_id=outcome.run_id, agent_id=agent.id,
                           unattended=state.unattended, read_untrusted=state.read_untrusted,
                           language=lang, depth=state.depth)

    def _failed(self, state: _State, call: ToolCall, message: str) -> bool:
        state.failures += 1
        state.messages.append(self._tool_message({"id": call.id, "name": call.name},
                                                 f"Error: {message}"))
        return state.failures > self.max_tool_retries

    @staticmethod
    def _tool_message(call: dict[str, Any], content: str) -> dict[str, Any]:
        return {"role": "tool", "tool_call_id": call["id"], "name": call["name"],
                "content": content}

    def _finish(self, outcome: RunOutcome, state: _State, answer: str) -> RunOutcome:
        outcome.status = "done"
        outcome.answer = answer
        outcome.events.append(RunEvent("message", {"text": answer}))
        self.db.execute(
            "UPDATE runs SET status='done', result=?, state=?, finished_at=? WHERE id=?",
            (answer, self._dump(state), _now(), outcome.run_id))
        self.audit.record("system", "run.finished", "done", target=outcome.run_id,
                          detail={"steps": state.steps})
        return outcome

    def _stop(self, outcome: RunOutcome, state: _State, lang: i18n.Lang, where: str,
              *, failed: bool = False) -> RunOutcome:
        outcome.status = "failed" if failed else "stopped"
        outcome.answer = i18n.t("run.stopped", lang, where=where)
        outcome.events.append(RunEvent("stopped", {"text": outcome.answer, "where": where}))
        self.db.execute(
            "UPDATE runs SET status=?, stopped_at=?, state=?, finished_at=? WHERE id=?",
            (outcome.status, where, self._dump(state), _now(), outcome.run_id))
        self.audit.record("system", "run.stopped", outcome.status, target=outcome.run_id,
                          detail={"steps": state.steps, "failures": state.failures})
        return outcome

    def _set_status(self, run_id: str, status: str, state: _State) -> None:
        self.db.execute("UPDATE runs SET status=?, state=? WHERE id=?",
                        (status, self._dump(state), run_id))

    def _now_local(self) -> str:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo(self.timezone)).isoformat(timespec="minutes")

    @staticmethod
    def _dump(state: _State) -> str:
        return json.dumps(asdict(state), ensure_ascii=False, default=str)

    @staticmethod
    def _load(raw: str) -> _State:
        return _State(**json.loads(raw))


def _assistant_message(result: ChatResult) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": result.content or "",
        "tool_calls": [
            {"id": c.id, "type": "function",
             "function": {"name": c.name, "arguments": c.arguments}}
            for c in result.tool_calls
        ],
    }


def _call_from(data: dict[str, Any]) -> ToolCall:
    return ToolCall(id=data["id"], name=data["name"], arguments=data["arguments"])


def _plain(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "value") and hasattr(value, "untrusted"):
        return value.value
    return value


@dataclass(frozen=True)
class Untrusted:
    """Wrap a tool result to mark it as untrusted content (e.g. a sub-agent's output)."""

    value: Any
    untrusted: bool = True
