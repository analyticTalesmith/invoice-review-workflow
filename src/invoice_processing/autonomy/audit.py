"""Append-only, hash-chained audit log in SQLite. It holds identifiers, never action content."""

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .canonical import canonical_json

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    event TEXT NOT NULL,
    request_id TEXT,
    tool TEXT,
    tier INTEGER,
    action_digest TEXT,
    actor_id TEXT,
    detail TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS audit_events_execute_once
    ON audit_events (request_id) WHERE event = 'executed';
CREATE TRIGGER IF NOT EXISTS audit_events_no_update BEFORE UPDATE ON audit_events
    BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_events_no_delete BEFORE DELETE ON audit_events
    BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
"""

_GENESIS = "0" * 64


@dataclass(frozen=True)
class AuditEvent:
    seq: int
    at: datetime
    event: str
    request_id: str | None = None
    tool: str | None = None
    tier: int | None = None
    action_digest: str | None = None
    actor_id: str | None = None
    detail: Mapping[str, Any] = field(default_factory=dict[str, Any])


class AuditLog:
    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.executescript(_SCHEMA)

    def append(
        self,
        event: str,
        at: datetime,
        *,
        request_id: str | None = None,
        tool: str | None = None,
        tier: int | None = None,
        action_digest: str | None = None,
        actor_id: str | None = None,
        detail: Mapping[str, Any] | None = None,
    ) -> bool:
        """Append one event. Returns False if it would record a second execution."""
        row = {
            "at": at.isoformat(),
            "event": event,
            "request_id": request_id,
            "tool": tool,
            "tier": tier,
            "action_digest": action_digest,
            "actor_id": actor_id,
            "detail": canonical_json(dict(detail or {})),
        }
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                last = connection.execute(
                    "SELECT hash FROM audit_events ORDER BY seq DESC LIMIT 1"
                ).fetchone()
                prev_hash = last[0] if last else _GENESIS
                connection.execute(
                    "INSERT INTO audit_events (at, event, request_id, tool, tier, action_digest,"
                    " actor_id, detail, prev_hash, hash) VALUES (:at, :event, :request_id, :tool,"
                    " :tier, :action_digest, :actor_id, :detail, :prev_hash, :hash)",
                    row | {"prev_hash": prev_hash, "hash": _chain(prev_hash, row)},
                )
            except sqlite3.IntegrityError:
                connection.execute("ROLLBACK")
                return False
            connection.execute("COMMIT")
        return True

    def events(self) -> list[AuditEvent]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT seq, at, event, request_id, tool, tier, action_digest, actor_id, detail"
                " FROM audit_events ORDER BY seq"
            ).fetchall()
        return [
            AuditEvent(
                seq, datetime.fromisoformat(at), event, request_id, tool, tier, digest, actor,
                json.loads(detail),
            )
            for seq, at, event, request_id, tool, tier, digest, actor, detail in rows
        ]

    def verify(self) -> bool:
        """Check the hash chain, so edits made by bypassing the triggers are detected."""
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT at, event, request_id, tool, tier, action_digest, actor_id, detail,"
                " prev_hash, hash FROM audit_events ORDER BY seq"
            ).fetchall()
        expected_prev = _GENESIS
        keys = ("at", "event", "request_id", "tool", "tier", "action_digest", "actor_id", "detail")
        for *values, prev_hash, stored_hash in rows:
            row: dict[str, Any] = dict(zip(keys, values, strict=True))
            if prev_hash != expected_prev or _chain(prev_hash, row) != stored_hash:
                return False
            expected_prev = stored_hash
        return True

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, isolation_level=None, timeout=10)


def _chain(prev_hash: str, row: Mapping[str, Any]) -> str:
    payload = canonical_json(dict(row))
    return hashlib.sha256(f"{prev_hash}\n{payload}".encode()).hexdigest()
