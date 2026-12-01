"""Turn a remote MCP server's tools into Mimir tools, and run the one-time sign-in."""

from __future__ import annotations

import asyncio
import copy
import logging
import secrets
import webbrowser
from typing import Any

import httpx
import jsonschema

from mimir.config import McpConnectorConfig
from mimir.connectors.mcp import oauth
from mimir.connectors.mcp.client import McpClient, McpTool
from mimir.platform.credentials import CredentialStore
from mimir.runtime.tools import Tier, Tool, ToolContext

log = logging.getLogger(__name__)


class McpConnector:
    def __init__(self, name: str, cfg: McpConnectorConfig, http: httpx.AsyncClient,
                 store: CredentialStore) -> None:
        self.name = name
        self.cfg = cfg
        self.http = http
        self.tokens = oauth.TokenManager(name, store)
        self.client = McpClient(name, cfg.url, http, self.tokens)

    @property
    def connected(self) -> bool:
        return self.tokens.has_refresh_token()

    async def connect_interactive(self, *, open_browser: bool = True) -> str:
        """Sign in once in the user's browser. Returns a short status line."""
        redirect = f"http://127.0.0.1:{self.cfg.redirect_port}/callback"
        meta = await oauth.discover(self.http, self.cfg.url)
        client_id = self.cfg.client_id or self.tokens.client_id
        if not client_id:
            client_id = await oauth.register_client(self.http, meta, redirect)
        verifier, challenge = oauth.pkce_pair()
        state = secrets.token_urlsafe(24)
        url = oauth.authorization_url(meta, client_id, redirect, challenge, state,
                                      self.cfg.scopes or list(meta.scopes))
        print(f"Sign in to {self.name} in your browser. If it does not open, visit:\n{url}\n")
        if open_browser:
            webbrowser.open(url)
        code = await asyncio.to_thread(oauth.wait_for_redirect, self.cfg.redirect_port, state)
        tokens = await oauth.exchange_code(self.http, meta, client_id, code, verifier, redirect)
        self.tokens.meta = meta
        self.tokens.save(client_id, tokens)
        tools = await self.client.list_tools()
        return f"{self.name} connected: {len(tools)} tool(s) available"

    async def tools(self) -> list[Tool]:
        """Discover the server's tools and wrap them as Mimir tools."""
        result = []
        for t in await self.client.list_tools():
            if self.cfg.allow_tools and t.name not in self.cfg.allow_tools:
                continue
            wrapped = self._wrap(t)
            if wrapped is not None:
                result.append(wrapped)
        return result

    def _wrap(self, t: McpTool) -> Tool | None:
        schema = _normalise_schema(t.input_schema)
        if schema is None:
            log.warning("skipping %s.%s: invalid input schema", self.name, t.name)
            return None
        tier = Tier(self.cfg.tier)
        if tier == Tier.READ and t.read_only_hint is False:
            # The server says this tool changes things: never run it silently.
            tier = Tier.ACT
        client, remote_name = self.client, t.name

        async def handler(args: dict[str, Any], ctx: ToolContext) -> str:
            return await client.call_tool(remote_name, args)

        local = f"{self.name}.{_safe(t.name)}"

        def describe(args: dict[str, Any]) -> str:
            return f"{local} {_short(args)}"

        return Tool(
            name=local,
            description=(t.description or f"{t.name} from {self.name}")
            + f" (from {self.name}; returns external content)",
            parameters=schema, tier=tier, handler=handler, category=local,
            returns_untrusted=True,
            describe=describe,
        )


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "_-" else "_" for c in name)[:48]


def _short(args: dict[str, Any]) -> str:
    text = ", ".join(f"{k}={v}" for k, v in args.items())
    return text[:150]


def _normalise_schema(schema: dict[str, Any]) -> dict[str, Any] | None:
    """Mimir requires object schemas that reject unknown keys."""
    s = copy.deepcopy(schema) if schema else {}
    s.setdefault("type", "object")
    if s.get("type") != "object":
        return None
    s.setdefault("properties", {})
    s["additionalProperties"] = False
    s.pop("$schema", None)
    try:
        jsonschema.Draft202012Validator.check_schema(s)
    except jsonschema.SchemaError:
        return None
    return s
