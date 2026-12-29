"""The approval-inbox port (ADR 0006) and a local SQLite reference adapter."""

import os
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

Verdict = Literal["approve", "reject"]


@dataclass(frozen=True)
class ActorIdentity:
    """A reviewer identity as the host vouches for it. Only the inbox adapter creates these."""

    actor_id: str | None
    authenticated: bool


@dataclass(frozen=True)
class ReviewItem:
    """What a reviewer sees. The summary is written by project code, not by the model."""

    request_id: str
    tool: str
    tier: int
    action_digest: str
    required_approvals: int
    summary: str


@dataclass(frozen=True)
class ReviewDecision:
    request_id: str
    action_digest: str
    actor: ActorIdentity
    verdict: Verdict
    decided_at: datetime | None = None


class ApprovalInbox(Protocol):
    """A project's human review channel.

    ``supports_distinct_identities`` is True only if the host authenticates separate people, so
    two decisions with different actor IDs really come from two humans.
    """

    @property
    def supports_distinct_identities(self) -> bool: ...

    def submit(self, item: ReviewItem) -> None: ...

    def decisions(self, request_id: str) -> Sequence[ReviewDecision]: ...


_SCHEMA = """
CREATE TABLE IF NOT EXISTS review_items (
    request_id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    tier INTEGER NOT NULL,
    action_digest TEXT NOT NULL,
    required_approvals INTEGER NOT NULL,
    summary TEXT NOT NULL,
    submitted_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL REFERENCES review_items (request_id),
    action_digest TEXT NOT NULL,
    actor_id TEXT,
    authenticated INTEGER NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('approve', 'reject')),
    decided_at TEXT NOT NULL
);
"""


class SqliteInbox:
    """Local reference inbox for one reviewer at a time.

    The reviewer is whoever the ``identity`` callable reports, by default the OS account running
    the CLI. It cannot tell two people apart on a shared account, so it never satisfies Tier 4.
    """

    supports_distinct_identities = False

    def __init__(self, path: Path, identity: Callable[[], ActorIdentity]) -> None:
        self._path = path
        self._identity = identity
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.executescript(_SCHEMA)

    def submit(self, item: ReviewItem) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "INSERT INTO review_items VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    item.request_id, item.tool, item.tier, item.action_digest,
                    item.required_approvals, item.summary, datetime.now(UTC).isoformat(),
                ),
            )

    def decisions(self, request_id: str) -> Sequence[ReviewDecision]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT action_digest, actor_id, authenticated, verdict, decided_at"
                " FROM review_decisions WHERE request_id = ? ORDER BY id",
                (request_id,),
            ).fetchall()
        return [
            ReviewDecision(
                request_id, digest, ActorIdentity(actor, bool(authenticated)), verdict,
                datetime.fromisoformat(decided_at),
            )
            for digest, actor, authenticated, verdict, decided_at in rows
        ]

    def pending(self) -> list[ReviewItem]:
        """Items nobody has decided yet, oldest first."""
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT request_id, tool, tier, action_digest, required_approvals, summary"
                " FROM review_items WHERE request_id NOT IN"
                " (SELECT request_id FROM review_decisions) ORDER BY submitted_at"
            ).fetchall()
        return [ReviewItem(*row) for row in rows]

    def approve(self, request_id: str) -> None:
        self._decide(request_id, "approve")

    def reject(self, request_id: str) -> None:
        self._decide(request_id, "reject")

    def _decide(self, request_id: str, verdict: Verdict) -> None:
        actor = self._identity()
        with closing(self._connect()) as connection, connection:
            row = connection.execute(
                "SELECT action_digest FROM review_items WHERE request_id = ?", (request_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"no review item {request_id}")
            connection.execute(
                "INSERT INTO review_decisions (request_id, action_digest, actor_id,"
                " authenticated, verdict, decided_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    request_id, row[0], actor.actor_id, int(actor.authenticated), verdict,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, timeout=10)


def os_account_identity() -> ActorIdentity:
    """The OS account running this process, read from the OS rather than environment variables."""
    if os.name == "nt":
        import ctypes

        size = ctypes.c_ulong(257)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not ctypes.windll.advapi32.GetUserNameW(buffer, ctypes.byref(size)):  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
            return ActorIdentity(None, False)
        return ActorIdentity(buffer.value, True)
    import pwd  # pyright: ignore[reportMissingModuleSource]

    return ActorIdentity(pwd.getpwuid(os.getuid()).pw_name, True)  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
