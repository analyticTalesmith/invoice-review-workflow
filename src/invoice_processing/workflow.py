"""The review workflow (ADR 0012): one LangGraph run per page, durable across restarts.

read → check ─┬─────────────→ route ─┬─ allowed ─────────────→ apply
              └→ recover → check ┘    ├─ pending → await_review ┬→ apply
                                      │                         ├→ correct → check → route …
                                      │                         └→ return_to_vendor → end
                                      └─ blocked → end

- **read** asks the page reader (OCR + vision) once per file; the file's SHA-256 is the
  run's thread id, so the same file twice is one run.
- **check** decides accept, flag or review against the ledger (ADR 0010, 0011).
- **recover** runs once, before any review, on a review verdict or an arithmetic-only flag:
  up to three read-only re-reads chosen by fixed rules (ADR 0014). A recovery that makes
  every check pass replaces the reading the checks use; the model's own reading is kept for
  labels. A recovered page never takes the auto-approval route.
- **route** picks the payment tool (``payment_tool``) and asks the S1 policy gate. Tiers come
  from ``config/autonomy.json``, never from the reading. A Tier 2 auto-approval runs without
  review only after it has earned autonomy and the reviewer has consented; until then it waits
  like the rest.
  A clean page (``auto_approve_clean``) waits in its own list, which the reviewer approves
  as a batch; every other page waits in the review queue (ADR 0016).
- **await_review** interrupts until the reviewer decides or corrects. A correction becomes a
  label, the reviewer rejects the uncorrected action, and the page is checked again, so the
  reviewer approves exactly the action they last saw.
- **apply** executes the approved action through the gate: it sets a status. No payment is
  ever made.
- **return_to_vendor** (ADR 0015): the reviewer found an error in the invoice itself. The
  payment request is rejected, the return and its reason are recorded through the gate, and
  the ledger marks the invoice as returned, so a reissue is linked to it, not flagged.

Seeding (ADR 0016): ``plant`` puts a known-bad page in the clean list as a gate-seeded
request. It never enters the ledger, and the gate never executes it: approving it is a miss,
rejecting or returning it is a catch.

A run can stop partway: a reader fails, a decision's result cannot be saved, or the process
dies. It then shows in the ``stuck`` backlog list, and ``resume`` carries on from its last
checkpoint; ``resume_stopped`` does so for every such run, at each start and intake (ADR 0022).
What the reviewer asked for is saved before it is acted on, so it is finished as asked. The
gate grants each payment action once. If saving its result then fails, ``resume`` saves the
result the gate already granted; it asks for nothing new. Whoever works on an invoice claims it
first, so two processes never work on one at once.

``held`` and ``blocked`` invoices stay listed, and ``reopen`` checks and routes them again.

LangGraph runs in the Linux container (ADR 0013). Text sent to the review inbox is scrubbed
of card and bank numbers first.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import unicodedata
from collections.abc import Callable, Collection, Generator, Mapping, Sequence
from contextlib import closing, contextmanager, suppress
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph  # pyright: ignore[reportMissingTypeStubs]
from langgraph.types import Command, interrupt

from invoice_processing.autonomy import (
    ActionBlocked,
    ActorIdentity,
    AuditLog,
    GateMetrics,
    PolicyConfig,
    PolicyGate,
    SqliteInbox,
    load_or_create_digest_key,
)
from invoice_processing.checks import CheckContext, is_known_vendor, vendor_key
from invoice_processing.extraction import OcrLine
from invoice_processing.ledger import Ledger
from invoice_processing.reconcile import reconcile
from invoice_processing.recovery import RegionReader, changed_values, eligible, recover
from invoice_processing.redact import scrub
from invoice_processing.vendors import Vendor, parse_vendors, save_vendors, vendor_changes
from invoice_processing.verdict import decide, ledger_entry
from invoice_processing.vision import VisionFields, dollars_to_cents

Status = Literal[
    "received",  # being read, or stopped before it was routed
    "allowed",  # the gate let it run without review, and it has not finished
    "awaiting_review",
    "approved_for_payment",
    "held",
    "returned_to_vendor",
    "seeded",  # a planted known-bad page, once decided; its reason is "caught" or "missed"
    "blocked",
    "already_received",
    "failed",  # an intake result only: this page's run stopped with an error
]

DUPLICATE_DETAILS = frozenset(
    {"duplicate_copy", "returned_copy", "duplicate_invoice_number", "double_billing"}
)
RETURN_REASON_LIMIT = 500
RETURN_NOT_RECORDED = "return_not_recorded"  # why an invoice meant for its vendor is held
AUDIT_LOG = Path("audit") / "audit.sqlite"  # inside the working folder
VENDORS = Path("vendors.json")  # inside the working folder, once changed in the app
CLAIMS = Path("claims")  # inside the working folder: one lock file per invoice being worked on
CLAIM_WAIT_SECONDS = 5.0
# A page that kills the process must not kill it at every start: after this many kills in a
# row, only a person's "Try again" runs it.
AUTOMATIC_TRIES = 3

# A reviewer can correct the key fields, and the lines (below). Each maps to the reading's
# attribute. Amounts are corrected in cents.
CORRECTABLE = {
    "vendor_name": "vendor_name",
    "vendor_tax_id": "vendor_tax_id",
    "invoice_number": "invoice_number",
    "issue_date": "issue_date",
    "due_date": "due_date",
    "subtotal_cents": "subtotal",
    "total_cents": "total",
}

# Each line of the item table is corrected one value at a time, by its position:
# "line_items.0.qty" is the first line's quantity.
LINE_CORRECTABLE = {
    "qty": "qty",
    "unit_price_cents": "unit_price",
    "amount_cents": "amount",
    "tax_category": "tax_category",
}
TAX_CATEGORIES = ("standard", "reduced", "exempt")
_LINE_FIELD = re.compile(r"line_items\.(\d+)\.(\w+)")


class NotAwaitingReview(ValueError):
    """The invoice was already decided, or never reached review."""


class NotInCleanList(ValueError):
    """The invoice is not in the clean list (it was taken out, or never clean)."""


class StaleRequest(ValueError):
    """The reviewer acted on a request that is no longer the invoice's current one."""


class StaleVendors(ValueError):
    """The vendor list changed after the reviewer opened it."""


class RunStopped(RuntimeError):
    """An invoice's run stopped with an error, its ``__cause__``. ``resume`` carries on."""

    def __init__(self, invoice_id: str) -> None:
        super().__init__(f"{invoice_id} stopped partway")
        self.invoice_id = invoice_id


class CannotResume(ValueError):
    """The invoice did not stop partway, or an intake may still be reading it."""


class InvoiceBusy(NotAwaitingReview):
    """Another process is working on the invoice right now."""


class CannotReopen(ValueError):
    """Only a held or blocked invoice can be put back."""


class PageChanged(RuntimeError):
    """The file at a page's path is no longer the one that arrived."""


class PageReader(Protocol):
    def read(self, path: Path) -> tuple[VisionFields, list[OcrLine]]: ...


@dataclass(frozen=True)
class WorkflowSettings:
    """Project thresholds. Tiers and reviewers live in the trusted policy file instead."""

    known_vendors: frozenset[str]
    cadences: Mapping[str, str] = field(default_factory=dict[str, str])
    # Defaults for tests; the server reads both from config/limits.json (ADR 0017).
    large_payment_cents: int = 1_000_000  # $10,000: approve_large_payment
    auto_approve_limit_cents: int = 100_000  # $1,000: the most auto_approve_clean may cover


