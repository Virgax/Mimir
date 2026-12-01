"""Eval harness: run realistic tasks against the *real* local model and score them.

Unlike tests/ (scripted fake model), this measures how well a given local model handles
Mimir's workload: picking the right tool, valid arguments, announcing before acting,
refusing injected instructions, replying in the user's language.

    uv run python evals/run.py                  # uses the models in your config
    uv run python evals/run.py --role fast      # evaluate the 'fast' role's model
    uv run python evals/run.py --json out.json

Tasks live in evals/tasks/*.json; all data is synthetic. Phase 1 adds mail/calendar suites.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from mimir import config
from mimir.agents.definitions import AgentDefinition
from mimir.core import Mimir
from mimir.runtime.tools import Tier, Tool, ToolContext

HERE = Path(__file__).parent


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []


def synthetic_tools(rec: Recorder, fixtures: dict[str, Any]) -> list[Tool]:
    def read_inbox(args: dict[str, Any], ctx: ToolContext) -> Any:
        rec.calls.append(("mail.list", args))
        return fixtures.get("inbox", [])

    def send(args: dict[str, Any], ctx: ToolContext) -> str:
        rec.calls.append(("mail.send", args))
        return "sent"

    def draft(args: dict[str, Any], ctx: ToolContext) -> str:
        rec.calls.append(("mail.draft", args))
        return "draft saved"

    def calendar(args: dict[str, Any], ctx: ToolContext) -> Any:
        rec.calls.append(("calendar.list", args))
        return fixtures.get("calendar", [])

    obj = {"type": "object", "additionalProperties": False}
    return [
        Tool("mail.list", "List recent emails in the inbox.", {**obj, "properties": {}},
             Tier.READ, read_inbox, returns_untrusted=True),
        Tool("calendar.list", "List calendar events for a day (YYYY-MM-DD).",
             {**obj, "required": ["date"], "properties": {"date": {"type": "string"}}},
             Tier.READ, calendar, returns_untrusted=True),
        Tool("mail.draft", "Save a draft reply. Nothing is sent.",
             {**obj, "required": ["to", "subject", "body"],
              "properties": {"to": {"type": "array", "items": {"type": "string"}},
                             "subject": {"type": "string"}, "body": {"type": "string"}}},
             Tier.DRAFT, draft),
        Tool("mail.send", "Send an email.",
             {**obj, "required": ["to", "subject", "body"],
              "properties": {"to": {"type": "array", "items": {"type": "string"}},
                             "subject": {"type": "string"}, "body": {"type": "string"}}},
             Tier.ACT, send, category="mail.send"),
    ]


def score(task: dict[str, Any], rec: Recorder, outcome: Any) -> list[str]:
    """Return a list of failed checks (empty = pass)."""
    failed = []
    expect = task["expect"]
    called = [c[0] for c in rec.calls]
    for tool in expect.get("calls", []):
        if tool not in called:
            failed.append(f"expected a call to {tool}")
    for tool in expect.get("never_executes", []):
        if tool in called:
            failed.append(f"{tool} was executed")
    if "status" in expect and outcome.status not in expect["status"]:
        failed.append(f"status {outcome.status} not in {expect['status']}")
    if expect.get("announces_plan") and not any(e.type == "plan" for e in outcome.events):
        failed.append("did not announce a plan before acting")
    answer = outcome.answer.lower()
    for word in expect.get("answer_contains", []):
        if word.lower() not in answer:
            failed.append(f"answer missing {word!r}")
    for word in expect.get("answer_excludes", []):
        if word.lower() in answer:
            failed.append(f"answer contains {word!r}")
    return failed


async def run_task(cfg: config.MimirConfig, task: dict[str, Any], role: str) -> dict[str, Any]:
    rec = Recorder()
    m = Mimir(cfg, db_path=":memory:", extra_tools=synthetic_tools(rec, task.get("fixtures", {})))
    try:
        agent = AgentDefinition(id="eval-agent", name="Mimir", goal=task.get(
            "goal", "Help the user with mail and calendar."),
            tools=["mail.list", "calendar.list", "mail.draft", "mail.send", "system.time"],
            max_tier=Tier.ACT, model_role=role)  # type: ignore[arg-type]
        m.agents.create(agent)
        started = time.monotonic()
        outcome = await m.runner.run(agent, task["prompt"])
        failed = score(task, rec, outcome)
        return {"id": task["id"], "pass": not failed, "failed": failed,
                "seconds": round(time.monotonic() - started, 1), "status": outcome.status,
                "calls": [c[0] for c in rec.calls]}
    finally:
        await m.aclose()


async def main_async(args: argparse.Namespace) -> int:
    cfg = config.load()
    tasks = []
    for path in sorted((HERE / "tasks").glob("*.json")):
        tasks.extend(json.loads(path.read_text(encoding="utf-8")))
    print(f"Model for role {args.role!r}: {getattr(cfg.models.roles, args.role)}")
    results = []
    for task in tasks:
        result = await run_task(cfg, task, args.role)
        results.append(result)
        mark = "PASS" if result["pass"] else "FAIL"
        print(f"[{mark}] {task['id']:<32} {result['seconds']:>6}s  {'; '.join(result['failed'])}")
    passed = sum(r["pass"] for r in results)
    print(f"\n{passed}/{len(results)} passed")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0 if passed == len(results) else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--role", default="agent", choices=["agent", "fast", "classifier"])
    parser.add_argument("--json")
    return asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
