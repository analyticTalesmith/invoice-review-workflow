"""From a page reading to a verdict.

The vision model's reading becomes a check record (integer cents, decimal rates). OCR
confirms its key fields (``reconcile``). Then:

- **flag** when a deterministic check fails, with the failing details;
- **review** when every check passes but a key field was not confirmed by OCR, an amount,
  date or tax ID could not be read, so the checks could not all run, or the page prints an
  amount that the reading does not use;
- **accept** otherwise.

A wrong tax that comes out exactly right if one line's tax mark was misread
(``tax_category_unclear``) is a doubt about the reading, not an error on the invoice: alone,
it means review. It never leads to accept.
So is a due date that does not fit the printed payment terms (``due_date_not_terms``): vendors
move due dates for weekends and agreements, so only a person can say which one holds.

Two readers that read different amounts for the subtotal or total disagree: the field is
printed, so the invoice goes to review with both values. ``Decision.confidence`` is the
calibrated chance that every key field is right (ADR 0011).

History checks compare the record with the ledger rows in the context (ADR 0010); a
history failure names the earlier invoice in ``Decision.related``. A match that rests on a
value OCR did not confirm is no flag, but it is not dropped: ``Decision.suspected`` names
the earlier invoice, so the reviewer can compare the two.

An amount the reading does not use, such as a deposit already paid or an earlier balance,
may mean the total is not what is owed. It is no error, so it never flags; the reviewer is
shown each one in ``Decision.unused_amounts`` (ADR 0020).

A key value whose nearest label names another field (``reconcile``) is treated as not
printed: the page's total is missing, not the subtotal's amount. So is a total OCR cannot
find anywhere on the page: on pages that print no total, the vision model sums one up.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from invoice_processing.checks import (
    CheckContext,
    arithmetic_failures,
    due_date_fits_terms,
    history_failures,
    history_matches,
    invoice_failures,
    missing_field_failures,
    replaced_return,
    tax_fits_a_misread_mark,
)
from invoice_processing.confidence import invoice_confidence
from invoice_processing.extraction import OcrLine
from invoice_processing.ledger import LedgerEntry
from invoice_processing.reconcile import (
    PART_OF_LINE,
    FieldReading,
    PrintedAmount,
    amounts_not_in,
    normalize_invoice_number,
    normalize_tax_id,
    normalize_vendor_name,
    printed_terms_days,
    reconcile,
)
from invoice_processing.vision import VisionFields, dollars_to_cents

Verdict = Literal["accept", "flag", "review"]

# Reconcile's field names and the reading attribute each comes from.
_READ_ATTRIBUTE = {
    "vendor_name": "vendor_name",
    "vendor_tax_id": "vendor_tax_id",
    "invoice_number": "invoice_number",
    "issue_date": "issue_date",
    "due_date": "due_date",
    "subtotal_cents": "subtotal",
    "total_cents": "total",
}


# The key fields each check reads. A failure that rests on a value OCR did not confirm is
# not evidence: the invoice goes to review instead.
_DETAIL_INPUTS = {
    "unknown_vendor": {"vendor_name"},
    "duplicate_invoice_number": {"vendor_name", "invoice_number"},
    "duplicate_copy": {"vendor_name", "issue_date", "total_cents"},
    "returned_copy": {"vendor_name", "issue_date", "total_cents"},
    "double_billing": {"vendor_name", "issue_date", "total_cents"},
    "recurring_two_in_period": {"vendor_name", "issue_date"},
    "recurring_amount_change": {"vendor_name", "total_cents"},
    "recurring_extra_line": {"vendor_name"},
    "malformed_tax_id": {"vendor_tax_id"},
    "issue_in_future": {"issue_date"},
    "due_before_issue": {"issue_date", "due_date"},
    "impossible_date": {"issue_date", "due_date"},
    "due_date_not_terms": {"issue_date", "due_date"},
    "line_sum_mismatch": {"subtotal_cents"},
    "total_mismatch": {"subtotal_cents", "total_cents"},
}


# Failures that are a doubt to settle on the page, not an error: alone, they mean review.
_DOUBTS = {"tax_category_unclear", "due_date_not_terms"}


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    failures: list[str] = field(default_factory=list[str])
    unconfirmed: list[str] = field(default_factory=list[str])
    unreadable: bool = False
    related: dict[str, str] = field(default_factory=dict[str, str])  # detail -> earlier id
    # History matches on a value OCR did not confirm: detail -> earlier id. Never a flag.
    suspected: dict[str, str] = field(default_factory=dict[str, str])
    record: dict[str, Any] | None = None  # the check record; None when amounts were unread
    disagreements: dict[str, tuple[int | str | None, int]] = field(
        default_factory=dict[str, tuple[int | str | None, int]]
    )  # field -> (vision value, OCR value)
    confidence: float = 1.0  # calibrated chance that every key field is right (ADR 0011)
    replaces: str | None = None  # the returned invoice this one reissues (ADR 0015)
    # Printed amounts that nothing in the reading accounts for (ADR 0020).
    unused_amounts: list[PrintedAmount] = field(default_factory=list[PrintedAmount])


def _amounts_used(read: VisionFields) -> set[int]:
    """Every amount in the reading, in cents without a sign."""
    dollars = [read.subtotal, read.total, read.shipping, read.discount]
    dollars += [tax.amount for tax in read.taxes]
    dollars += [value for line in read.line_items for value in (line.unit_price, line.amount)]
    return {abs(cents) for value in dollars if (cents := dollars_to_cents(value)) is not None}


def check_record(read: VisionFields) -> dict[str, Any] | None:
    """The reading as the record the checks take, or None when an amount, quantity or
    rate the arithmetic needs cannot be read. A missing total is allowed: that is the
    missing-total check's job."""
    lines: list[dict[str, Any]] = []
    for line in read.line_items:
        qty, unit, amount = (
            line.qty,
            dollars_to_cents(line.unit_price),
            dollars_to_cents(line.amount),
        )
        if qty is None or unit is None or amount is None:
            return None
        lines.append(
            {
                "description": line.description,
                "qty": qty,
                "unit_price_cents": unit,
                "amount_cents": amount,
                "tax_category": line.tax_category,
            }
        )
    taxes: list[dict[str, Any]] = []
    for tax in read.taxes:
        amount = dollars_to_cents(tax.amount)
        if tax.rate_percent is None or amount is None:
            return None
        if tax.rate_percent == 0 and amount != 0:
            return None  # another charge read as a tax: the page prints no rate for it
        # A tax applies to the reduced-rate lines only when its own label says so.
        reduced = tax.label is not None and "reduced" in tax.label.casefold()
        taxes.append(
            {
                "label": tax.label,
                "category": "reduced" if reduced else "standard",
                "rate": tax.rate_percent / 100,
                "amount_cents": amount,
            }
        )
    subtotal = dollars_to_cents(read.subtotal)
    if subtotal is None or not lines:
        return None
    return {
        "vendor_name": normalize_vendor_name(read.vendor_name),
        "vendor_tax_id": normalize_tax_id(read.vendor_tax_id),
        "invoice_number": normalize_invoice_number(read.invoice_number),
        "issue_date": read.issue_date,
        "due_date": read.due_date,
        "line_items": lines,
        "subtotal_cents": subtotal,
        "taxes": taxes,
        "shipping_cents": dollars_to_cents(read.shipping) or 0,
        "discount_cents": abs(dollars_to_cents(read.discount) or 0),
        "total_cents": dollars_to_cents(read.total),
    }


