"""Where Mimir keeps its files on each OS. Nothing here is ever inside the repository."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "Mimir"


def data_dir() -> Path:
    """Per-user data directory (database, logs, config)."""
    override = os.environ.get("MIMIR_HOME")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME.lower()


def config_path() -> Path:
    override = os.environ.get("MIMIR_CONFIG")
    return Path(override) if override else data_dir() / "config.toml"


def database_path() -> Path:
    return data_dir() / "mimir.db"


def user_skills_dir() -> Path:
    return data_dir() / "skills"


def bundled_skills_dir() -> Path:
    """Skills shipped with Mimir: the repo's skills/ in development, else the package copy."""
    repo = Path(__file__).resolve().parents[2] / "skills"
    if repo.is_dir():
        return repo
    return Path(__file__).resolve().parent / "_skills"


def ensure_data_dir() -> Path:
    path = data_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path
