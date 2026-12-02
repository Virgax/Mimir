"""Configuration: a TOML file in the user's data directory, validated with pydantic.

Real tenant IDs, client IDs and account names live only in that local file, never in the repo.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mimir import paths

Language = Literal["en", "fr"]

# Spec section 2.2: the only external destinations, where the user's data already lives.
DEFAULT_ALLOWED_HOSTS: tuple[str, ...] = (
    "login.microsoftonline.com",
    "graph.microsoft.com",
    "accounts.google.com",
    "oauth2.googleapis.com",
    "gmail.googleapis.com",
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ServiceConfig(_Strict):
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)

    @field_validator("host")
    @classmethod
    def _loopback_only(cls, value: str) -> str:
        # Phase 0-4: the service never listens beyond loopback. Phase 5 changes this by ADR.
        if value not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("service.host must be a loopback address until phase 5")
        return value


class LanguageConfig(_Strict):
    default: Language = "en"


class UserConfig(_Strict):
    # IANA timezone for schedules, e.g. "America/Santo_Domingo".
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def _tz(cls, value: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown timezone {value!r}") from exc
        return value


class NetworkConfig(_Strict):
    allowed_hosts: list[str] = Field(default_factory=lambda: list(DEFAULT_ALLOWED_HOSTS))
    # Hosts added when a connector is switched on (e.g. the tenant's SharePoint host).
    # Each one is an explicit decision by the operator.
    extra_hosts: list[str] = Field(default_factory=list)
    # Loopback ports Mimir may call (model runtime). Other loopback ports are refused.
    local_ports: list[int] = Field(default_factory=lambda: [11434, 8080])

    @field_validator("allowed_hosts", "extra_hosts")
    @classmethod
    def _exact_hosts(cls, hosts: list[str]) -> list[str]:
        cleaned = []
        for host in hosts:
            h = host.strip().lower().rstrip(".")
            if not h or "*" in h or "/" in h or ":" in h:
                raise ValueError(f"allowlist entries must be exact hostnames, got {host!r}")
            cleaned.append(h)
        return cleaned

    def all_hosts(self) -> frozenset[str]:
        return frozenset(self.allowed_hosts) | frozenset(self.extra_hosts)


class ModelRoles(_Strict):
    agent: str = "gpt-oss:20b"
    fast: str = "gpt-oss:20b"
    classifier: str = "gemma3:4b"
    embed: str = "bge-m3"


class ModelsConfig(_Strict):
    runtime: Literal["ollama", "llamacpp"] = "ollama"
    base_url: str = "http://127.0.0.1:11434/v1"
    roles: ModelRoles = Field(default_factory=ModelRoles)
    request_timeout_s: float = 300.0

    @field_validator("base_url")
    @classmethod
    def _loopback_runtime(cls, value: str) -> str:
        host = urlparse(value).hostname or ""
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("models.base_url must point at a loopback address")
        return value


class RuntimeConfig(_Strict):
    max_steps: int = Field(default=12, ge=1, le=50)
    max_tool_retries: int = Field(default=2, ge=0, le=5)
    max_concurrent_runs: int = Field(default=1, ge=1, le=4)
    # After this many approved, successful runs of an action category, Mimir asks
    # whether to trust it from now on. Spec section 10, amended (ADR 0005).
    trust_threshold: int = Field(default=3, ge=1, le=20)
    max_subagent_depth: int = Field(default=1, ge=0, le=1)


class McpConnectorConfig(_Strict):
    """A remote MCP server, e.g. Plaud (ADR 0011). Its hosts must also be in network.extra_hosts."""

    enabled: bool = True
    url: str
    # Tier given to every tool from this server. Default 2: each call needs approval.
    tier: int = Field(default=2, ge=0, le=3)
    # Only these tools are used (empty = all the server offers).
    allow_tools: list[str] = Field(default_factory=list)
    # Pre-registered OAuth client id; when absent Mimir registers itself dynamically.
    client_id: str | None = None
    redirect_port: int = Field(default=8766, ge=1024, le=65535)
    scopes: list[str] = Field(default_factory=list)

    @field_validator("url")
    @classmethod
    def _https(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("MCP server url must be https")
        return value


class ConnectorsConfig(_Strict):
    mcp: dict[str, McpConnectorConfig] = Field(default_factory=dict)

    @field_validator("mcp")
    @classmethod
    def _names(cls, value: dict[str, McpConnectorConfig]) -> dict[str, McpConnectorConfig]:
        import re

        for name in value:
            if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", name):
                raise ValueError(f"connector name {name!r}: lowercase letters, digits, _")
        return value


class SkillsConfig(_Strict):
    enabled: bool = True
    # Further folders of skills installed by the operator (absolute paths).
    extra_dirs: list[str] = Field(default_factory=list)


class ImproveConfig(_Strict):
    """Improvement requests filed as GitHub issues (ADR 0013). Off until configured."""

    enabled: bool = False
    repo: str | None = None  # "owner/name"
    label: str = "mimir-request"
    max_per_day: int = Field(default=10, ge=1, le=50)
    # Extra words to remove from requests before they leave the machine (e.g. people's
    # names). Kept in this local file only.
    redact_terms: list[str] = Field(default_factory=list)

    @field_validator("repo")
    @classmethod
    def _repo(cls, value: str | None) -> str | None:
        import re

        if value is not None and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value):
            raise ValueError("improve.repo must look like owner/name")
        return value


class MimirConfig(_Strict):
    service: ServiceConfig = Field(default_factory=ServiceConfig)
    language: LanguageConfig = Field(default_factory=LanguageConfig)
    user: UserConfig = Field(default_factory=UserConfig)
    network: NetworkConfig = Field(default_factory=NetworkConfig)
    models: ModelsConfig = Field(default_factory=ModelsConfig)
    runtime: RuntimeConfig = Field(default_factory=RuntimeConfig)
    connectors: ConnectorsConfig = Field(default_factory=ConnectorsConfig)
    skills: SkillsConfig = Field(default_factory=SkillsConfig)
    improve: ImproveConfig = Field(default_factory=ImproveConfig)


def load(path: Path | None = None) -> MimirConfig:
    """Load config from disk; a missing file means defaults."""
    target = path or paths.config_path()
    if not target.exists():
        return MimirConfig()
    with target.open("rb") as fh:
        return MimirConfig.model_validate(tomllib.load(fh))


DEFAULT_TOML = """\
# Mimir configuration. This file is local to this machine and is never committed.

