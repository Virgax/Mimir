"""`mimir doctor`: hardware, config, credential store, database, model runtime, allowlist."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import httpx

from mimir import config as config_mod
from mimir import inventory, paths
from mimir.memory.db import Database
from mimir.models.gateway import ModelGateway
from mimir.net import allowlist
from mimir.runtime.audit import AuditLog

Status = Literal["ok", "warn", "fail"]


@dataclass
class Check:
    name: str
    status: Status
    detail: str


def _allowlist_self_test(cfg: config_mod.MimirConfig) -> Check:
    """Prove a non-allowlisted host is refused before any connection is opened."""

    def never_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError("transport reached for a refused host")

    client = allowlist.make_client(allowlist.from_config(cfg),
                                   transport=httpx.MockTransport(never_called))
    try:
        client.get("https://example.com/")
    except allowlist.HostNotAllowedError:
        return Check("allowlist", "ok", "requests to non-allowlisted hosts are refused")
    except AssertionError:
        return Check("allowlist", "fail", "a non-allowlisted request reached the network layer")
    finally:
        client.close()
    return Check("allowlist", "fail", "a non-allowlisted request was not refused")


def run_checks(config_file: Path | None = None, db_path: Path | None = None) -> list[Check]:
    checks: list[Check] = []

    inv = inventory.collect(paths.data_dir() if paths.data_dir().exists() else None)
    gpu = ", ".join(f"{g.name} ({g.memory_gb or 'shared'} GB)" for g in inv.gpus) or "none found"
    checks.append(Check(
        "hardware", "ok",
        f"{inv.machine} {inv.cpu[:60]} | RAM {inv.memory_total_gb} GB | GPU {gpu} | "
        f"unified={inv.unified_memory} | disk free {inv.disk_free_gb} GB | "
        f"model budget ~{inv.model_budget_gb():.0f} GB"))
    if inv.emulated:
        checks.append(Check("python", "fail",
                            f"Python {inv.python_version} is {inv.python_arch} running under "
                            "emulation on Arm64; install native Arm64 Python"))
    else:
        checks.append(Check("python", "ok", f"Python {inv.python_version} ({inv.python_arch})"))

    target = config_file or paths.config_path()
    try:
        cfg = config_mod.load(target)
        exists = target.exists()
        checks.append(Check("config", "ok" if exists else "warn",
                            f"{target}" if exists else f"{target} missing; using defaults "
                            "(run `mimir init`)"))
    except Exception as exc:
        checks.append(Check("config", "fail", f"{target}: {exc}"))
        cfg = config_mod.MimirConfig()

    try:
        from mimir.platform.credentials import KeyringStore

        store = KeyringStore()
        checks.append(Check("credentials", "ok", f"OS credential store: {store.backend_name}"))
    except Exception as exc:
        checks.append(Check("credentials", "fail", str(exc)))

    db_file = db_path or paths.database_path()
    if db_file.exists():
        try:
            db = Database(db_file)
            ok, bad = AuditLog(db).verify()
            checks.append(Check("database", "ok", f"{db_file} schema v{db.schema_version()}"))
            checks.append(Check("audit", "ok" if ok else "fail",
                                "hash chain intact" if ok else f"chain broken at entry {bad}"))
            db.close()
        except Exception as exc:
            checks.append(Check("database", "fail", f"{db_file}: {exc}"))
    else:
        checks.append(Check("database", "warn", f"{db_file} not created yet (starts on first run)"))

    checks.extend(asyncio.run(_model_checks(cfg)))
    if cfg.skills.enabled:
        from mimir.skills.library import SkillLibrary

        lib = SkillLibrary([("bundled", paths.bundled_skills_dir()),
                            *[("extra", Path(d)) for d in cfg.skills.extra_dirs],
                            ("user", paths.user_skills_dir())])
        names = ", ".join(s.name for s in lib.all())
        checks.append(Check("skills", "warn" if lib.errors else "ok",
                            f"{len(lib.all())} loaded ({names})"
                            + (f"; could not load: {', '.join(lib.errors)}" if lib.errors
                               else "")))
    if cfg.improve.enabled:
        if not cfg.improve.repo:
            checks.append(Check("improve", "fail", "[improve] repo is not set"))
        elif "api.github.com" not in cfg.network.all_hosts():
            checks.append(Check("improve", "fail",
                                "api.github.com is not in [network] extra_hosts"))
        else:
            try:
                from mimir.improve.github import TOKEN_NAME
                from mimir.platform.credentials import KeyringStore

                has = bool(KeyringStore().get(TOKEN_NAME))
            except Exception:
                has = False
            checks.append(Check("improve", "ok" if has else "warn",
                                f"requests go to {cfg.improve.repo}" if has
                                else "no GitHub token: run `mimir github-token`"))
    for name, ccfg in cfg.connectors.mcp.items():
        host = urlparse(ccfg.url).hostname or ""
        if host not in cfg.network.all_hosts():
            checks.append(Check(f"connector:{name}", "fail",
                                f"{host} is not in [network] extra_hosts"))
            continue
        try:
            from mimir.connectors.mcp.oauth import TokenManager
            from mimir.platform.credentials import KeyringStore

            connected = TokenManager(name, KeyringStore()).has_refresh_token()
        except Exception:
            connected = False
        checks.append(Check(f"connector:{name}", "ok" if connected else "warn",
                            "signed in" if connected else f"not signed in: `mimir connect {name}`"))
    checks.append(_allowlist_self_test(cfg))
    return checks


async def _model_checks(cfg: config_mod.MimirConfig) -> list[Check]:
    gateway = ModelGateway(cfg)
    try:
        ok, detail = await gateway.health()
        if not ok:
            return [Check("model runtime", "fail", detail)]
        out = [Check("model runtime", "ok", f"{cfg.models.runtime} at {cfg.models.base_url}: "
                                            f"{detail}")]
        available = set(await gateway.list_models())
        for role in ("agent", "fast", "classifier", "embed"):
            name = getattr(cfg.models.roles, role)
            present = name in available or f"{name}:latest" in available
            note = "present" if present else "not pulled (run installer/pull-models.ps1)"
            out.append(Check(f"model:{role}", "ok" if present else "fail", f"{name} {note}"))
        return out
    finally:
        await gateway.aclose()


def render(checks: list[Check]) -> str:
    mark = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}
    width = max(len(c.name) for c in checks)
    return "\n".join(f"[{mark[c.status]}] {c.name.ljust(width)}  {c.detail}" for c in checks)
