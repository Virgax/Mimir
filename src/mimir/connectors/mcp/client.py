"""Minimal remote MCP client over Streamable HTTP (JSON-RPC 2.0), through the allowlist.

Implemented here rather than with an SDK so that every byte goes through Mimir's
allowlisted HTTP client (ADR 0011).
"""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass
from typing import Any

import httpx

from mimir import __version__
from mimir.connectors.mcp.oauth import AuthRequiredError, TokenManager

PROTOCOL_VERSION = "2025-06-18"


class McpError(RuntimeError):
    pass


@dataclass(frozen=True)
class McpTool:
    name: str
    description: str
    input_schema: dict[str, Any]
    read_only_hint: bool | None


class McpClient:
    def __init__(self, name: str, url: str, http: httpx.AsyncClient, tokens: TokenManager
                 ) -> None:
        self.name = name
        self.url = url
        self._http = http
        self._tokens = tokens
        self._ids = itertools.count(1)
        self._session_id: str | None = None
        self._initialized = False

    async def _rpc(self, method: str, params: dict[str, Any] | None = None, *,
                   notification: bool = False, retry_auth: bool = True) -> Any:
        token = await self._tokens.access_token(self._http, self.url)
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        msg_id = None
        if not notification:
            msg_id = next(self._ids)
            body["id"] = msg_id
        headers = {"Authorization": f"Bearer {token}",
                   "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": PROTOCOL_VERSION}
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        resp = await self._http.post(self.url, json=body, headers=headers)
        if resp.status_code == 401 and retry_auth:
            self._tokens.invalidate()
            return await self._rpc(method, params, notification=notification, retry_auth=False)
        if resp.status_code == 401:
            raise AuthRequiredError(f"{self.name}: not authorised; run `mimir connect {self.name}`")
        if resp.status_code == 404 and self._session_id:
            # Session expired on the server: start a new one once.
            self._session_id = None
            self._initialized = False
            await self.initialize()
            return await self._rpc(method, params, notification=notification)
        if notification:
            return None
        if resp.status_code >= 400:
            raise McpError(f"{self.name}: HTTP {resp.status_code}: {resp.text[:200]}")
        if sid := resp.headers.get("mcp-session-id"):
            self._session_id = sid
        message = _read_response(resp, msg_id)
        if "error" in message:
            err = message["error"]
            raise McpError(f"{self.name}: {err.get('message', 'error')} ({err.get('code')})")
        return message.get("result")

    async def initialize(self) -> dict[str, Any]:
        result = await self._rpc("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "mimir", "version": __version__},
        })
        await self._rpc("notifications/initialized", notification=True)
        self._initialized = True
        return dict(result or {})

    async def list_tools(self) -> list[McpTool]:
        if not self._initialized:
            await self.initialize()
        tools: list[McpTool] = []
        cursor: str | None = None
        for _ in range(20):  # bounded paging
            result = await self._rpc("tools/list", {"cursor": cursor} if cursor else {})
            for t in result.get("tools", []):
                annotations = t.get("annotations") or {}
                tools.append(McpTool(
                    name=str(t["name"]), description=str(t.get("description", ""))[:1000],
                    input_schema=dict(t.get("inputSchema") or {"type": "object"}),
                    read_only_hint=annotations.get("readOnlyHint")))
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    async def call_tool(self, tool: str, arguments: dict[str, Any]) -> str:
        if not self._initialized:
            await self.initialize()
        result = await self._rpc("tools/call", {"name": tool, "arguments": arguments})
        text = _content_text(result or {})
        if (result or {}).get("isError"):
            raise McpError(f"{self.name}.{tool} failed: {text[:500]}")
        return text


def _read_response(resp: httpx.Response, msg_id: int | None) -> dict[str, Any]:
    ctype = resp.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        for event in resp.text.split("\n\n"):
            data = "\n".join(line[5:].lstrip() for line in event.splitlines()
                             if line.startswith("data:"))
            if not data:
                continue
            message = json.loads(data)
            if isinstance(message, dict) and message.get("id") == msg_id:
                return message
        raise McpError("no response for request in event stream")
    message = resp.json()
    if not isinstance(message, dict):
        raise McpError("unexpected JSON-RPC response")
    return message


def _content_text(result: dict[str, Any]) -> str:
    parts = []
    for block in result.get("content") or []:
        kind = block.get("type")
        if kind == "text":
            parts.append(str(block.get("text", "")))
        elif kind == "resource" and isinstance(block.get("resource"), dict):
            parts.append(str(block["resource"].get("text", "")))
        elif kind == "resource_link":
            parts.append(f"[{block.get('name', 'link')}] {block.get('uri', '')}")
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return "\n".join(parts)
