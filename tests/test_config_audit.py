from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from mimir import config, i18n
from mimir.memory.db import Database
from mimir.platform.credentials import MemoryStore, get_or_create_api_token
from mimir.runtime.audit import AuditLog


def test_default_config_file_round_trips(tmp_path: Path) -> None:
    path = config.write_default(tmp_path / "config.toml")
    loaded = config.load(path)
    assert loaded.service.host == "127.0.0.1"
    assert "graph.microsoft.com" in loaded.network.all_hosts()


def test_service_must_bind_loopback() -> None:
    with pytest.raises(ValueError):
        config.MimirConfig.model_validate({"service": {"host": "0.0.0.0"}})  # noqa: S104


def test_model_runtime_must_be_loopback() -> None:
    with pytest.raises(ValueError):
        config.MimirConfig.model_validate({"models": {"base_url": "https://api.example.com/v1"}})


def test_unknown_config_keys_rejected() -> None:
    with pytest.raises(ValueError):
        config.MimirConfig.model_validate({"telemetry": {"enabled": True}})


def test_only_english_or_french() -> None:
    with pytest.raises(ValueError):
        config.MimirConfig.model_validate({"language": {"default": "es"}})


def test_audit_is_append_only() -> None:
    db = Database(":memory:")
    log = AuditLog(db)
    log.record("user", "test", "ok", target="x")
    with pytest.raises(sqlite3.DatabaseError):
        db.execute("UPDATE audit_log SET outcome = 'changed'")
    with pytest.raises(sqlite3.DatabaseError):
        db.execute("DELETE FROM audit_log")


def test_audit_chain_detects_tampering(tmp_path: Path) -> None:
    db = Database(tmp_path / "m.db")
    log = AuditLog(db)
    for i in range(5):
        log.record("system", "step", "ok", detail={"i": i})
    assert log.verify() == (True, None)
    db.execute("DROP TRIGGER audit_no_update")  # an attacker with file access
    db.execute("UPDATE audit_log SET outcome = 'forged' WHERE seq = 3")
    assert log.verify() == (False, 3)


def test_audit_refuses_content_fields() -> None:
    log = AuditLog(Database(":memory:"))
    with pytest.raises(ValueError):
        log.record("agent:x", "tool.call", "ok", detail={"body": "secret email text"})


def test_api_token_created_once() -> None:
    store = MemoryStore()
    first = get_or_create_api_token(store)
    assert len(first) >= 32
    assert get_or_create_api_token(store) == first


@pytest.mark.parametrize(("text", "lang"), [
    ("Can you send the report to the finance team tomorrow?", "en"),
    ("Peux-tu envoyer le rapport à l'équipe finance demain ?", "fr"),
    ("Quelles sont mes réunions aujourd'hui", "fr"),
    ("What meetings do I have today", "en"),
])
def test_language_detection(text: str, lang: str) -> None:
    assert i18n.detect(text) == lang


def test_every_message_has_both_languages() -> None:
    for key, entry in i18n.MESSAGES.items():
        assert set(entry) == {"en", "fr"}, key
