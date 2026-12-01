"""OAuth for remote MCP servers (MCP authorization spec): discovery, dynamic client
registration, authorization code + PKCE S256 with a loopback redirect, refresh.

Every request goes through the allowlisted client, so each host involved (MCP server,
authorization server) must be in config. Only the refresh token and client id are stored,
in the OS credential store; the access token stays in memory (ADR 0011).
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

import httpx

from mimir.platform.credentials import CredentialStore


class OAuthError(RuntimeError):
    pass


class AuthRequiredError(OAuthError):
    """No usable credentials: the operator must run `mimir connect <name>`."""


@dataclass(frozen=True)
class AuthServerMetadata:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str | None
    resource: str  # the MCP server's canonical resource identifier (RFC 8707)
    scopes: tuple[str, ...] = ()


def pkce_pair() -> tuple[str, str]:
    """(verifier, S256 challenge)."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def _resource_metadata_from_header(header: str) -> str | None:
    # WWW-Authenticate: Bearer resource_metadata="https://.../.well-known/oauth-protected-resource"
    for part in header.split(","):
        key, _, value = part.strip().removeprefix("Bearer ").partition("=")
        if key.strip() == "resource_metadata":
            return value.strip().strip('"')
    return None


async def discover(client: httpx.AsyncClient, server_url: str) -> AuthServerMetadata:
    """Find the authorization server for an MCP server."""
    resource_meta_url: str | None = None
    probe = await client.post(server_url, json={"jsonrpc": "2.0", "id": 0, "method": "ping"},
                              headers={"Accept": "application/json, text/event-stream"})
    if probe.status_code == 401:
        resource_meta_url = _resource_metadata_from_header(
            probe.headers.get("www-authenticate", ""))
    path = urlparse(server_url).path.rstrip("/")
    candidates = [u for u in (
        resource_meta_url,
        f"{_origin(server_url)}/.well-known/oauth-protected-resource{path}",
        f"{_origin(server_url)}/.well-known/oauth-protected-resource",
    ) if u]
    resource = server_url
    as_url: str | None = None
    scopes: tuple[str, ...] = ()
    for url in candidates:
        resp = await client.get(url)
        if resp.status_code == 200:
            meta = resp.json()
            servers = meta.get("authorization_servers") or []
            if servers:
                as_url = str(servers[0])
                resource = str(meta.get("resource") or server_url)
                scopes = tuple(meta.get("scopes_supported") or ())
                break
    if as_url is None:
        # Older servers: the MCP server's origin is the authorization server.
        as_url = _origin(server_url)

    as_path = urlparse(as_url).path.rstrip("/")
    for well_known in (
        f"{_origin(as_url)}/.well-known/oauth-authorization-server{as_path}",
        f"{_origin(as_url)}/.well-known/openid-configuration{as_path}",
        f"{as_url.rstrip('/')}/.well-known/openid-configuration",
    ):
        resp = await client.get(well_known)
        if resp.status_code == 200:
            meta = resp.json()
            methods = meta.get("code_challenge_methods_supported")
            if methods is not None and "S256" not in methods:
                raise OAuthError("authorization server does not support PKCE S256")
            return AuthServerMetadata(
                issuer=str(meta.get("issuer", as_url)),
                authorization_endpoint=str(meta["authorization_endpoint"]),
                token_endpoint=str(meta["token_endpoint"]),
                registration_endpoint=meta.get("registration_endpoint"),
                resource=resource,
                scopes=scopes or tuple(meta.get("scopes_supported") or ()),
            )
    # Last resort per the 2025-03-26 spec: default endpoint paths on the origin.
    base = _origin(as_url)
    return AuthServerMetadata(base, urljoin(base, "/authorize"), urljoin(base, "/token"),
                              urljoin(base, "/register"), resource, scopes)


async def register_client(client: httpx.AsyncClient, meta: AuthServerMetadata,
                          redirect_uri: str) -> str:
    if not meta.registration_endpoint:
        raise OAuthError("server has no dynamic registration; set client_id in config")
    resp = await client.post(meta.registration_endpoint, json={
        "client_name": "Mimir (local assistant)",
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    })
    if resp.status_code >= 400:
        raise OAuthError(f"client registration failed: {resp.status_code} {resp.text[:200]}")
    return str(resp.json()["client_id"])


def authorization_url(meta: AuthServerMetadata, client_id: str, redirect_uri: str,
                      challenge: str, state: str, scopes: list[str]) -> str:
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "resource": meta.resource,
    }
    if scopes:
        params["scope"] = " ".join(scopes)
    sep = "&" if "?" in meta.authorization_endpoint else "?"
    return f"{meta.authorization_endpoint}{sep}{urlencode(params)}"


