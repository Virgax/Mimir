"""The only HTTP client Mimir uses. It refuses every host that is not on the allowlist.

Spec section 2.2. The check lives in the transport, so it also applies to every
redirect hop httpx follows: a Graph URL that redirects to an unlisted CDN is refused.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from typing import Any

import httpx

LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})


class HostNotAllowedError(httpx.TransportError):
    """Raised before any connection is opened to a host that is not allowlisted."""

    def __init__(self, url: httpx.URL, reason: str) -> None:
        super().__init__(f"Refused outbound request to {url.host!r}: {reason}")
        self.host = url.host
        self.reason = reason


class Allowlist:
    def __init__(self, hosts: Iterable[str], local_ports: Iterable[int] = ()) -> None:
        self.hosts = frozenset(h.lower().rstrip(".") for h in hosts)
        self.local_ports = frozenset(local_ports)

    def check(self, url: httpx.URL) -> None:
        host = (url.host or "").lower().rstrip(".")
        if not host:
            raise HostNotAllowedError(url, "no host")
        if _is_loopback(host):
            port = url.port or (443 if url.scheme == "https" else 80)
            if port not in self.local_ports:
                raise HostNotAllowedError(url, f"loopback port {port} not allowed")
            return
        if url.scheme != "https":
            raise HostNotAllowedError(url, "external requests must use https")
        if _is_ip(host):
            raise HostNotAllowedError(url, "IP literals are never allowed")
        if host not in self.hosts:
            raise HostNotAllowedError(url, "host not on allowlist")


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def _is_loopback(host: str) -> bool:
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


class _AllowlistTransport(httpx.BaseTransport):
    def __init__(self, allowlist: Allowlist, inner: httpx.BaseTransport) -> None:
        self._allowlist = allowlist
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self._allowlist.check(request.url)
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


class _AsyncAllowlistTransport(httpx.AsyncBaseTransport):
    def __init__(self, allowlist: Allowlist, inner: httpx.AsyncBaseTransport) -> None:
        self._allowlist = allowlist
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self._allowlist.check(request.url)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def make_client(
    allowlist: Allowlist,
    *,
    transport: httpx.BaseTransport | None = None,
    **kwargs: Any,
) -> httpx.Client:
    """Build a sync client. `transport` is for tests (httpx.MockTransport)."""
    inner = transport or httpx.HTTPTransport(retries=0)
    kwargs.setdefault("timeout", 30.0)
    kwargs.setdefault("follow_redirects", True)
    # trust_env=False: ignore proxy env vars, so traffic cannot be silently rerouted.
    return httpx.Client(transport=_AllowlistTransport(allowlist, inner), trust_env=False, **kwargs)


def make_async_client(
    allowlist: Allowlist,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    **kwargs: Any,
) -> httpx.AsyncClient:
    inner = transport or httpx.AsyncHTTPTransport(retries=0)
    kwargs.setdefault("timeout", 30.0)
    kwargs.setdefault("follow_redirects", True)
    return httpx.AsyncClient(
        transport=_AsyncAllowlistTransport(allowlist, inner), trust_env=False, **kwargs
    )


def from_config(cfg: Any) -> Allowlist:
    """Build the allowlist from a MimirConfig."""
    return Allowlist(cfg.network.all_hosts(), cfg.network.local_ports)
