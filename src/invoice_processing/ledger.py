"""The ledger: one row per processed page, for the history checks (ADR 0010).

A row keeps the values as read, not as they should be, because a later page is compared
with what the earlier page was read as. The file's SHA-256 is the idempotency key: the
same file is never recorded twice.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    file_sha256 TEXT NOT NULL UNIQUE,
    invoice_id TEXT NOT NULL,
    vendor_name TEXT,
    invoice_number TEXT,
    issue_date TEXT,
    total_cents INTEGER,
    line_amounts TEXT NOT NULL,
    verdict TEXT NOT NULL,
    received_date TEXT,
    returned TEXT
)
"""


@dataclass(frozen=True)
class LedgerEntry:
    invoice_id: str
    vendor_name: str | None
    invoice_number: str | None
    issue_date: str | None
    total_cents: int | None
    line_amounts: tuple[int, ...]  # sorted, so two readings of one page compare equal
    verdict: str
    received_date: str | None = None  # when the page arrived: known, never misread
    returned: str | None = None  # why the reviewer returned it to the vendor (ADR 0015)

    @classmethod
    def from_record(
        cls,
        invoice_id: str,
        fields: Mapping[str, Any],
        verdict: str,
        received_date: str | None = None,
    ) -> LedgerEntry:
        return cls(
            invoice_id,
            fields["vendor_name"],
            fields["invoice_number"],
            fields["issue_date"],
            fields["total_cents"],
            tuple(sorted(line["amount_cents"] for line in fields["line_items"])),
            verdict,
            received_date,
        )


class Ledger:
    """A SQLite history of processed pages."""

    def __init__(self, path: Path | str) -> None:
        self._db = sqlite3.connect(path)
        self._db.execute(_SCHEMA)
        columns = {row[1] for row in self._db.execute("PRAGMA table_info(invoices)")}
        if "returned" not in columns:  # a ledger from before returns (ADR 0015)
            with self._db:
                self._db.execute("ALTER TABLE invoices ADD COLUMN returned TEXT")

    def seen(self, file_sha256: str) -> str | None:
        """The invoice id recorded for this file, if it was processed before."""
        row = self._db.execute(
            "SELECT invoice_id FROM invoices WHERE file_sha256 = ?", (file_sha256,)
        ).fetchone()
        return None if row is None else str(row[0])

    def record(self, entry: LedgerEntry, file_sha256: str) -> None:
        """Add a processed page; the same file twice raises ``sqlite3.IntegrityError``."""
        with self._db:
            self._db.execute(
                "INSERT INTO invoices (file_sha256, invoice_id, vendor_name, invoice_number,"
                " issue_date, total_cents, line_amounts, verdict, received_date)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    file_sha256,
                    entry.invoice_id,
                    entry.vendor_name,
                    entry.invoice_number,
                    entry.issue_date,
                    entry.total_cents,
                    json.dumps(entry.line_amounts),
                    entry.verdict,
                    entry.received_date,
                ),
            )

    def revise(self, entry: LedgerEntry, file_sha256: str) -> None:
        """Replace a recorded page's values, after a reviewer corrected its reading."""
        with self._db:
            self._db.execute(
                "UPDATE invoices SET invoice_id = ?, vendor_name = ?, invoice_number = ?,"
                " issue_date = ?, total_cents = ?, line_amounts = ?, verdict = ?,"
                " received_date = ? WHERE file_sha256 = ?",
                (
                    entry.invoice_id,
                    entry.vendor_name,
                    entry.invoice_number,
                    entry.issue_date,
                    entry.total_cents,
                    json.dumps(entry.line_amounts),
                    entry.verdict,
                    entry.received_date,
                    file_sha256,
                ),
            )

    def mark_returned(self, file_sha256: str, reason: str) -> None:
        """Mark a page as returned to the vendor: disputed and never paid (ADR 0015)."""
        with self._db:
            self._db.execute(
                "UPDATE invoices SET returned = ? WHERE file_sha256 = ?", (reason, file_sha256)
            )

    def entries(self) -> tuple[LedgerEntry, ...]:
        """Every row, in the order the pages were processed."""
        rows = self._db.execute(
            "SELECT invoice_id, vendor_name, invoice_number, issue_date, total_cents,"
            " line_amounts, verdict, received_date, returned FROM invoices ORDER BY seq"
        ).fetchall()
        return tuple(
            LedgerEntry(
                invoice_id,
                vendor,
                number,
                issue,
                total,
                tuple(json.loads(amounts)),
                verdict,
                received,
                returned,
            )
            for (
                invoice_id,
                vendor,
                number,
                issue,
                total,
                amounts,
                verdict,
                received,
                returned,
            ) in rows
        )