[service]
host = "127.0.0.1"
port = 8765

[language]
default = "en"   # "en" or "fr"

[user]
timezone = "UTC"   # IANA name, used by agent schedules

[network]
# Exact hostnames only. Add a host here only when you switch on a connector that needs it.
extra_hosts = []
local_ports = [11434, 8080]

[models]
runtime = "ollama"            # or "llamacpp"
base_url = "http://127.0.0.1:11434/v1"

[models.roles]
agent = "qwen3:32b"
fast = "qwen3:14b"
classifier = "qwen3:4b"
embed = "bge-m3"

[runtime]
max_steps = 12
trust_threshold = 3

# Improvement requests to the developers (ADR 0013). Also add "api.github.com" to
# [network] extra_hosts, then run `mimir github-token`.
# [improve]
# enabled = true
# repo = "owner/name"
# redact_terms = []   # names to remove from requests, e.g. colleagues and clients

# Plaud (ADR 0011). Fill in the MCP server URL from Plaud's MCP documentation, add the
# server and sign-in hosts to [network] extra_hosts, then run `mimir connect plaud`.
# [connectors.mcp.plaud]
# url = "https://<plaud-mcp-host>/<path>"
# tier = 0          # read-only: Plaud's MCP cannot record or edit
"""


def write_default(path: Path | None = None) -> Path:
    target = path or paths.config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_text(DEFAULT_TOML, encoding="utf-8")
    return target
