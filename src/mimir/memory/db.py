"""SQLite database: one file, WAL mode, numbered migrations.

Phase 0 creates only the tables the runtime needs (agents, runs, approvals, trust, audit).
The memory tables (items, chunks, people, projects, commitments, facts) are proposed in
docs/memory-schema.md and are added in phase 1 once the schema is confirmed.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

MIGRATIONS: list[str] = [
    # 1: audit log, append-only with a hash chain.
    """
    CREATE TABLE audit_log (
        seq         INTEGER PRIMARY KEY AUTOINCREMENT,
        ts          TEXT NOT NULL,
        actor       TEXT NOT NULL,          -- 'user', 'orchestrator', 'agent:<id>', 'system'
        action      TEXT NOT NULL,          -- e.g. 'tool.call', 'approval.granted'
        tier        INTEGER,
        target      TEXT,                   -- ids only, never content bodies
        outcome     TEXT NOT NULL,
        detail      TEXT NOT NULL DEFAULT '{}',  -- JSON metadata, no message bodies
        prev_hash   TEXT NOT NULL,
        hash        TEXT NOT NULL
    );
    CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log
        BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
    CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log
        BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
    """,
    # 2: agent definitions and their runs.
    """
    CREATE TABLE agents (
        id          TEXT PRIMARY KEY,
        definition  TEXT NOT NULL,          -- JSON, validated by AgentDefinition
        builtin     INTEGER NOT NULL DEFAULT 0,
        enabled     INTEGER NOT NULL DEFAULT 1,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    );
    CREATE TABLE runs (
        id            TEXT PRIMARY KEY,
        agent_id      TEXT NOT NULL,
        parent_run_id TEXT,
        conversation_id TEXT,
        trigger       TEXT NOT NULL,        -- 'user', 'schedule', 'orchestrator'
        status        TEXT NOT NULL,        -- running, waiting_approval, done, failed, stopped
        language      TEXT NOT NULL DEFAULT 'en',
        plan          TEXT,                 -- what Mimir announced it would do (JSON)
        result        TEXT,
        stopped_at    TEXT,                 -- where it stopped, if it could not finish
        state         TEXT,                 -- JSON: messages + counters, to resume after approval
        started_at    TEXT NOT NULL,
        finished_at   TEXT
    );
    CREATE INDEX runs_agent ON runs(agent_id, started_at);
    CREATE TABLE conversations (
        id          TEXT PRIMARY KEY,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    );
    CREATE TABLE messages (
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        seq         INTEGER NOT NULL,
        role        TEXT NOT NULL,          -- 'user' or 'assistant'
        content     TEXT NOT NULL,
        run_id      TEXT,
        ts          TEXT NOT NULL,
        PRIMARY KEY (conversation_id, seq)
    );
    """,
    # 3: approvals and trust.
    """
    CREATE TABLE approvals (
        id          TEXT PRIMARY KEY,
        run_id      TEXT NOT NULL,
        category    TEXT NOT NULL,
        tier        INTEGER NOT NULL,
        tool        TEXT NOT NULL,
        payload     TEXT NOT NULL,          -- exact JSON the tool will receive
        warnings    TEXT NOT NULL DEFAULT '[]',
        status      TEXT NOT NULL,          -- pending, approved, denied, expired
        created_at  TEXT NOT NULL,
        decided_at  TEXT
    );
    CREATE INDEX approvals_status ON approvals(status, created_at);
    CREATE TABLE trust (
        category        TEXT PRIMARY KEY,
        approved_count  INTEGER NOT NULL DEFAULT 0,
        trusted         INTEGER NOT NULL DEFAULT 0,
        asked_at        TEXT,               -- when Mimir last asked to trust this category
        declined_at     TEXT,               -- when the user said "keep asking"
        updated_at      TEXT NOT NULL
    );
    """,
    # 4: improvement requests filed to GitHub (ADR 0013).
    """
    CREATE TABLE improvement_requests (
        id            TEXT PRIMARY KEY,
        title         TEXT NOT NULL,
        issue_number  INTEGER,
        issue_url     TEXT,
        status        TEXT NOT NULL,        -- sent, in_progress, released, closed
        released_in   TEXT,
        seen          INTEGER NOT NULL DEFAULT 1,  -- 0: status changed, not yet seen
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL
    );
    """,
]


class Database:
    """A thread-safe wrapper around one SQLite connection."""

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA busy_timeout = 5000")
            if self.path != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL")
                self._conn.execute("PRAGMA synchronous = NORMAL")
        self.migrate()

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    def execute(self, sql: str, params: tuple[object, ...] | dict[str, object] = ()
                ) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    def query(self, sql: str, params: tuple[object, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, params).fetchall())

    def one(self, sql: str, params: tuple[object, ...] = ()) -> sqlite3.Row | None:
        with self._lock:
            row: sqlite3.Row | None = self._conn.execute(sql, params).fetchone()
            return row

    def transaction(self) -> _Transaction:
        return _Transaction(self)

    def migrate(self) -> int:
        with self._lock:
            version = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
            for index, script in enumerate(MIGRATIONS[version:], start=version + 1):
                self._conn.executescript(
                    f"BEGIN;\n{script}\nPRAGMA user_version = {index};\nCOMMIT;")
            return len(MIGRATIONS)

    def schema_version(self) -> int:
        return int(self.one("PRAGMA user_version")[0])  # type: ignore[index]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class _Transaction:
    def __init__(self, db: Database) -> None:
        self._db = db

    def __enter__(self) -> Database:
        self._db.lock.acquire()
        self._db.execute("BEGIN IMMEDIATE")
        return self._db

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        try:
            self._db.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self._db.lock.release()
