"""ModelGateway: the only code that talks to a model (spec section 6).

It speaks the OpenAI-compatible API that both Ollama and llama.cpp's server expose,
on loopback only, through the allowlisted HTTP client. Models are chosen by role.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from mimir.config import MimirConfig
from mimir.net import allowlist

Role = Literal["agent", "fast", "classifier", "embed"]


class ModelError(RuntimeError):
    pass


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ChatResult:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str | None = None
    model: str = ""


class ModelGateway:
    def __init__(self, cfg: MimirConfig, *, transport: httpx.AsyncBaseTransport | None = None
                 ) -> None:
        self._cfg = cfg
        self._base = cfg.models.base_url.rstrip("/")
        self._client = allowlist.make_async_client(
            allowlist.from_config(cfg), transport=transport,
            timeout=cfg.models.request_timeout_s,
            # Ollama ignores the key; llama.cpp can require one. Never a hosted key.
            headers={"Authorization": "Bearer local"},
        )

    def model_for(self, role: Role) -> str:
        name: str = getattr(self._cfg.models.roles, role)
        return name

    async def chat(
        self,
        role: Role,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        json_schema: dict[str, Any] | None = None,
        temperature: float = 0.2,
    ) -> ChatResult:
        body: dict[str, Any] = {
            "model": self.model_for(role),
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if json_schema is not None:
            # Constrained output where the runtime supports it.
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": json_schema, "strict": True},
            }
        data = await self._post("/chat/completions", body)
        try:
            choice = data["choices"][0]
            msg = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError(f"malformed response from model runtime: {exc}") from exc
        calls = [
            ToolCall(
                id=str(c.get("id") or f"call_{i}"),
                name=str(c["function"]["name"]),
                arguments=_as_json_text(c["function"].get("arguments")),
            )
            for i, c in enumerate(msg.get("tool_calls") or [])
        ]
        return ChatResult(
            content=msg.get("content") or "",
            tool_calls=calls,
            finish_reason=choice.get("finish_reason"),
            model=str(data.get("model", "")),
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        data = await self._post("/embeddings", {"model": self.model_for("embed"), "input": texts})
        try:
            return [list(map(float, d["embedding"])) for d in data["data"]]
        except (KeyError, TypeError) as exc:
            raise ModelError(f"malformed embeddings response: {exc}") from exc

    async def list_models(self) -> list[str]:
        resp = await self._client.get(f"{self._base}/models")
        resp.raise_for_status()
        return sorted(str(m["id"]) for m in resp.json().get("data", []))

    async def health(self) -> tuple[bool, str]:
        try:
            models = await self.list_models()
        except (httpx.HTTPError, ValueError) as exc:
            return False, f"model runtime unreachable at {self._base}: {exc}"
        return True, f"{len(models)} model(s) available"

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            resp = await self._client.post(f"{self._base}{path}", json=body)
        except httpx.HTTPError as exc:
            raise ModelError(f"model runtime request failed: {exc}") from exc
        if resp.status_code >= 400:
            raise ModelError(f"model runtime returned {resp.status_code}: {resp.text[:300]}")
        result: dict[str, Any] = resp.json()
        return result

    async def aclose(self) -> None:
        await self._client.aclose()


def _as_json_text(arguments: Any) -> str:
    import json

    if arguments is None:
        return "{}"
    if isinstance(arguments, str):
        return arguments
    return json.dumps(arguments)