def parse_callback(path: str, expected_state: str) -> str:
    """Extract the code from the redirect, checking state. Raises OAuthError."""
    query = parse_qs(urlparse(path).query)
    if "error" in query:
        raise OAuthError(f"sign-in refused: {query['error'][0]}")
    if query.get("state", [""])[0] != expected_state:
        raise OAuthError("state mismatch: possible forged redirect")
    code = query.get("code", [""])[0]
    if not code:
        raise OAuthError("no authorization code in redirect")
    return code


def wait_for_redirect(port: int, state: str, timeout_s: float = 300) -> str:
    """Serve one request on 127.0.0.1:<port>/callback and return the authorization code."""
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # keep codes out of logs
            pass

        def do_GET(self) -> None:
            if not self.path.startswith("/callback"):
                self.send_response(404)
                self.end_headers()
                return
            try:
                result["code"] = parse_callback(self.path, state)
                message = "Mimir is connected. You can close this tab."
                self.send_response(200)
            except OAuthError as exc:
                result["error"] = str(exc)
                message = f"Connection failed: {exc}"
                self.send_response(400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(message.encode("utf-8"))

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = 1.0
    deadline = time.monotonic() + timeout_s
    try:
        while not result and time.monotonic() < deadline:
            server.handle_request()
    finally:
        server.server_close()
    if "error" in result:
        raise OAuthError(result["error"])
    if "code" not in result:
        raise OAuthError("timed out waiting for sign-in")
    return result["code"]


class TokenManager:
    """Access tokens in memory; refresh token and client id in the credential store."""

    def __init__(self, name: str, store: CredentialStore) -> None:
        self.name = name
        self._store = store
        self._access: str | None = None
        self._expires_at = 0.0
        self._lock = threading.Lock()
        self.meta: AuthServerMetadata | None = None

    def _key(self, kind: str) -> str:
        return f"mcp:{self.name}:{kind}"

    @property
    def client_id(self) -> str | None:
        return self._store.get(self._key("client_id"))

    def has_refresh_token(self) -> bool:
        return bool(self._store.get(self._key("refresh_token")))

    def save(self, client_id: str, tokens: dict[str, Any]) -> None:
        self._store.set(self._key("client_id"), client_id)
        self._apply(tokens)

    def _apply(self, tokens: dict[str, Any]) -> None:
        if "access_token" not in tokens:
            raise OAuthError("token response has no access_token")
        with self._lock:
            self._access = str(tokens["access_token"])
            self._expires_at = time.monotonic() + float(tokens.get("expires_in", 3600)) - 60
        if tokens.get("refresh_token"):
            self._store.set(self._key("refresh_token"), str(tokens["refresh_token"]))

    def forget(self) -> None:
        for kind in ("client_id", "refresh_token"):
            self._store.delete(self._key(kind))
        with self._lock:
            self._access = None

    async def access_token(self, client: httpx.AsyncClient, server_url: str) -> str:
        with self._lock:
            if self._access and time.monotonic() < self._expires_at:
                return self._access
        refresh = self._store.get(self._key("refresh_token"))
        client_id = self.client_id
        if not refresh or not client_id:
            raise AuthRequiredError(
                f"{self.name} is not connected; run `mimir connect {self.name}`")
        if self.meta is None:
            self.meta = await discover(client, server_url)
        resp = await client.post(self.meta.token_endpoint, data={
            "grant_type": "refresh_token", "refresh_token": refresh, "client_id": client_id,
            "resource": self.meta.resource,
        })
        if resp.status_code >= 400:
            raise AuthRequiredError(f"{self.name} sign-in expired ({resp.status_code}); "
                                    f"run `mimir connect {self.name}`")
        self._apply(resp.json())
        assert self._access is not None
        return self._access

    def invalidate(self) -> None:
        with self._lock:
            self._access = None


async def exchange_code(client: httpx.AsyncClient, meta: AuthServerMetadata, client_id: str,
                        code: str, verifier: str, redirect_uri: str) -> dict[str, Any]:
    resp = await client.post(meta.token_endpoint, data={
        "grant_type": "authorization_code", "code": code, "client_id": client_id,
        "code_verifier": verifier, "redirect_uri": redirect_uri, "resource": meta.resource,
    })
    if resp.status_code >= 400:
        raise OAuthError(f"token exchange failed: {resp.status_code} {resp.text[:200]}")
    data: dict[str, Any] = resp.json()
    return data


def describe(meta: AuthServerMetadata) -> str:
    return json.dumps({"issuer": meta.issuer, "authorize": meta.authorization_endpoint,
                       "token": meta.token_endpoint,
                       "register": meta.registration_endpoint}, indent=2)