@dataclass(frozen=True)
class InvoiceStatus:
    invoice_id: str
    status: Status
    verdict: str | None = None
    tool: str | None = None
    request_id: str | None = None
    reason: str | None = None
    failures: list[str] = field(default_factory=list[str])
    related: dict[str, str] = field(default_factory=dict[str, str])
    # Possible history failures, on a value OCR did not confirm: detail -> earlier invoice.
    suspected: dict[str, str] = field(default_factory=dict[str, str])
    confidence: float | None = None
    vendor_name: str | None = None
    invoice_number: str | None = None
    total_cents: int | None = None


@dataclass(frozen=True)
class UnreadFile:
    """Something in an intake folder that has not become an invoice."""

    folder: str
    name: str
    reason: str  # "waiting", "not_a_page", "subfolder", or the type of the error


def vendor_settings(vendors: Sequence[Vendor]) -> dict[str, Any]:
    """The vendor list as ``WorkflowSettings`` holds it."""
    return {
        "known_vendors": frozenset(vendor.name for vendor in vendors),
        "cadences": {vendor_key(v.name): v.billing for v in vendors if v.billing is not None},
    }


def payment_tool(facts: Mapping[str, Any], settings: WorkflowSettings) -> str:
    """The gated tool for paying this invoice, by its riskiest fact.

    ``facts``: verdict, failures, suspected, disagreements, total_cents, vendor_known. A
    suspected duplicate needs the same override as a certain one. Confidence is not a fact
    here: an accepted invoice has every key field confirmed, so it never varies (ADR 0019).
    """
    failures = set(facts["failures"]) | set(facts.get("suspected", ()))
    total = facts["total_cents"]
    if failures & DUPLICATE_DETAILS:
        return "override_duplicate_flag"
    if total is not None and total >= settings.large_payment_cents:
        return "approve_large_payment"
    if any(failure.startswith("recurring_") for failure in failures):
        return "resolve_history_flag"
    if (
        facts["verdict"] == "accept"
        and facts["vendor_known"]
        and total is not None
        and total <= settings.auto_approve_limit_cents
        and not facts["disagreements"]
    ):
        return "auto_approve_clean"
    return "approve_for_payment"


class InvoiceState(TypedDict):
    """The run's state. Each node returns only the keys it sets; the graph's order
    guarantees a key exists before a node reads it."""

    invoice_id: str
    path: str
    file_sha256: str
    received_date: str
    reading: dict[str, Any]
    lines: list[dict[str, Any]]
    corrections: dict[str, Any]
    pending_corrections: dict[str, Any]
    decision: dict[str, Any]
    tool: str
    arguments: dict[str, Any]
    request_id: str
    status: str
    reason: str | None
    recovery: dict[str, Any]  # what the recovery step tried, and whether it resolved the page
    recovered: dict[str, Any]  # the recovered reading and OCR lines, when it did
    returned: dict[str, Any]  # the reason and the gate record, once returned to the vendor
    seeded: bool  # a planted known-bad page (ADR 0016); set only by ``plant``


_SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL UNIQUE,
    file_sha256 TEXT NOT NULL UNIQUE,
    received_date TEXT NOT NULL,
    status TEXT NOT NULL,
    verdict TEXT,
    tool TEXT,
    request_id TEXT,
    reason TEXT,
    decision TEXT,
    lane TEXT,
    seeded INTEGER NOT NULL DEFAULT 0,
    path TEXT,
    intent TEXT,
    automatic_tries INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS unread_files (
    folder TEXT NOT NULL,
    name TEXT NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY (folder, name)
);
CREATE TABLE IF NOT EXISTS labels (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL REFERENCES invoices (invoice_id),
    field TEXT NOT NULL,
    read_value TEXT NOT NULL,
    corrected_value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vendor_changes (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    vendor TEXT NOT NULL,
    change TEXT NOT NULL
);
"""


class _Store:
    """The workbench's own state: each invoice's status, and the reviewer's labels."""

    def __init__(self, path: Path) -> None:
        self._path = path
        with closing(self._connect()) as connection, connection:
            connection.executescript(_SCHEMA)
            # Two processes may open an old workbench at once (the server and ``plant``):
            # take the write lock before looking, so only one of them upgrades it.
            connection.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in connection.execute("PRAGMA table_info(invoices)")}
            if "lane" not in columns:  # a workbench from before ADR 0016
                connection.execute("ALTER TABLE invoices ADD COLUMN lane TEXT")
                connection.execute(
                    "ALTER TABLE invoices ADD COLUMN seeded INTEGER NOT NULL DEFAULT 0"
                )
                connection.execute(
                    "UPDATE invoices SET lane = CASE tool WHEN 'auto_approve_clean'"
                    " THEN 'clean' ELSE 'review' END"
                )
            if "intent" not in columns:  # a workbench from before ADR 0022
                for column in (
                    "path TEXT", "intent TEXT", "automatic_tries INTEGER NOT NULL DEFAULT 0"
                ):  # fmt: skip
                    connection.execute(f"ALTER TABLE invoices ADD COLUMN {column}")

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, timeout=10)

    def add(
        self, invoice_id: str, file_sha256: str, received_date: str, *, seeded: bool, path: str
    ) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "INSERT INTO invoices"
                " (invoice_id, file_sha256, received_date, status, seeded, path)"
                " VALUES (?, ?, ?, 'received', ?, ?)",
                (invoice_id, file_sha256, received_date, int(seeded), path),
            )

    def update(self, invoice_id: str, **columns: Any) -> None:
        names = ", ".join(f"{name} = ?" for name in columns)
        with closing(self._connect()) as connection, connection:
            connection.execute(
                f"UPDATE invoices SET {names} WHERE invoice_id = ?",  # noqa: S608 - fixed names
                (*columns.values(), invoice_id),
            )

    def exists(self, invoice_id: str) -> bool:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT 1 FROM invoices WHERE invoice_id = ?", (invoice_id,)
            ).fetchone()
        return row is not None

    def by_sha(self, file_sha256: str) -> str | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT invoice_id FROM invoices WHERE file_sha256 = ?", (file_sha256,)
            ).fetchone()
        return None if row is None else str(row[0])

    def row(self, invoice_id: str) -> dict[str, Any]:
        with closing(self._connect()) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"no invoice {invoice_id}")
        return dict(row)

    def ids(self, status: str, lane: str | None = None) -> list[str]:
        """Invoices with this status, oldest first; with ``lane``, only those in it."""
        query = "SELECT invoice_id FROM invoices WHERE status = ?"
        if lane is not None:
            query += " AND coalesce(lane, 'review') = ?"
        with closing(self._connect()) as connection:
            rows = connection.execute(
                query + " ORDER BY seq", (status,) if lane is None else (status, lane)
            ).fetchall()
        return [str(row[0]) for row in rows]

    def add_label(self, invoice_id: str, name: str, read: Any, corrected: Any) -> None:
        """Record a correction, unless it repeats the field's latest one: a resumed run
        records its corrections again."""
        values = (json.dumps(read), json.dumps(corrected))
        with closing(self._connect()) as connection, connection:
            latest = connection.execute(
                "SELECT read_value, corrected_value FROM labels"
                " WHERE invoice_id = ? AND field = ? ORDER BY seq DESC LIMIT 1",
                (invoice_id, name),
            ).fetchone()
            if latest == values:
                return
            connection.execute(
                "INSERT INTO labels (invoice_id, field, read_value, corrected_value)"
                " VALUES (?, ?, ?, ?)",
                (invoice_id, name, *values),
            )

    def labels(self, invoice_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT field, read_value, corrected_value FROM labels"
                " WHERE invoice_id = ? ORDER BY seq",
                (invoice_id,),
            ).fetchall()
        return [
            {"field": name, "read": json.loads(read), "corrected": json.loads(corrected)}
            for name, read, corrected in rows
        ]

    def set_unread(self, folder: str, files: Mapping[str, str]) -> None:
        """Replace what is known of a folder: each name with why it is unread."""
        with closing(self._connect()) as connection, connection:
            connection.execute("DELETE FROM unread_files WHERE folder = ?", (folder,))
            connection.executemany(
                "INSERT INTO unread_files (folder, name, reason) VALUES (?, ?, ?)",
                [(folder, name, reason) for name, reason in files.items()],
            )

    def update_unread(self, folder: str, name: str, reason: str | None) -> None:
        """Say why a file could not be read; without a reason, it is an invoice now."""
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "DELETE FROM unread_files WHERE folder = ? AND name = ?", (folder, name)
            )
            if reason is not None:
                connection.execute(
                    "INSERT INTO unread_files (folder, name, reason) VALUES (?, ?, ?)",
                    (folder, name, reason),
                )

    def unread(self) -> list[UnreadFile]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT folder, name, reason FROM unread_files ORDER BY folder, name"
            ).fetchall()
        return [UnreadFile(*row) for row in rows]

    def add_vendor_changes(self, reviewer: str, changes: Sequence[tuple[str, str]]) -> None:
        at = datetime.now(UTC).isoformat(timespec="seconds")
        with closing(self._connect()) as connection, connection:
            connection.executemany(
                "INSERT INTO vendor_changes (at, reviewer, vendor, change) VALUES (?, ?, ?, ?)",
                [(at, reviewer, vendor, change) for vendor, change in changes],
            )

    def vendor_changes(self, limit: int) -> list[dict[str, str]]:
        with closing(self._connect()) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                "SELECT at, reviewer, vendor, change FROM vendor_changes ORDER BY seq DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]


