"""Tools that let agents discover, load and (with confirmation) create skills."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mimir.agents.definitions import AgentStore
from mimir.runtime.tools import Tier, Tool, ToolContext
from mimir.skills.library import SkillError, SkillLibrary

_OBJ: dict[str, Any] = {"type": "object", "additionalProperties": False}


def build_skill_tools(library: SkillLibrary, store: AgentStore,
                      on_change: Callable[[], None] = lambda: None) -> list[Tool]:
    def _patterns(ctx: ToolContext) -> list[str]:
        agent = store.get(ctx.agent_id)
        return agent.skills if agent else []

    def _check(name: str, ctx: ToolContext) -> None:
        if name not in {s.name for s in library.allowed(_patterns(ctx))}:
            raise SkillError(f"skill {name!r} is not available to this agent")

    def list_skills(args: dict[str, Any], ctx: ToolContext) -> list[dict[str, Any]]:
        return [{"name": s.name, "description": s.description, "source": s.source,
                 "files": s.files()} for s in library.allowed(_patterns(ctx))]

    def load(args: dict[str, Any], ctx: ToolContext) -> str:
        _check(args["name"], ctx)
        skill = library.get(args["name"])
        assert skill is not None
        extra = ""
        if skill.files():
            extra += "\n\nReference files (read with skills.read_file): " + ", ".join(
                skill.files())
        if skill.has_scripts:
            extra += ("\n\nThis skill includes scripts. Mimir does not run skill scripts yet; "
                      "do the steps yourself with your other tools, or tell the user.")
        return f"# Skill: {skill.name}\n\n{skill.body()}{extra}"

    def read_file(args: dict[str, Any], ctx: ToolContext) -> str:
        _check(args["name"], ctx)
        return library.read_file(args["name"], args["path"])

    def create(args: dict[str, Any], ctx: ToolContext) -> str:
        skill = library.create(args["name"], args["description"], args["instructions"])
        on_change()
        return f"Skill {skill.name} saved. It is available from now on."

    return [
        Tool("skills.list", "List the skills available to you, with descriptions.",
             {**_OBJ, "properties": {}}, Tier.READ, list_skills),
        Tool("skills.load",
             "Load a skill's full instructions. Do this before a task that matches a skill.",
             {**_OBJ, "required": ["name"], "properties": {"name": {"type": "string"}}},
             Tier.READ, load, describe=lambda a: f"Use skill {a['name']}"),
        Tool("skills.read_file", "Read a reference file that belongs to a skill.",
             {**_OBJ, "required": ["name", "path"],
              "properties": {"name": {"type": "string"}, "path": {"type": "string"}}},
             Tier.READ, read_file),
        Tool("skills.create",
             "Save a new skill (reusable instructions) the user asked for, such as a writing "
             "style, a document template or a checklist. The user sees it and must confirm.",
             {**_OBJ, "required": ["name", "description", "instructions"], "properties": {
                 "name": {"type": "string", "pattern": "^[a-z0-9-]{1,64}$"},
                 "description": {"type": "string", "maxLength": 1024,
                                 "description": "What it does and when to use it"},
                 "instructions": {"type": "string", "maxLength": 60000}}},
             Tier.ACT, create, category="skills.manage", user_only=True,
             always_confirm=True,
             describe=lambda a: f"+ skill {a['name']}: {a['description'][:160]}"),
    ]
