"""Tools: strict JSON-schema definitions, permission tier, argument validation.

Local models are less reliable at tool calling than hosted ones (spec section 6), so every
call is validated against the schema before it runs, and errors go back to the model.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

import jsonschema


class Tier(IntEnum):
    READ = 0
    DRAFT = 1
    ACT = 2
    DESTRUCTIVE = 3


@dataclass(frozen=True)
class ToolContext:
    run_id: str
    agent_id: str
    unattended: bool  # True for scheduled runs with nobody watching
    read_untrusted: bool  # True once the run has read email, chats, files or web content
    language: str = "en"
    depth: int = 0  # 0 for the orchestrator or a top-level run, 1 for a delegated sub-agent


ToolHandler = Callable[[dict[str, Any], ToolContext], Any]
# Returns a list of warnings to show in the approval prompt (unknown recipient, external
# domain, attachment leaving the org...). Used by tier 2/3 tools.
WarningsFn = Callable[[dict[str, Any]], list[str]]


@dataclass(frozen=True)
class Tool:
    name: str  # e.g. "mail.draft_reply"
    description: str
    parameters: dict[str, Any]  # JSON schema, additionalProperties false
    tier: Tier
    handler: ToolHandler
    # Approval and trust are tracked per category, e.g. "mail.send.internal".
    category: str = ""
    warnings: WarningsFn | None = None
    # Human-readable one-line summary of a call, for plans and approvals.
    describe: Callable[[dict[str, Any]], str] | None = None
    toolsets: frozenset[str] = field(default_factory=frozenset)
    # Output is email/chat/file/web content: wrap it as untrusted data, and from then on
    # the run loses access to user_only tools.
    returns_untrusted: bool = False
    # Only offered when the user is talking to Mimir directly and the run has not read
    # untrusted content (creating agents, changing trust).
    user_only: bool = False
    # Always ask, even after trust is earned (agent definitions, trust changes).
    always_confirm: bool = False
    # Rewrites validated arguments before approval (e.g. removing personal data), so the
    # payload the user approves is exactly the payload the tool receives.
    prepare: Callable[[dict[str, Any]], dict[str, Any]] | None = None

    def __post_init__(self) -> None:
        jsonschema.Draft202012Validator.check_schema(self.parameters)
        if self.parameters.get("type") != "object":
            raise ValueError(f"{self.name}: parameters must be an object schema")
        if self.parameters.get("additionalProperties", True) is not False:
            raise ValueError(f"{self.name}: parameters must set additionalProperties: false")
        if not self.category:
            object.__setattr__(self, "category", self.name)

    def openai_schema(self) -> dict[str, Any]:
        # Tool names cannot contain dots in the OpenAI function format. We do not rely on
        # the runtime's "strict" mode (support varies); validate() is the real check.
        return {
            "type": "function",
            "function": {
                "name": self.wire_name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    @property
    def wire_name(self) -> str:
        return self.name.replace(".", "__")

    def validate(self, raw_arguments: str | dict[str, Any]) -> dict[str, Any]:
        """Parse and validate arguments. Raises ToolArgumentError with a model-readable message."""
        if isinstance(raw_arguments, str):
            try:
                args = json.loads(raw_arguments or "{}")
            except json.JSONDecodeError as exc:
                raise ToolArgumentError(f"arguments are not valid JSON: {exc.msg}") from exc
        else:
            args = raw_arguments
        if not isinstance(args, dict):
            raise ToolArgumentError("arguments must be a JSON object")
        errors = sorted(
            jsonschema.Draft202012Validator(self.parameters).iter_errors(args),
            key=lambda e: list(e.path),
        )
        if errors:
            msgs = "; ".join(
                f"{'/'.join(str(p) for p in e.path) or '(root)'}: {e.message}" for e in errors[:5]
            )
            raise ToolArgumentError(f"invalid arguments for {self.name}: {msgs}")
        return args

    def summary(self, args: dict[str, Any]) -> str:
        if self.describe:
            return self.describe(args)
        return f"{self.name}({json.dumps(args, ensure_ascii=False)[:200]})"


class ToolArgumentError(ValueError):
    pass


class ToolRegistry:
    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool {tool.name} already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name) or self._by_wire_name(name)

    def _by_wire_name(self, wire: str) -> Tool | None:
        for tool in self._tools.values():
            if tool.wire_name == wire:
                return tool
        return None

    def names(self) -> list[str]:
        return sorted(self._tools)

    def expand(self, names: Iterable[str]) -> list[str]:
        """Resolve names; 'plaud.*' means every tool registered under 'plaud.'.
        Unknown names are dropped (a connector may be offline)."""
        result: list[str] = []
        for name in names:
            if name.endswith(".*"):
                prefix = name[:-1]
                result.extend(n for n in sorted(self._tools) if n.startswith(prefix))
            elif name in self._tools:
                result.append(name)
        return list(dict.fromkeys(result))

    def select(self, names: Iterable[str], *, max_tier: Tier) -> list[Tool]:
        """Focused toolset for one run: only the named tools, never above max_tier."""
        chosen = []
        for name in self.expand(names):
            tool = self._tools[name]
            if tool.tier <= max_tier:
                chosen.append(tool)
        return chosen

    def all(self) -> list[Tool]:
        return list(self._tools.values())