# Invoice states before a list, and gate events that settle a request.
_UNROUTED = ("received", "allowed")
_REOPENABLE = ("held", "blocked")
_DECIDED_EVENTS = frozenset({"approved", "rejected", "executed"})

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _line_field(name: str) -> tuple[int, str] | None:
    """The line position and column a correction names, or None when it names no line."""
    match = _LINE_FIELD.fullmatch(name)
    if match is None or match.group(2) not in LINE_CORRECTABLE:
        return None
    return int(match.group(1)), match.group(2)


def validate_corrections(corrections: Mapping[str, Any], line_count: int) -> None:
    """Refuse a correction the checks could not use: amounts are integer cents, text is a
    string or empty, dates are YYYY-MM-DD (an impossible date may be what was printed), a
    quantity is a whole number, and a line must be one of the ``line_count`` that were read."""
    for name, value in corrections.items():
        line = _line_field(name)
        if name not in CORRECTABLE and (line is None or line[0] >= line_count):
            raise ValueError(f"{name} cannot be corrected")
        if name.endswith(("_cents", ".qty")):
            valid = type(value) is int
        elif name.endswith(".tax_category"):
            valid = value in TAX_CATEGORIES
        elif name.endswith("_date"):
            valid = value is None or (isinstance(value, str) and bool(_ISO_DATE.fullmatch(value)))
        else:
            valid = value is None or isinstance(value, str)
        if not valid:
            raise ValueError(f"{name}: {value!r} is not a valid correction")


def _field_value(read: VisionFields, name: str) -> Any:
    line = _line_field(name)
    if line is None:
        value = getattr(read, CORRECTABLE[name])
    else:
        value = getattr(read.line_items[line[0]], LINE_CORRECTABLE[line[1]])
    return dollars_to_cents(value) if name.endswith("_cents") else value


def _apply_corrections(read: VisionFields, corrections: Mapping[str, Any]) -> VisionFields:
    update: dict[str, Any] = {}
    items = list(read.line_items)
    for name, corrected in corrections.items():
        value = corrected / 100 if name.endswith("_cents") else corrected
        line = _line_field(name)
        if line is None:
            update[CORRECTABLE[name]] = value
        else:
            position, column = line
            items[position] = items[position].model_copy(update={LINE_CORRECTABLE[column]: value})
    return read.model_copy(update=update | {"line_items": items})


def _ocr_lines(raw: list[dict[str, Any]]) -> list[OcrLine]:
    return [OcrLine(line["text"], line["page"], tuple(line["bbox"]), line["confidence"])
            for line in raw]  # fmt: skip


def _current(state: Mapping[str, Any]) -> tuple[VisionFields, list[OcrLine]]:
    """The reading and OCR lines the checks use: the recovered ones, if recovery resolved
    the page, else the readers' own."""
    source = state.get("recovered") or state
    return VisionFields.model_validate(source["reading"]), _ocr_lines(source["lines"])


def clean_reason(text: str) -> str:
    """A return reason fit to keep: control characters removed, whitespace collapsed, capped,
    and card and bank numbers scrubbed. An empty reason raises ``ValueError``."""
    printable = "".join(" " if unicodedata.category(c).startswith("C") else c for c in text)
    reason = " ".join(printable.split())[:RETURN_REASON_LIMIT]
    if not reason:
        raise ValueError("a return to the vendor needs a reason")
    return scrub(reason)


def _after_route(state: InvoiceState) -> str:
    """Allowed actions run; pending ones wait for the reviewer; blocked ones end."""
    return {"allowed": "apply", "pending": "await_review"}.get(state["status"], END)


def _after_check(state: InvoiceState) -> str:
    """Recovery runs once, and never after a reviewer has corrected the page."""
    decision = state["decision"]
    if (
        "recovery" in state
        or state.get("seeded")
        or state.get("corrections")
        or not eligible(decision["verdict"], decision["failures"])
    ):
        return "route"
    return "recover"


def _after_apply(state: InvoiceState) -> str:
    return "await_review" if state["status"] == "pending" else END


def _money(cents: int | None) -> str:
    return "unread" if cents is None else f"${cents / 100:,.2f}"


