"""Agent Skills (the open SKILL.md format) for Mimir's local models (ADR 0012).

A skill is a folder with a SKILL.md: YAML front matter (name, description) and instructions,
plus optional reference files. Mimir shows models only each skill's name and description,
and loads the full instructions when a task needs them (progressive disclosure).

Skills are trusted instructions: they come from the operator (bundled or installed) or from
the user (created through Mimir with his confirmation). Skill scripts are not executed yet;
that needs a sandbox (ADR 0012).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

Source = Literal["bundled", "user", "extra"]
NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9]|-(?!-)){0,62}[a-z0-9]$|^[a-z0-9]$")
MAX_DESCRIPTION = 1024
MAX_SKILL_BYTES = 64 * 1024
MAX_FILE_BYTES = 256 * 1024
TEXT_SUFFIXES = {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".tsv", ".html", ".xml"}


class SkillError(ValueError):
    pass


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    path: Path
    source: Source
    license: str | None = None
    has_scripts: bool = False

    def body(self) -> str:
        _, body = parse_skill_md((self.path / "SKILL.md").read_text(encoding="utf-8"))
        return body

    def files(self) -> list[str]:
        out = []
        for p in sorted(self.path.rglob("*")):
            if p.is_file() and p.name != "SKILL.md" and p.suffix.lower() in TEXT_SUFFIXES:
                out.append(p.relative_to(self.path).as_posix())
        return out[:50]


def parse_skill_md(text: str) -> tuple[dict[str, object], str]:
    """Split YAML front matter from the instructions."""
    if not text.startswith("---"):
        raise SkillError("SKILL.md must start with YAML front matter (---)")
    parts = text.split("\n---", 1)
    if len(parts) != 2:
        raise SkillError("SKILL.md front matter is not closed with ---")
    try:
        meta = yaml.safe_load(parts[0].lstrip("-").strip("\n")) or {}
    except yaml.YAMLError as exc:
        raise SkillError(f"invalid front matter: {exc}") from exc
    if not isinstance(meta, dict):
        raise SkillError("front matter must be a mapping")
    body = parts[1].split("\n", 1)[1] if "\n" in parts[1] else ""
    return meta, body.strip()


def validate(meta: dict[str, object], folder_name: str) -> tuple[str, str]:
    name = meta.get("name")
    description = meta.get("description")
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise SkillError("name must be 1-64 lowercase letters, digits and single hyphens")
    if name != folder_name:
        raise SkillError(f"name {name!r} must match its folder {folder_name!r}")
    if not isinstance(description, str) or not description.strip():
        raise SkillError("description is required")
    if len(description) > MAX_DESCRIPTION:
        raise SkillError(f"description is longer than {MAX_DESCRIPTION} characters")
    return name, " ".join(description.split())


class SkillLibrary:
    """Skills from several folders. Later folders override earlier ones by name."""

    def __init__(self, folders: list[tuple[Source, Path]], user_dir: Path | None = None) -> None:
        self.folders = folders
        self.user_dir = user_dir
        self.errors: dict[str, str] = {}
        self._skills: dict[str, Skill] = {}
        self.reload()

    def reload(self) -> None:
        skills: dict[str, Skill] = {}
        errors: dict[str, str] = {}
        for source, folder in self.folders:
            if not folder.is_dir():
                continue
            for skill_dir in sorted(p for p in folder.iterdir() if p.is_dir()):
                md = skill_dir / "SKILL.md"
                if not md.is_file():
                    continue
                key = f"{source}:{skill_dir.name}"
                try:
                    if md.stat().st_size > MAX_SKILL_BYTES:
                        raise SkillError("SKILL.md is larger than 64 KB")
                    meta, _ = parse_skill_md(md.read_text(encoding="utf-8"))
                    name, description = validate(meta, skill_dir.name)
                except (SkillError, OSError, UnicodeDecodeError) as exc:
                    errors[key] = str(exc)
                    continue
                lic = meta.get("license")
                skills[name] = Skill(
                    name=name, description=description, path=skill_dir, source=source,
                    license=str(lic) if lic else None,
                    has_scripts=(skill_dir / "scripts").is_dir())
        self._skills = skills
        self.errors = errors

    def all(self) -> list[Skill]:
        return [self._skills[k] for k in sorted(self._skills)]

    def get(self, name: str) -> Skill | None:
        return self._skills.get(name)

    def allowed(self, patterns: list[str]) -> list[Skill]:
        if "*" in patterns:
            return self.all()
        return [s for s in self.all() if s.name in patterns]

    def index_text(self, patterns: list[str]) -> str:
        skills = self.allowed(patterns)
        if not skills:
            return ""
        lines = "\n".join(f"- {s.name}: {s.description}" for s in skills)
        return (
            "Skills you can use. When a task matches one, call skills.load with its name "
            "before starting, then follow its instructions. Skills are the user's own "
            f"trusted instructions.\n{lines}"
        )

    def read_file(self, name: str, relative: str) -> str:
        skill = self.get(name)
        if skill is None:
            raise SkillError(f"no skill {name!r}")
        base = skill.path.resolve()
        target = (base / relative).resolve()
        if base not in target.parents:
            raise SkillError("path is outside the skill folder")
        if target.suffix.lower() not in TEXT_SUFFIXES:
            raise SkillError("only text reference files can be read")
        if not target.is_file():
            raise SkillError(f"no file {relative!r} in skill {name}")
        if target.stat().st_size > MAX_FILE_BYTES:
            raise SkillError("file is too large")
        return target.read_text(encoding="utf-8")

    def create(self, name: str, description: str, instructions: str) -> Skill:
        """Write a new user skill. The caller has the user's confirmation."""
        if self.user_dir is None:
            raise SkillError("no user skills folder configured")
        name, description = validate({"name": name, "description": description}, name)
        if self.get(name) is not None and self.get(name).source == "user":  # type: ignore[union-attr]
            raise SkillError(f"a skill called {name!r} already exists")
        if len(instructions.encode("utf-8")) > MAX_SKILL_BYTES - 2048:
            raise SkillError("instructions are too long")
        folder = self.user_dir / name
        folder.mkdir(parents=True, exist_ok=True)
        front = yaml.safe_dump({"name": name, "description": description}, allow_unicode=True,
                               sort_keys=False).strip()
        (folder / "SKILL.md").write_text(f"---\n{front}\n---\n\n{instructions.strip()}\n",
                                         encoding="utf-8")
        self.reload()
        created = self.get(name)
        assert created is not None
        return created
