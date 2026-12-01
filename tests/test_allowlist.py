"""Spec section 2.2 / Phase 0 acceptance: a request to a non-allowlisted host is refused."""

from __future__ import annotations

import httpx
import pytest

from mimir.config import MimirConfig
from mimir.doctor import _allowlist_self_test
from mimir.net import Allowlist, HostNotAllowedError, from_config, make_async_client, make_client


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"host": request.url.host})


@pytest.fixture
def allow() -> Allowlist:
    return from_config(MimirConfig())


def test_non_allowlisted_host_is_refused_before_transport(allow: Allowlist) -> None:
    reached: list[str] = []

    def spy(request: httpx.Request) -> httpx.Response:
        reached.append(str(request.url))
        return httpx.Response(200)

    with make_client(allow, transport=httpx.MockTransport(spy)) as client:
        with pytest.raises(HostNotAllowedError):
            client.get("https://api.openai.com/v1/chat/completions")
    assert reached == []


def test_allowlisted_host_passes(allow: Allowlist) -> None:
    with make_client(allow, transport=httpx.MockTransport(_ok)) as client:
        assert client.get("https://graph.microsoft.com/v1.0/me").status_code == 200


def test_redirect_to_unlisted_host_is_refused(allow: Allowlist) -> None:
    def redirector(request: httpx.Request) -> httpx.Response:
        if request.url.host == "graph.microsoft.com":
            return httpx.Response(302, headers={"location": "https://evil.example.net/x"})
        return httpx.Response(200)

    with make_client(allow, transport=httpx.MockTransport(redirector)) as client:
        with pytest.raises(HostNotAllowedError):
            client.get("https://graph.microsoft.com/v1.0/me/drive/items/1/content")


@pytest.mark.parametrize("url", [
    "http://graph.microsoft.com/v1.0/me",          # plain http
    "https://20.190.0.1/",                          # IP literal
    "https://graph.microsoft.com.evil.net/",        # suffix trick
    "https://evilgraph.microsoft.com/",             # not exact
    "https://GRAPH.microsoft.com.attacker.io/",
    "http://127.0.0.1:22/",                         # loopback port not listed
])
def test_tricky_urls_are_refused(allow: Allowlist, url: str) -> None:
    with make_client(allow, transport=httpx.MockTransport(_ok)) as client:
        with pytest.raises(HostNotAllowedError):
            client.get(url)


def test_case_and_trailing_dot_normalised(allow: Allowlist) -> None:
    with make_client(allow, transport=httpx.MockTransport(_ok)) as client:
        assert client.get("https://Graph.Microsoft.com./v1.0/me").status_code == 200


def test_model_runtime_port_on_loopback_allowed(allow: Allowlist) -> None:
    with make_client(allow, transport=httpx.MockTransport(_ok)) as client:
        assert client.get("http://127.0.0.1:11434/v1/models").status_code == 200


async def test_async_client_is_also_guarded(allow: Allowlist) -> None:
    async with make_async_client(allow, transport=httpx.MockTransport(_ok)) as client:
        with pytest.raises(HostNotAllowedError):
            await client.get("https://huggingface.co/")


def test_proxy_env_is_ignored(monkeypatch: pytest.MonkeyPatch, allow: Allowlist) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    with make_client(allow, transport=httpx.MockTransport(_ok)) as client:
        assert client.get("https://gmail.googleapis.com/").json()["host"] == "gmail.googleapis.com"


def test_extra_hosts_from_config() -> None:
    cfg = MimirConfig.model_validate({"network": {"extra_hosts": ["contoso.sharepoint.com"]}})
    with make_client(from_config(cfg), transport=httpx.MockTransport(_ok)) as client:
        assert client.get("https://contoso.sharepoint.com/x").status_code == 200


@pytest.mark.parametrize("bad", ["*.sharepoint.com", "https://x.com", "x.com:443", ""])
def test_config_rejects_non_exact_hosts(bad: str) -> None:
    with pytest.raises(ValueError):
        MimirConfig.model_validate({"network": {"extra_hosts": [bad]}})


def test_doctor_self_test_passes() -> None:
    assert _allowlist_self_test(MimirConfig()).status == "ok"