def decide(
    read: VisionFields,
    lines: Sequence[OcrLine],
    context: CheckContext,
    confirmed: frozenset[str] = frozenset(),
) -> Decision:
    """``confirmed`` names key fields a reviewer entered or checked: the person vouches for
    them, so OCR's reading of them does not count."""
    readings = {
        name: FieldReading(name, reading.value, "confirmed", None) if name in confirmed else reading
        for name, reading in reconcile(read, lines).items()
    }
    # An amount the two readers disagree on is shown as a disagreement, not as unused.
    disputed = {abs(r.ocr_value) for r in readings.values() if r.ocr_value is not None}
    unused_amounts = amounts_not_in(_amounts_used(read) | disputed, lines)
    displaced = {
        name
        for name, reading in readings.items()
        if reading.reason not in (None, "not read by OCR", "readers disagree", PART_OF_LINE)
        or (name == "total_cents" and reading.reason == "not read by OCR")
    }
    read = read.model_copy(update={_READ_ATTRIBUTE[name]: None for name in displaced})
    unconfirmed = [
        name
        for name, reading in readings.items()
        if reading.status == "unconfirmed" and name not in displaced
    ]
    record = check_record(read)
    unreadable = (
        record is None
        or record["issue_date"] is None
        or record["due_date"] is None
        or record["vendor_tax_id"] is None
    )
    if record is not None and not unreadable:
        failures = invoice_failures(record, context)
        if arithmetic_failures(record) == ["tax_mismatch"] and tax_fits_a_misread_mark(record):
            failures = ["tax_category_unclear" if f == "tax_mismatch" else f for f in failures]
        terms_days = printed_terms_days(lines)
        if terms_days is not None and not due_date_fits_terms(record, terms_days):
            failures.append("due_date_not_terms")
    else:
        # The arithmetic cannot run, but a copy or double bill is still one.
        failures = missing_field_failures(record or _key_record(read)) + history_failures(
            record or _key_record(read), context
        )
    failures = [f for f in failures if not _DETAIL_INPUTS.get(f, set()) & set(unconfirmed)]
    matches = dict(history_matches(record or _key_record(read), context))
    related = {detail: earlier for detail, earlier in matches.items() if detail in failures}
    suspected = {detail: earlier for detail, earlier in matches.items() if detail not in failures}
    if set(failures) - _DOUBTS:
        verdict: Verdict = "flag"
    elif failures or unconfirmed or unreadable or unused_amounts:
        verdict = "review"
    else:
        verdict = "accept"
    disagreements = {
        name: (reading.value, reading.ocr_value)
        for name, reading in readings.items()
        if reading.ocr_value is not None
    }
    confidence = invoice_confidence(reading.status for reading in readings.values())
    # A link to a returned invoice is information for the reviewer, never a pass; it needs
    # the vendor and number OCR confirmed, and an unchanged resend is a copy, not a reissue.
    replaces = None
    if not {"vendor_name", "invoice_number"} & set(unconfirmed) and "returned_copy" not in failures:
        replaces = replaced_return(record or _key_record(read), context)
    return Decision(
        verdict, failures, unconfirmed, unreadable, related, suspected, record, disagreements,
        confidence, replaces, unused_amounts,
    )  # fmt: skip


def unconfirmed_inputs(detail: str, unconfirmed: Sequence[str]) -> list[str]:
    """The key fields a check rests on that OCR did not confirm."""
    return [name for name in unconfirmed if name in _DETAIL_INPUTS.get(detail, set())]


def _key_record(read: VisionFields) -> dict[str, Any]:
    """The fields the history checks use, from a reading whose arithmetic cannot run: the
    line amounts that were read, and the key fields."""
    return {
        "vendor_name": normalize_vendor_name(read.vendor_name),
        "invoice_number": normalize_invoice_number(read.invoice_number),
        "issue_date": read.issue_date,
        "total_cents": dollars_to_cents(read.total),
        "line_items": [
            {"amount_cents": cents}
            for line in read.line_items
            if (cents := dollars_to_cents(line.amount)) is not None
        ],
    }


def ledger_entry(
    invoice_id: str, read: VisionFields, decision: Decision, received_date: str
) -> LedgerEntry:
    """The ledger row for a decided page: the values the checks used, or for an unreadable
    page its key fields as read, so a later copy of it can still be matched."""
    fields = decision.record if decision.record is not None else _key_record(read)
    return LedgerEntry.from_record(invoice_id, fields, decision.verdict, received_date)
