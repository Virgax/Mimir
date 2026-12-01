from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from mimir.core import Mimir
from mimir.service.app import create_app

from .conftest import FakeModel

TOKEN = "t" * 43
BASE = "http://127.0.0.1:8765"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(make_mimir: Callable[..., Mimir]) -> Iterator[TestClient]:
    app = create_app(make_mimir(), TOKEN, start_scheduler=False)
    with TestClient(app, base_url=BASE) as c:
        yield c


def test_health_is_public(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"},
                                     {"Authorization": TOKEN}])
def test_api_requires_token(client: TestClient, headers: dict[str, str]) -> None:
    assert client.get("/api/agents", headers=headers).status_code == 401


def test_dns_rebinding_host_is_rejected(client: TestClient) -> None:
    r = client.get("/api/agents", headers={**AUTH, "Host": "attacker.example:8765"})
    assert r.status_code == 421


def test_cross_origin_request_is_rejected(client: TestClient) -> None:
    r = client.post("/api/chat", json={"message": "hi"},
                    headers={**AUTH, "Origin": "https://evil.example"})
    assert r.status_code == 403


def test_security_headers(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_builtin_agents_listed(client: TestClient) -> None:
    ids = {a["id"] for a in client.get("/api/agents", headers=AUTH).json()}
    assert {"mimir", "morning-brief", "inbox-triage", "commitments", "meeting-prep"} <= ids


def test_create_agent_through_chat_needs_confirmation(client: TestClient,
                                                      fake_model: FakeModel) -> None:
    definition = {"id": "invoice-watch", "name": "Invoice watch",
                  "goal": "Summarise supplier invoices every Friday.",
                  "tools": ["system.time"], "max_tier": 0,
                  "schedule": {"cron": "0 9 * * 5"}}
    fake_model.push([("agents.create", definition)], "Your agent is ready.")
    r = client.post("/api/chat", json={"message": "Create an invoice agent for Fridays"},
                    headers=AUTH).json()
    assert r["status"] == "waiting_approval"
    assert [e["type"] for e in r["events"]] == ["plan", "approval"]
    assert "invoice-watch" in r["events"][1]["data"]["summary"]
    assert "invoice-watch" not in {a["id"] for a in client.get("/api/agents", headers=AUTH).json()}

    pending = client.get("/api/approvals", headers=AUTH).json()
    assert len(pending) == 1
    done = client.post(f"/api/approvals/{pending[0]['id']}", json={"approve": True},
                       headers=AUTH).json()
    assert done["status"] == "done"
    agents = {a["id"]: a for a in client.get("/api/agents", headers=AUTH).json()}
    assert agents["invoice-watch"]["schedule"]["cron"] == "0 9 * * 5"


def test_french_conversation(client: TestClient, fake_model: FakeModel) -> None:
    fake_model.push("Bonjour ! Comment puis-je vous aider ?")
    client.post("/api/chat", json={"message": "Bonjour, peux-tu m'aider avec mes réunions ?"},
                headers=AUTH)
    system = fake_model.requests[0]["messages"][0]["content"]
    assert "Réponds toujours en français" in system


def test_trust_endpoint_refuses_destructive(client: TestClient) -> None:
    assert client.post("/api/trust/agents.delete", json={"trusted": True},
                       headers=AUTH).status_code == 400
    assert client.post("/api/trust/agents.manage", json={"trusted": True},
                       headers=AUTH).status_code == 400  # always-confirm category
    assert client.post("/api/trust/no.such", json={"trusted": True},
                       headers=AUTH).status_code == 400


def test_forget_conversation_deletes_messages(make_mimir: Callable[..., Mimir],
                                              fake_model: FakeModel) -> None:
    m = make_mimir()
    with TestClient(create_app(m, TOKEN, start_scheduler=False), base_url=BASE) as c:
        fake_model.push("Noted.")
        conv = c.post("/api/chat", json={"message": "remember my dentist is Tuesday"},
                      headers=AUTH).json()["conversation_id"]
        assert m.db.query("SELECT 1 FROM messages WHERE conversation_id = ?", (conv,))
        assert c.delete(f"/api/conversations/{conv}", headers=AUTH).status_code == 200
        assert m.db.query("SELECT 1 FROM messages WHERE conversation_id = ?", (conv,)) == []
        leftover = m.db.query("SELECT state, result FROM runs WHERE conversation_id = ?", (conv,))
        assert all(r["state"] is None and r["result"] is None for r in leftover)
        audit = c.get("/api/audit", headers=AUTH).json()
        assert audit["chain_ok"] is True
        assert any(e["action"] == "memory.forget" for e in audit["entries"])
        assert not any("dentist" in str(e) for e in audit["entries"])


def test_audit_endpoint_reports_chain(client: TestClient) -> None:
    body = client.get("/api/audit", headers=AUTH).json()
    assert body["chain_ok"] is True
    assert body["entries"][0]["action"] == "service.started"
