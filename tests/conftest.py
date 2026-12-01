"""Shared fixtures. No test touches the network, a real model, or a real account."""

from __future__ import annotations

import json
import pathlib
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest

from mimir.config import MimirConfig
from mimir.core import Mimir


class FakeModel:
    """A scripted OpenAI-compatible runtime.

    Script entries are either a string (final answer), a list of (tool_name, args) tool
    calls, or a callable taking the request body and returning one of those. Plan requests
    (response_format json_schema) are answered automatically and not consumed from the script.
    """

    def __init__(self) -> None:
        self.script: list[Any] = []
        self.requests: list[dict[str, Any]] = []
        self.plans = 0

    def push(self, *entries: Any) -> None:
        self.script.extend(entries)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "test-model"}]})
        body = json.loads(request.content)
        self.requests.append(body)
        if "response_format" in body:
            self.plans += 1
            plan = {"summary": "Do the requested task", "steps": ["step one"], "risks": []}
            return _reply(content=json.dumps(plan))
        if not self.script:
            return _reply(content="(script exhausted)")
        entry = self.script.pop(0)
        if callable(entry):
            entry = entry(body)
        if isinstance(entry, str):
            return _reply(content=entry)
        calls = [{"id": f"c{i}", "type": "function",
                  "function": {"name": name.replace(".", "__"),
                               "arguments": json.dumps(args) if not isinstance(args, str)
                               else args}}
                 for i, (name, args) in enumerate(entry)]
        return _reply(content="", tool_calls=calls)

    def tools_offered(self, index: int = -1) -> list[str]:
        body = [r for r in self.requests if "response_format" not in r][index]
        return [t["function"]["name"].replace("__", ".") for t in body.get("tools") or []]


def _reply(content: str, tool_calls: list[dict[str, Any]] | None = None) -> httpx.Response:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return httpx.Response(200, json={
        "model": "test-model",
        "choices": [{"index": 0, "message": message,
                     "finish_reason": "tool_calls" if tool_calls else "stop"}],
    })


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test gets its own empty data folder (user skills, config)."""
    monkeypatch.setenv("MIMIR_HOME", str(tmp_path / "home"))


@pytest.fixture
def fake_model() -> FakeModel:
    return FakeModel()


@pytest.fixture
def cfg() -> MimirConfig:
    return MimirConfig()


@pytest.fixture
def make_mimir(cfg: MimirConfig, fake_model: FakeModel) -> Callable[..., Mimir]:
    created: list[Mimir] = []

    def factory(**kwargs: Any) -> Mimir:
        m = Mimir(cfg, db_path=":memory:",
                  model_transport=httpx.MockTransport(fake_model.handler), **kwargs)
        created.append(m)
        return m

    return factory


@pytest.fixture
async def mimir(make_mimir: Callable[..., Mimir]) -> AsyncIterator[Mimir]:
    m = make_mimir()
    yield m
    await m.gateway.aclose()
