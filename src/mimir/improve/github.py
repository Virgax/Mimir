"""Minimal GitHub Issues client, through the allowlist (api.github.com must be listed).

The token is a fine-grained personal access token limited to one repository with
Issues read/write and nothing else. It lives in the OS credential store.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

API = "https://api.github.com"
TOKEN_NAME = "github:improve-token"  # noqa: S105 - key name, not a secret


class GitHubError(RuntimeError):
    pass


@dataclass(frozen=True)
class IssueState:
    number: int
    url: str
    state: str  # open | closed
    labels: tuple[str, ...]
    milestone: str | None
    state_reason: str | None


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "mimir-local-assistant"}


def _state(data: dict[str, Any]) -> IssueState:
    milestone = data.get("milestone") or {}
    return IssueState(
        number=int(data["number"]), url=str(data["html_url"]), state=str(data["state"]),
        labels=tuple(str(lbl["name"]) for lbl in data.get("labels") or []),
        milestone=milestone.get("title") if isinstance(milestone, dict) else None,
        state_reason=data.get("state_reason"))


async def create_issue(client: httpx.AsyncClient, token: str, repo: str, title: str,
                       body: str, labels: list[str]) -> IssueState:
    resp = await client.post(f"{API}/repos/{repo}/issues", headers=_headers(token),
                             json={"title": title, "body": body, "labels": labels})
    if resp.status_code in (401, 403):
        raise GitHubError("GitHub refused the token (check it allows Issues on this repo)")
    if resp.status_code >= 400:
        raise GitHubError(f"GitHub returned {resp.status_code}: {resp.text[:200]}")
    return _state(resp.json())


async def get_issue(client: httpx.AsyncClient, token: str, repo: str, number: int
                    ) -> IssueState:
    resp = await client.get(f"{API}/repos/{repo}/issues/{number}", headers=_headers(token))
    if resp.status_code >= 400:
        raise GitHubError(f"GitHub returned {resp.status_code} for issue {number}")
    return _state(resp.json())


def status_of(issue: IssueState) -> tuple[str, str | None]:
    """Map an issue to (status, released_in).

    Developer conventions (docs/self-improvement.md): label `in-progress` while being built;
    label `released` (and optionally a milestone named after the version) when shipped.
    """
    labels = {lbl.lower() for lbl in issue.labels}
    if "released" in labels:
        return "released", issue.milestone
    if issue.state == "closed":
        return "closed", None
    if "in-progress" in labels:
        return "in_progress", None
    return "sent", None