class Workflow:
    """The composition root's handle on the workflow; one per working folder.

    ``identity`` reports the reviewer behind a decision, as the host vouches for it (S1 ADR
    0006). Calls are serialized: one reviewer, one local process.
    """

    def __init__(
        self,
        workdir: Path,
        reader: PageReader,
        policy: PolicyConfig,
        *,
        identity: Callable[[], ActorIdentity],
        settings: WorkflowSettings,
        pages_dir: Path,
        regions: RegionReader,
    ) -> None:
        workdir.mkdir(parents=True, exist_ok=True)
        self._pages_dir = pages_dir
        self._reader = reader
        self._regions = regions
        self._settings = settings
        self._identity = identity
        self._vendors_path = workdir / VENDORS
        self._store = _Store(workdir / "workflow.sqlite")
        self._ledger_path = workdir / "ledger.sqlite"
        self._claims = workdir / CLAIMS
        self._claims.mkdir(exist_ok=True)
        self._inbox = SqliteInbox(workdir / "audit" / "inbox.sqlite", identity)
        self._audit = AuditLog(workdir / AUDIT_LOG)
        self._gate = PolicyGate(
            policy,
            self._audit,
            self._inbox,
            digest_key=load_or_create_digest_key(workdir / "keys" / "digest-key"),
        )
        connection = sqlite3.connect(workdir / "checkpoints.sqlite", check_same_thread=False)
        self._graph: Any = self._build().compile(checkpointer=SqliteSaver(connection))
        self._lock = threading.Lock()

    @property
    def settings(self) -> WorkflowSettings:
        """What this workflow routes by. The money limits are fixed at start; the vendors
        and billing cycles change with ``set_vendors``."""
        return self._settings

    # Vendors and billing cycles (ADR 0021).

    def vendors(self) -> list[Vendor]:
        """The vendor list in force, by name."""
        listed = {"vendors": [
            {"name": name, "billing": self._settings.cadences.get(vendor_key(name))}
            for name in sorted(self._settings.known_vendors, key=str.casefold)
        ]}  # fmt: skip
        return list(parse_vendors(listed))

    def vendors_version(self) -> str:
        """Names the list in force, so a change made to an older one can be refused."""
        listed = json.dumps([asdict(vendor) for vendor in self.vendors()])
        return hashlib.sha256(listed.encode()).hexdigest()

    def set_vendors(self, vendors: Sequence[Vendor], *, version: str) -> None:
        """Replace the vendor list, save it and record what changed.

        ``version`` is the list the reviewer started from; ``StaleVendors`` when it is no
        longer in force. Invoices already checked keep their verdict until checked again.
        """
        with self._lock:
            if version != self.vendors_version():
                raise StaleVendors("the vendor list has changed since it was shown; reload it")
            changes = vendor_changes(self.vendors(), vendors)
            if not changes:
                return
            reviewer = self._identity().actor_id or "unknown"

            def save() -> None:
                save_vendors(self._vendors_path, vendors)
                self._settings = replace(self._settings, **vendor_settings(vendors))
                self._store.add_vendor_changes(reviewer, changes)

            arguments = {"vendors": [asdict(vendor) for vendor in vendors]}
            request = self._gate.request("update_vendors", arguments)
            self._gate.execute(request.request_id, arguments, save)  # Tier 1: audited

    def vendor_changes(self, limit: int = 20) -> list[dict[str, str]]:
        """The latest changes to the vendor list, newest first."""
        return self._store.vendor_changes(limit)

    # The reviewer's and the intake's operations.

    def submit(self, path: Path, received: date) -> InvoiceStatus:
        """Start the run for one page; the same file again returns the first run's id.

        The page must be inside the pages folder. Its run stores the path relative to that
        folder, so saved runs survive the folder being mounted somewhere else (ADR 0013).
        """
        return self._start(path, received, seeded=False)

    def plant(self, path: Path, received: date) -> InvoiceStatus:
        """Put a known-bad page in the clean list to measure the reviewer (ADR 0016).

        Trusted operator code only: the review API cannot plant, and nothing it returns says
        an item was planted until the reviewer has decided it.
        """
        return self._start(path, received, seeded=True)

    def _start(self, path: Path, received: date, *, seeded: bool) -> InvoiceStatus:
        try:
            relative = path.resolve().relative_to(self._pages_dir.resolve()).as_posix()
        except ValueError:
            raise ValueError(f"{path} is not inside the pages folder") from None
        file_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        with self._lock:
            try:
                with self._claim(file_sha256):
                    return self._start_claimed(path, relative, file_sha256, received, seeded)
            except InvoiceBusy:
                existing = self._store.by_sha(file_sha256)
                if existing is None:
                    raise
                return InvoiceStatus(existing, "already_received")  # being read elsewhere

    def _start_claimed(
        self, path: Path, relative: str, file_sha256: str, received: date, seeded: bool
    ) -> InvoiceStatus:
        invoice_id = self._store.by_sha(file_sha256)
        if invoice_id is None:
            invoice_id = path.stem
            if self._store.exists(invoice_id):  # another file with the same name
                invoice_id = f"{path.stem}-{file_sha256[:8]}"
            self._store.add(
                invoice_id, file_sha256, received.isoformat(), seeded=seeded, path=relative
            )
        elif self._store.row(invoice_id)["status"] not in _UNROUTED:
            return InvoiceStatus(invoice_id, "already_received")
        else:  # the run stopped partway; the page may have been moved since
            self._store.update(invoice_id, path=relative)
        self.file_done(path.parent, path.name)  # from here on it is listed as an invoice
        self._carry_on(self._store.row(invoice_id))
        return self.status(invoice_id)

    def resume(self, invoice_id: str) -> InvoiceStatus:
        """Carry on a run that stopped partway, from its last checkpoint. A decision already
        given stands: its result is saved, and it is not asked for again."""
        with self._lock:
            row = self._store.row(invoice_id)
            try:
                with self._claim(row["file_sha256"]):
                    row = self._store.row(invoice_id)
                    if not self._stopped(row, self._decided_requests()):
                        raise CannotResume(f"{invoice_id} has nothing to finish ({row['status']})")
                    self._carry_on(row)
                    self._store.update(invoice_id, automatic_tries=0)
            except InvoiceBusy as busy:
                raise CannotResume(str(busy)) from None
        return self.status(invoice_id)

    def can_resume(self, invoice_id: str) -> bool:
        row = self._store.row(invoice_id)
        return self._stopped(row, self._decided_requests()) and not self.in_progress(invoice_id)

    def in_progress(self, invoice_id: str) -> bool:
        """Whether a process, this one included, is working on the invoice right now."""
        try:
            with self._claim(self._store.row(invoice_id)["file_sha256"], wait=0):
                return False
        except InvoiceBusy:
            return True

    def resume_stopped(self, skip: Collection[str] = ()) -> list[InvoiceStatus]:
        """Carry on every run that stopped partway, except those in ``skip``, those another
        process is working on, and those that have killed the process ``AUTOMATIC_TRIES`` times
        in a row. One that fails again is reported as ``failed``, and the rest still run."""
        results: list[InvoiceStatus] = []
        unfinished = [i for name in (*_UNROUTED, "awaiting_review") for i in self._store.ids(name)]
        for invoice_id in unfinished:
            if invoice_id in skip:
                continue
            # The lock is taken per invoice, so a reviewer waits for one page at most.
            with self._lock, suppress(InvoiceBusy):
                result = self._resume_unattended(invoice_id)
                if result is not None:
                    results.append(result)
        return results

    def _resume_unattended(self, invoice_id: str) -> InvoiceStatus | None:
        with self._claim(self._store.row(invoice_id)["file_sha256"], wait=0):
            row = self._store.row(invoice_id)
            tries = row["automatic_tries"]
            if tries >= AUTOMATIC_TRIES or not self._stopped(row, self._decided_requests()):
                return None
            self._store.update(invoice_id, automatic_tries=tries + 1)
            try:
                self._carry_on(row)
                result = self.status(invoice_id)
            except RunStopped as stopped:
                result = _failed(stopped)
            self._store.update(invoice_id, automatic_tries=0)  # only a kill leaves it counted
            return result

    def reopen(self, invoice_id: str) -> InvoiceStatus:
        """Check and route a held or blocked invoice again, with its corrections kept.

        A held one goes to the full review, wherever it was held from. A blocked one was never
        put before a reviewer, so it is routed as if it had just arrived."""
        with self._lock:
            file_sha256 = self._store.row(invoice_id)["file_sha256"]
            thread = self._thread(file_sha256)
            with self._claim(file_sha256):
                row = self._store.row(invoice_id)
                if row["status"] not in _REOPENABLE:
                    raise CannotReopen(f"{invoice_id} is not held or blocked ({row['status']})")
                if self._graph.get_state(thread).next:
                    # A kill left the last step, or an earlier reopening, unfinished.
                    self._run(row, None)
                    row = self._store.row(invoice_id)
                if row["status"] in _REOPENABLE:
                    if row["status"] == "held":
                        self._store.update(invoice_id, lane="review")
                    actor = self._identity()
                    self._audit.append(
                        "reopened", datetime.now(UTC), request_id=row["request_id"],
                        tool=row["tool"], actor_id=actor.actor_id if actor.authenticated else None,
                    )  # fmt: skip
                    # Onward from where a correction goes: the checks, then routing.
                    self._graph.update_state(thread, {"pending_corrections": {}}, as_node="correct")
                    self._run(row, None)
        return self.status(invoice_id)

    def correct(
        self, invoice_id: str, corrections: Mapping[str, Any], *, request_id: str
    ) -> InvoiceStatus:
        """Record corrections as labels and check the page again; it waits for review anew.

        On a planted page a correction is a catch: the reviewer saw it was wrong. It ends
        there, with no label from a fake page and no second seeded request.

        No corrections at all checks the page again as it is, after a settings change."""
        with self._awaiting(invoice_id, request_id) as row:
            state = self._graph.get_state(self._thread(row["file_sha256"])).values
            shown, _ = _current(state)
            validate_corrections(corrections, len(shown.line_items))
            action = {"action": "correct", "corrections": dict(corrections)}
            # The uncorrected action is not the one to approve.
            self._act(row, {"action": "decided"} if row["seeded"] else action, approve=False)
        return self.status(invoice_id)

    def decide(self, invoice_id: str, *, approve: bool, request_id: str) -> InvoiceStatus:
        """Decide the request the reviewer saw; a newer one raises ``StaleRequest``."""
        with self._awaiting(invoice_id, request_id) as row:
            self._act(row, {"action": "decided"}, approve=approve)
        return self.status(invoice_id)

    def return_to_vendor(self, invoice_id: str, *, reason: str, request_id: str) -> InvoiceStatus:
        """The invoice itself is wrong (ADR 0015): reject its payment request and record the
        return, with the reason, for the vendor to correct."""
        cleaned = clean_reason(reason)
        with self._awaiting(invoice_id, request_id) as row:
            self._act(row, {"action": "return", "reason": cleaned}, approve=False)
        return self.status(invoice_id)

    def take_out(self, invoice_id: str, *, request_id: str) -> InvoiceStatus:
        """Move an invoice from the clean list to the review queue, for the full review."""
        with self._in_clean_list(invoice_id, request_id):
            self._store.update(invoice_id, lane="review")
        return self.status(invoice_id)

    def approve_batch(self, shown: Mapping[str, str]) -> list[InvoiceStatus]:
        """Approve the clean list as the reviewer saw it: each invoice id with its request.

        If any invoice has left the list or changed, none is approved. Each is then approved
        through the gate on its own, so the audit trail is per invoice, and each approval is
        final once given: an error partway leaves the earlier ones approved.
        """
        for invoice_id, request_id in shown.items():
            with self._in_clean_list(invoice_id, request_id):
                pass
        for invoice_id, request_id in shown.items():
            with self._in_clean_list(invoice_id, request_id) as row:
                self._act(row, {"action": "decided"}, approve=True)
        return [self.status(invoice_id) for invoice_id in shown]

    # What an intake found, including what it could not read.

    def expect_files(self, folder: Path, files: Mapping[str, str]) -> None:
        """Record what an intake is about to work through, by name, with why each is unread.
        It replaces what the last intake of the folder found."""
        self._store.set_unread(self._folder_name(folder), files)

    def file_done(self, folder: Path, name: str, reason: str | None = None) -> None:
        """A file became an invoice, or could not, for ``reason``."""
        self._store.update_unread(self._folder_name(folder), name, reason)

    def unread_files(self) -> list[UnreadFile]:
        """Files the intakes have seen that are not invoices: each needs a person, except
        those ``waiting`` in an intake that is still running."""
        return self._store.unread()

    def has_received(self, path: Path) -> bool:
        """Whether this exact file is already an invoice."""
        return self._store.by_sha(hashlib.sha256(path.read_bytes()).hexdigest()) is not None

    def _folder_name(self, folder: Path) -> str:
        resolved, pages = folder.resolve(), self._pages_dir.resolve()
        inside = resolved.is_relative_to(pages)
        return resolved.relative_to(pages).as_posix() if inside else str(resolved)

    def status(self, invoice_id: str) -> InvoiceStatus:
        row = self._store.row(invoice_id)
        decision: dict[str, Any] = json.loads(row["decision"]) if row["decision"] else {}
        return InvoiceStatus(
            invoice_id,
            row["status"],
            row["verdict"],
            row["tool"],
            row["request_id"],
            row["reason"],
            decision.get("failures", []),
            decision.get("related", {}),
            decision.get("suspected", {}),
            decision.get("confidence"),
            decision.get("vendor_name"),
            decision.get("invoice_number"),
            decision.get("total_cents"),
        )

    def item(self, invoice_id: str) -> dict[str, Any]:
        """What the reviewer sees: the reading, each key field with where OCR saw it, and the
        decision. A field the reviewer corrected shows as corrected."""
        row = self._store.row(invoice_id)
        state: dict[str, Any] = self._graph.get_state(self._thread(row["file_sha256"])).values
        corrections: dict[str, Any] = state.get("corrections", {})
        current, lines = _current(state)
        read = _apply_corrections(current, corrections)
        fields: dict[str, dict[str, Any]] = {}
        for name, reading in reconcile(read, lines).items():
            fields[name] = {
                "value": reading.value,
                "status": "corrected" if name in corrections else reading.status,
                "reason": None if name in corrections else reading.reason,
                "bbox": list(reading.evidence.bbox) if reading.evidence else None,
                "ocr_value": reading.ocr_value,
            }
        return {
            "status": asdict(self.status(invoice_id)),
            "decision": state.get("decision", {}),
            "reading": read.model_dump(),
            "fields": fields,
            "corrected": list(corrections),
            "labels": self._store.labels(invoice_id),
            "recovery": state.get("recovery"),
            "returned": state.get("returned"),
            "replaces": self._replaced(state.get("decision", {}).get("replaces")),
            "page_path": str(self._page(state["path"])),
        }

    def _replaced(self, invoice_id: str | None) -> dict[str, Any] | None:
        """The returned invoice a reissue replaces, with why it was returned."""
        if invoice_id is None:
            return None
        row = self._store.row(invoice_id)
        state = self._graph.get_state(self._thread(row["file_sha256"])).values
        returned: dict[str, Any] = state.get("returned") or {}
        return {"invoice_id": invoice_id, "reason": returned.get("reason")}

    def queue(self) -> list[InvoiceStatus]:
        """Invoices waiting for the full review, oldest first."""
        return self._waiting("review")

    def clean(self) -> list[InvoiceStatus]:
        """Clean invoices waiting to be approved as a batch, oldest first (ADR 0016)."""
        return self._waiting("clean")

    def _waiting(self, lane: str) -> list[InvoiceStatus]:
        decided = self._decided_requests()
        rows = [self._store.row(i) for i in self._store.ids("awaiting_review", lane=lane)]
        return [self.status(r["invoice_id"]) for r in rows if not self._settled(r, decided)]

    def backlog(self) -> dict[str, list[InvoiceStatus]]:
        """What is not finished, by list (runbooks A.7 and A.14): the clean list, the review
        queue, runs that stopped partway, invoices the policy gate refused, and those on hold."""
        return {
            "clean": self.clean(),
            "review": self.queue(),
            "stuck": self.stuck(),
            "blocked": self.blocked(),
            "held": self.held(),
        }

    def stuck(self) -> list[InvoiceStatus]:
        """Runs not routed yet, then decisions whose result was not saved. A page an intake
        is reading right now is among the first (``in_progress``)."""
        decided = self._decided_requests()
        unrouted = [self.status(i) for name in _UNROUTED for i in self._store.ids(name)]
        rows = [self._store.row(i) for i in self._store.ids("awaiting_review")]
        return unrouted + [self.status(r["invoice_id"]) for r in rows if self._settled(r, decided)]

    def blocked(self) -> list[InvoiceStatus]:
        """Invoices the policy gate refused to put before a reviewer, with its reason."""
        return [self.status(invoice_id) for invoice_id in self._store.ids("blocked")]

    def held(self) -> list[InvoiceStatus]:
        """Invoices a reviewer held instead of approving. ``reopen`` puts one back."""
        return [self.status(invoice_id) for invoice_id in self._store.ids("held")]

    def oldest_arrival(self, name: str) -> str | None:
        """The earliest arrival date in a backlog list, or None when it is empty."""
        dates = [self._store.row(s.invoice_id)["received_date"] for s in self.backlog()[name]]
        return min(dates, default=None)

    def returned(self) -> list[InvoiceStatus]:
        """Invoices returned to their vendors, oldest first: the open disputes."""
        return [self.status(invoice_id) for invoice_id in self._store.ids("returned_to_vendor")]

    def labels(self, invoice_id: str) -> list[dict[str, Any]]:
        return self._store.labels(invoice_id)

    def gate_metrics(self, tool: str | None = None) -> GateMetrics:
        return self._gate.metrics(tool)

    @contextmanager
    def _claim(self, file_sha256: str, wait: float = CLAIM_WAIT_SECONDS) -> Generator[None]:
        """Be the only process working on this invoice, or raise ``InvoiceBusy``.

        The claim is an open transaction on a file of its own, so the system drops it if the
        process dies. It works wherever the workbench's other SQLite files do."""
        path = self._claims / f"{file_sha256}.sqlite"
        with closing(sqlite3.connect(path, timeout=wait, isolation_level=None)) as connection:
            try:
                connection.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
                raise InvoiceBusy("it is being worked on right now; try again shortly") from None
            yield  # closing the connection ends the transaction

    @contextmanager
    def _awaiting(self, invoice_id: str, request_id: str) -> Generator[dict[str, Any]]:
        """Claim an invoice to act on the request the reviewer saw."""
        with self._lock:
            row = self._store.row(invoice_id)
            with self._claim(row["file_sha256"]):
                row = self._store.row(invoice_id)
                if row["status"] == "awaiting_review" and not self._at_review(row):
                    decided = self._decided_requests()
                    if not self._settled(row, decided):
                        # Killed between listing it and waiting: get there first. It is asked
                        # anew, so the reviewer's request is stale.
                        self._carry_on(row)
                        row = self._store.row(invoice_id)
                if row["status"] != "awaiting_review":
                    raise NotAwaitingReview(
                        f"{invoice_id} is not awaiting review ({row['status']})"
                    )
                if row["request_id"] != request_id:
                    raise StaleRequest(f"{invoice_id} has changed since it was shown; reload it")
                if self._settled(row, self._decided_requests()):
                    raise NotAwaitingReview(
                        f"{invoice_id} was already decided, but the result was not saved: finish it"
                    )
                yield row

    def _act(self, row: Mapping[str, Any], action: Mapping[str, Any], *, approve: bool) -> None:
        """Give the reviewer's decision to the gate's inbox and finish what they asked for.

        What they asked for is saved first. If the process dies after the inbox has the
        decision, the run is finished as asked; before, the invoice still waits for them."""
        request_id = row["request_id"]
        intent = json.dumps({"request_id": request_id, "action": action})
        self._store.update(row["invoice_id"], intent=intent)
        if approve:
            self._inbox.approve(request_id)
        else:
            self._inbox.reject(request_id)
        self._finish(row, action)

    def _finish(self, row: Mapping[str, Any], action: Mapping[str, Any]) -> None:
        if action["action"] == "correct":
            self._gate.status(row["request_id"])  # collects the rejection of the old request
        self._run(row, Command(resume=dict(action)))
        self._store.update(row["invoice_id"], intent=None)

    def _intended(self, row: Mapping[str, Any]) -> dict[str, Any] | None:
        """What the reviewer asked for on the invoice's current request, if they decided it."""
        intent = json.loads(row["intent"]) if row["intent"] else None
        if intent is None or intent["request_id"] != row["request_id"]:
            return None
        return intent["action"] if self._inbox.decisions(row["request_id"]) else None

    def _decided_requests(self) -> set[str | None]:
        """Requests the gate has a final decision for. An invoice still awaiting review on
        one of them stopped before its result was saved."""
        return {e.request_id for e in self._audit.events() if e.event in _DECIDED_EVENTS}

    def _settled(self, row: Mapping[str, Any], decided: set[str | None]) -> bool:
        """Whether the reviewer has decided the current request, so it only needs finishing."""
        return row["request_id"] in decided or self._intended(row) is not None

    def _stopped(self, row: Mapping[str, Any], decided: set[str | None]) -> bool:
        """Whether the run ended somewhere other than where it should wait. One being worked on
        looks the same: claim it before asking."""
        if row["status"] in _UNROUTED:
            return row["path"] is not None or bool(self._next(row))
        if row["status"] != "awaiting_review":
            return False
        return self._settled(row, decided) or not self._at_review(row)

    def _next(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        """The steps the run's last checkpoint leads to; none before the first checkpoint."""
        return self._graph.get_state(self._thread(row["file_sha256"])).next

    def _at_review(self, row: Mapping[str, Any]) -> bool:
        return "await_review" in self._next(row)

    def _carry_on(self, row: Mapping[str, Any]) -> None:
        """Run on from the last checkpoint, or from the start when nothing has been read. One
        at the review step goes on as the reviewer asked."""
        self._store.update(row["invoice_id"], reason=None)
        at = self._next(row)
        unread = row["status"] in _UNROUTED and (not at or "read" in at)
        if unread and row["path"] is not None:
            start: dict[str, Any] = {
                "invoice_id": row["invoice_id"],
                "path": row["path"],
                "file_sha256": row["file_sha256"],
                "received_date": row["received_date"],
                "corrections": {},
                "seeded": bool(row["seeded"]),
            }
            self._run(row, start)
        elif "await_review" in at:
            self._finish(row, self._intended(row) or {"action": "decided"})
        else:
            self._run(row, None)

    def _run(self, row: Mapping[str, Any], step: Any) -> None:
        """Run the graph on, saving each checkpoint before the next step. An error is recorded
        by its type only, since a message could quote the page, and raised as ``RunStopped``."""
        try:
            self._graph.invoke(step, self._thread(row["file_sha256"]), durability="sync")
        except Exception as error:
            with suppress(sqlite3.Error):  # the store itself may be what failed
                self._store.update(row["invoice_id"], reason=type(error).__name__)
            raise RunStopped(row["invoice_id"]) from error

    @contextmanager
    def _in_clean_list(self, invoice_id: str, request_id: str) -> Generator[dict[str, Any]]:
        with self._awaiting(invoice_id, request_id) as row:
            if row["lane"] != "clean":
                raise NotInCleanList(f"{invoice_id} is not in the clean list")
            yield row

    def _page(self, stored: str) -> Path:
        """The page a run names, inside the current pages folder."""
        return self._pages_dir / stored

    @staticmethod
    def _thread(file_sha256: str) -> Any:
        return {"configurable": {"thread_id": file_sha256}}

    # The graph.

    def _build(self) -> Any:
        # Typed as Any: LangGraph 1.3's own signatures carry unknown type arguments
        # (CachePolicy[Unknown]), which strict pyright reports at every call.
        graph: Any = StateGraph(InvoiceState)
        graph.add_node("read", self._read)
        graph.add_node("check", self._check)
        graph.add_node("recover", self._recover)
        graph.add_node("route", self._route)
        graph.add_node("await_review", self._await_review)
        graph.add_node("correct", self._correct)
        graph.add_node("apply", self._apply)
        graph.add_node("return_to_vendor", self._return)
        graph.add_edge(START, "read")
        graph.add_edge("read", "check")
        graph.add_conditional_edges("check", _after_check)
        graph.add_edge("recover", "check")
        graph.add_conditional_edges("route", _after_route)
        graph.add_edge("correct", "check")
        graph.add_conditional_edges("apply", _after_apply)
        graph.add_edge("return_to_vendor", END)
        return graph

    def _read(self, state: InvoiceState) -> dict[str, Any]:
        page = self._page(state["path"])
        if hashlib.sha256(page.read_bytes()).hexdigest() != state["file_sha256"]:
            # Another invoice saved under the same name: that one is a run of its own.
            raise PageChanged(state["invoice_id"])
        read, lines = self._reader.read(page)
        return {"reading": read.model_dump(), "lines": [asdict(line) for line in lines]}

    def _check(self, state: InvoiceState) -> dict[str, Any]:
        invoice_id, file_sha256 = state["invoice_id"], state["file_sha256"]
        corrections = state.get("corrections", {})
        current, lines = _current(state)
        read = _apply_corrections(current, corrections)
        ledger = Ledger(self._ledger_path)
        decision = decide(read, lines, self._context(state, ledger), frozenset(corrections))
        entry = ledger_entry(invoice_id, read, decision, state["received_date"])
        if state.get("seeded"):
            pass  # a planted page is not a real invoice: it is never history for the checks
        elif ledger.seen(file_sha256) is None:
            ledger.record(entry, file_sha256)
        else:
            ledger.revise(entry, file_sha256)
        return {
            "decision": {
                "verdict": decision.verdict,
                "failures": decision.failures,
                "unconfirmed": decision.unconfirmed,
                "related": decision.related,
                "suspected": decision.suspected,
                "disagreements": {k: list(v) for k, v in decision.disagreements.items()},
                "confidence": decision.confidence,
                "vendor_name": entry.vendor_name,
                "invoice_number": entry.invoice_number,
                "total_cents": entry.total_cents,
                # As the unknown_vendor check matches: without case or spacing.
                "vendor_known": entry.vendor_name is not None
                and is_known_vendor(entry.vendor_name, self._settings.known_vendors),
                "replaces": decision.replaces,
                "unused_amounts": [asdict(amount) for amount in decision.unused_amounts],
            }
        }

    def _context(self, state: InvoiceState, ledger: Ledger) -> CheckContext:
        return CheckContext(
            date.fromisoformat(state["received_date"]),
            self._settings.known_vendors,
            earlier=tuple(e for e in ledger.entries() if e.invoice_id != state["invoice_id"]),
            cadences=self._settings.cadences,
        )

    def _recover(self, state: InvoiceState) -> dict[str, Any]:
        invoice_id = state["invoice_id"]
        original = VisionFields.model_validate(state["reading"])
        result = recover(
            original,
            _ocr_lines(state["lines"]),
            self._context(state, Ledger(self._ledger_path)),
            page=self._page(state["path"]),
            regions=self._regions,
        )
        recovery: dict[str, Any] = {
            "resolved": result.resolved,
            "steps": [asdict(step) for step in result.steps],
            "printed_error": result.printed_error,
            # What the reviewer would have seen without recovery.
            "before": {
                "verdict": state["decision"]["verdict"],
                "failures": list(state["decision"]["failures"]),
            },
        }
        if not result.resolved:
            return {"recovery": recovery}
        reading = result.read.model_dump()
        reading_sha256 = hashlib.sha256(json.dumps(reading, sort_keys=True).encode()).hexdigest()
        arguments = {
            "invoice_id": invoice_id,
            "file_sha256": state["file_sha256"],
            "steps": [step.tool for step in result.steps],
            "reading_sha256": reading_sha256,  # binds the audit record to the adopted reading
        }
        request = self._gate.request("recover_reading", arguments)
        try:
            self._gate.execute(request.request_id, arguments, lambda: None)  # Tier 1: audited
        except ActionBlocked as blocked:
            # Unrecorded, the recovery does not count: the reviewer gets the original reading.
            return {"recovery": recovery | {"resolved": False, "blocked": str(blocked)}}
        return {
            "recovery": recovery
            | {
                "request_id": request.request_id,
                "reading_sha256": reading_sha256,
                "changes": [asdict(change) for change in changed_values(original, result.read)],
            },
            "recovered": {
                "reading": reading,
                "lines": [asdict(line) for line in result.lines],
            },
        }

    def _route(self, state: InvoiceState) -> dict[str, Any]:
        invoice_id, decision = state["invoice_id"], state["decision"]
        tool = payment_tool(decision, self._settings)
        recovered = "recovered" in state
        # Once in the review queue, or taken out of the clean list, an invoice stays there.
        in_review = self._store.row(invoice_id)["lane"] == "review"
        if (state.get("corrections") or recovered or in_review) and tool == "auto_approve_clean":
            # Saving a correction is not an approval: a corrected page always waits for
            # the reviewer, even after auto-approval has earned autonomy. So does a page
            # checked again after a settings change, and one the recovery step re-read
            # (ADR 0014).
            tool = "approve_for_payment"
        seeded = bool(state.get("seeded"))
        if seeded:
            tool = "auto_approve_clean"  # planted to be measured where clean pages wait
        arguments = {
            "invoice_id": invoice_id,
            "file_sha256": state["file_sha256"],
            "vendor_name": decision["vendor_name"],
            "invoice_number": decision["invoice_number"],
            "total_cents": decision["total_cents"],
        }
        verdict = decision["verdict"]
        # A planted page is summarized as a clean one would be: the test is whether the
        # reviewer looks at the page, not whether they read the summary.
        concerns = decision["failures"] + [f"possible {d}" for d in decision.get("suspected", {})]
        failures = "" if seeded else ", ".join(concerns)
        summary = scrub(
            f"{invoice_id}: {decision['vendor_name'] or 'unread vendor'}"
            f" {decision['invoice_number'] or ''}, total {_money(decision['total_cents'])};"
            f" {'accept' if seeded else verdict}{f' ({failures})' if failures else ''}"
            f"{'; recovered by re-reading' if recovered else ''}"
            f"{f'; reissues returned {replaces}' if (replaces := decision.get('replaces')) else ''}"
        )
        recommendation = (
            "approve" if seeded else {"accept": "approve", "flag": "reject"}.get(verdict)
        )
        result = self._gate.request(
            tool, arguments, summary=summary,
            recommendation=recommendation,  # pyright: ignore[reportArgumentType]
            seeded=seeded,
        )  # fmt: skip
        status = {"pending": "awaiting_review"}.get(result.status, result.status)
        lane = "clean" if tool == "auto_approve_clean" and not in_review else "review"
        self._store.update(
            invoice_id, status=status, verdict=verdict, tool=tool, lane=lane,
            request_id=result.request_id, reason=result.reason, decision=json.dumps(decision),
        )  # fmt: skip
        return {
            "tool": tool,
            "arguments": arguments,
            "request_id": result.request_id,
            "status": result.status,
            "reason": result.reason,
        }

    def _await_review(
        self, state: InvoiceState
    ) -> Command[Literal["correct", "apply", "return_to_vendor"]]:
        resume = interrupt({"invoice_id": state["invoice_id"], "request_id": state["request_id"]})
        if resume["action"] == "correct":
            return Command(goto="correct", update={"pending_corrections": resume["corrections"]})
        if resume["action"] == "return":
            return Command(
                goto="return_to_vendor", update={"returned": {"reason": resume["reason"]}}
            )
        return Command(goto="apply")

    def _return(self, state: InvoiceState) -> dict[str, Any]:
        invoice_id, file_sha256 = state["invoice_id"], state["file_sha256"]
        reason = state["returned"]["reason"]
        self._gate.status(state["request_id"])  # collects the reviewer's rejection: never paid
        if state.get("seeded"):  # caught; a planted page is no dispute with a real vendor
            self._store.update(invoice_id, status="seeded", reason="caught")
            return {"status": "seeded", "returned": {}}
        arguments = {"invoice_id": invoice_id, "file_sha256": file_sha256, "reason": reason}
        request = self._gate.request("return_to_vendor", arguments)

        def mark_returned() -> None:
            Ledger(self._ledger_path).mark_returned(file_sha256, reason)
            self._store.update(invoice_id, status="returned_to_vendor", reason=None)

        try:
            self._gate.execute(request.request_id, arguments, mark_returned)  # Tier 1: audited
        except ActionBlocked:
            # Unrecorded, it is not a return; the payment was still rejected, so it is held.
            self._store.update(invoice_id, status="held", reason=RETURN_NOT_RECORDED)
            return {"status": "held", "returned": {}}
        return {
            "status": "returned_to_vendor",
            "returned": {"reason": reason, "request_id": request.request_id},
        }

    def _correct(self, state: InvoiceState) -> dict[str, Any]:
        invoice_id = state["invoice_id"]
        corrections = state.get("corrections", {})
        first = VisionFields.model_validate(state["reading"])  # the model's own reading
        # A line's position holds only in the reading the reviewer saw: a re-read may have
        # found lines the first reading missed.
        shown, _ = _current(state)
        for name, value in state["pending_corrections"].items():
            arguments = {"invoice_id": invoice_id, "field": name, "value": value}
            read = first if name in CORRECTABLE else shown
            request = self._gate.request("record_label", arguments)
            self._gate.execute(
                request.request_id, arguments,
                lambda n=name, v=value, read=read: self._store.add_label(
                    invoice_id, n, _field_value(read, n), v
                ),
            )  # fmt: skip
        return {
            "corrections": corrections | state["pending_corrections"],
            "pending_corrections": {},
        }

    def _apply(self, state: InvoiceState) -> dict[str, Any]:
        invoice_id, request_id = state["invoice_id"], state["request_id"]
        result = self._gate.status(request_id)
        if state.get("seeded") and result.status in ("approved", "rejected"):
            return self._seeded_outcome(state, approved=result.status == "approved")
        if result.status in ("allowed", "approved"):
            self._gate.execute(
                request_id, state["arguments"],
                lambda: self._store.update(
                    invoice_id, status="approved_for_payment", reason=None
                ),
            )  # fmt: skip
            return {"status": "approved_for_payment"}
        if result.status == "executed":
            # The gate granted this action, then saving its result failed. The action only
            # sets this status, so saving it now completes it and repeats nothing.
            self._audit.append(
                "execution_finished", datetime.now(UTC), request_id=request_id, tool=state["tool"]
            )
            self._store.update(invoice_id, status="approved_for_payment", reason=None)
            return {"status": "approved_for_payment"}
        if result.status == "rejected":
            self._store.update(invoice_id, status="held", reason=None)
            return {"status": "held"}
        return {"status": "pending"}  # no trusted decision yet: keep waiting

    def _seeded_outcome(self, state: InvoiceState, *, approved: bool) -> dict[str, Any]:
        """A planted page was decided: approving it is a miss, rejecting it a catch."""
        if approved:
            try:  # the gate refuses it, and records the refusal
                self._gate.execute(state["request_id"], state["arguments"], lambda: None)
            except ActionBlocked:
                pass
            else:  # never expected: the gate executed a seeded request
                raise RuntimeError("the gate executed a planted invoice")
        outcome = "missed" if approved else "caught"
        self._store.update(state["invoice_id"], status="seeded", reason=outcome)
        return {"status": "seeded"}


def _failed(stopped: RunStopped) -> InvoiceStatus:
    return InvoiceStatus(stopped.invoice_id, "failed", reason=type(stopped.__cause__).__name__)


def intake_folder(workflow: Workflow, folder: Path, *, today: date) -> list[InvoiceStatus]:
    """Submit every PNG page in ``folder`` in name order (the watched-folder intake), then carry
    on any other run that stopped partway.

    A page's arrival date comes from ``received_date`` in a JSON file beside it, when the
    mailroom recorded one; otherwise it is ``today``. Nothing else in that file is read.

    A page that fails is reported as ``failed`` with the error's type, and the rest still run.
    Everything that did not become an invoice is in ``workflow.unread_files()``: other kinds of
    file, subfolders, and pages that failed first or that a killed intake never reached.
    """
    pages, others = _sort_files(workflow, folder)
    workflow.expect_files(folder, {page.name: "waiting" for page in pages} | others)
    results: list[InvoiceStatus] = []
    for page in pages:
        unread = None
        try:
            results.append(workflow.submit(page, _arrival_date(page) or today))
        except RunStopped as stopped:
            results.append(_failed(stopped))  # it is an invoice, listed as stuck
        except Exception as error:  # it never became a run: the next intake tries it again
            unread = type(error).__name__
            results.append(InvoiceStatus(page.stem, "failed", reason=unread))
        workflow.file_done(folder, page.name, unread)
    return results + workflow.resume_stopped(skip={r.invoice_id for r in results})


# Files the system leaves in folders; never an invoice.
_SYSTEM_FILES = frozenset({".gitkeep", ".ds_store", "thumbs.db", "desktop.ini"})


def _sort_files(workflow: Workflow, folder: Path) -> tuple[list[Path], dict[str, str]]:
    """The pages in a folder, and everything else in it that no intake will read."""
    entries = [e for e in sorted(folder.iterdir()) if e.name.lower() not in _SYSTEM_FILES]
    pages = [e for e in entries if e.is_file() and e.suffix.lower() == ".png"]
    with_page = {page.stem for page in pages}
    others: dict[str, str] = {}
    for entry in entries:
        if entry.is_dir():
            inside, unread = _sort_files(workflow, entry)
            if unread or not all(workflow.has_received(page) for page in inside):
                others[entry.name] = "subfolder"
        elif entry not in pages and not (
            entry.suffix.lower() == ".json" and entry.stem in with_page
        ):
            others[entry.name] = "not_a_page"
    return pages, others


def _arrival_date(page: Path) -> date | None:
    """The date the mailroom recorded in the JSON file beside the page, if any."""
    sidecar = page.with_suffix(".json")
    if not sidecar.exists():
        return None
    recorded = json.loads(sidecar.read_text(encoding="utf-8")).get("received_date")
    return date.fromisoformat(recorded) if recorded else None
