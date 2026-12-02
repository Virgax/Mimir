"""Command line: `mimir doctor | init | serve | open | inventory | audit-verify`."""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from mimir import __version__, paths


def _cmd_doctor(args: argparse.Namespace) -> int:
    from mimir import doctor

    checks = doctor.run_checks(Path(args.config) if args.config else None)
    print(doctor.render(checks))
    return 1 if any(c.status == "fail" for c in checks) else 0


def _cmd_init(args: argparse.Namespace) -> int:
    from mimir import config
    from mimir.platform.credentials import default_store, get_or_create_api_token

    paths.ensure_data_dir()
    target = config.write_default()
    get_or_create_api_token(default_store())
    print(f"Config: {target}\nData:   {paths.data_dir()}\nAPI token stored in the OS "
          "credential store.")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from mimir import config
    from mimir.core import Mimir
    from mimir.platform.credentials import default_store, get_or_create_api_token
    from mimir.service.app import create_app

    cfg = config.load()
    paths.ensure_data_dir()
    token = get_or_create_api_token(default_store())
    app = create_app(Mimir(cfg), token)
    uvicorn.run(app, host=cfg.service.host, port=cfg.service.port, log_level="warning",
                access_log=False, server_header=False, date_header=False)
    return 0


def _cmd_open(args: argparse.Namespace) -> int:
    from mimir import config
    from mimir.platform.credentials import default_store, get_or_create_api_token

    cfg = config.load()
    token = get_or_create_api_token(default_store())
    # The token goes in the fragment: the browser keeps it, the server never logs it.
    webbrowser.open(f"http://127.0.0.1:{cfg.service.port}/#token={token}")
    return 0


def _cmd_inventory(args: argparse.Namespace) -> int:
    from mimir import inventory

    inv = inventory.collect()
    print(json.dumps({"inventory": inv.to_dict(), "recommendation": inventory.recommend(inv)},
                     indent=2))
    return 0


def _cmd_connect(args: argparse.Namespace) -> int:
    import asyncio

    from mimir import config
    from mimir.connectors.mcp.bridge import McpConnector
    from mimir.net import allowlist
    from mimir.platform.credentials import default_store

    cfg = config.load()
    ccfg = cfg.connectors.mcp.get(args.name)
    if ccfg is None:
        print(f"No connector {args.name!r} in config ([connectors.mcp.{args.name}]).")
        return 1

    async def run() -> int:
        async with allowlist.make_async_client(allowlist.from_config(cfg), timeout=60) as http:
            conn = McpConnector(args.name, ccfg, http, default_store())
            if args.forget:
                conn.tokens.forget()
                print(f"{args.name}: sign-in removed from the credential store.")
                return 0
            try:
                print(await conn.connect_interactive(open_browser=not args.no_browser))
            except allowlist.HostNotAllowedError as exc:
                print(f"Blocked: {exc.host} is not on the allowlist. If it belongs to "
                      f"{args.name}, add it to [network] extra_hosts in config and retry.")
                return 1
            return 0

    return asyncio.run(run())


def _cmd_github_token(args: argparse.Namespace) -> int:
    """Store (or remove) the GitHub token for improvement requests. Never echoed or logged."""
    import asyncio
    import getpass

    from mimir import config
    from mimir.improve.github import API, TOKEN_NAME, _headers
    from mimir.net import allowlist
    from mimir.platform.credentials import default_store

    store = default_store()
    if args.forget:
        store.delete(TOKEN_NAME)
        print("GitHub token removed from the credential store.")
        return 0
    cfg = config.load()
    if not cfg.improve.repo:
        print("Set [improve] repo = \"owner/name\" in config first.")
        return 1
    token = getpass.getpass("Fine-grained GitHub token (Issues read/write on "
                            f"{cfg.improve.repo} only): ").strip()
    if not token:
        print("No token entered.")
        return 1

    async def check() -> int:
        async with allowlist.make_async_client(allowlist.from_config(cfg)) as http:
            try:
                resp = await http.get(f"{API}/repos/{cfg.improve.repo}", headers=_headers(token))
            except allowlist.HostNotAllowedError:
                print("Blocked: add api.github.com to [network] extra_hosts first.")
                return 1
        if resp.status_code != 200:
            print(f"GitHub did not accept the token for {cfg.improve.repo} "
                  f"({resp.status_code}). Nothing was saved.")
            return 1
        store.set(TOKEN_NAME, token)
        print("Token verified and stored in the OS credential store.")
        return 0

    return asyncio.run(check())


def _cmd_roles(args: argparse.Namespace) -> int:
    from mimir import config

    print(json.dumps(config.load().models.roles.model_dump()))
    return 0


def _cmd_audit_verify(args: argparse.Namespace) -> int:
    from mimir.memory.db import Database
    from mimir.runtime.audit import AuditLog

    db = Database(paths.database_path())
    ok, bad = AuditLog(db).verify()
    print("audit log intact" if ok else f"audit log BROKEN at entry {bad}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mimir", description="Mimir, a local assistant.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    doctor_p = sub.add_parser("doctor", help="check hardware, config, models and safety")
    doctor_p.add_argument("--config", help="path to config.toml")
    doctor_p.set_defaults(func=_cmd_doctor)
    sub.add_parser("init", help="create config and API token").set_defaults(func=_cmd_init)
    sub.add_parser("serve", help="run the service").set_defaults(func=_cmd_serve)
    sub.add_parser("open", help="open the web UI").set_defaults(func=_cmd_open)
    sub.add_parser("inventory", help="hardware report").set_defaults(func=_cmd_inventory)
    connect_p = sub.add_parser("connect", help="sign in to a connector, e.g. plaud")
    connect_p.add_argument("name")
    connect_p.add_argument("--no-browser", action="store_true", help="print the link only")
    connect_p.add_argument("--forget", action="store_true", help="remove the stored sign-in")
    connect_p.set_defaults(func=_cmd_connect)
    gh_p = sub.add_parser("github-token", help="store the token for improvement requests")
    gh_p.add_argument("--forget", action="store_true", help="remove the stored token")
    gh_p.set_defaults(func=_cmd_github_token)
    sub.add_parser("roles", help="model per role, as JSON").set_defaults(func=_cmd_roles)
    sub.add_parser("audit-verify", help="check the audit log hash chain").set_defaults(
        func=_cmd_audit_verify)
    args = parser.parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    sys.exit(main())
