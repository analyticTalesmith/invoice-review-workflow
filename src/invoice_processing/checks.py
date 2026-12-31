"""Deterministic invoice checks."""

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from invoice_processing.ledger import LedgerEntry
from invoice_processing.schemas import Classification, Extraction

REASON_BY_DETAIL = {
    "line_amount_mismatch": "arithmetic",
    "line_sum_mismatch": "arithmetic",
    "tax_mismatch": "arithmetic",
    "tax_category_unclear": "arithmetic",  # raised by the verdict, never injected
    "total_mismatch": "arithmetic",
    "due_before_issue": "date_logic",
    "issue_in_future": "date_logic",
    "impossible_date": "date_logic",
    "due_date_not_terms": "date_logic",  # raised by the verdict, never injected
    "duplicate_invoice_number": "reference",
    "malformed_tax_id": "reference",
    "unknown_vendor": "reference",
    "missing_invoice_number": "missing_field",
    "missing_total": "missing_field",
    "missing_vendor": "missing_field",
    "duplicate_copy": "duplicate_copy",
    "returned_copy": "duplicate_copy",
    "double_billing": "double_billing",
    "recurring_two_in_period": "recurring_anomaly",
    "recurring_amount_change": "recurring_anomaly",
    "recurring_extra_line": "recurring_anomaly",
}
TAX_ID_PATTERN = re.compile(r"\d{2}-\d{7}")


DOUBLE_BILLING_DAYS = 45


@dataclass(frozen=True)
class CheckContext:
    """What a check needs beyond the invoice itself: when it arrived, the vendor list, the
    ledger so far, and the billing cadence of each recurring vendor (by ``vendor_key``)."""

    received_date: date
    known_vendors: frozenset[str]
    earlier: tuple[LedgerEntry, ...] = ()
    cadences: Mapping[str, str] = field(default_factory=dict[str, str])


def tax_cents(base_cents: int, rate: float) -> int:
    """Tax on a base at a decimal rate, rounded half away from zero to the cent.

    Integer arithmetic throughout; a credit note's tax mirrors the invoice's.
    """
    basis_points = round(rate * 10_000)
    magnitude = (abs(base_cents) * basis_points + 5_000) // 10_000
    return -magnitude if base_cents < 0 else magnitude


def arithmetic_failures(fields: Mapping[str, Any]) -> list[str]:
    """Name each arithmetic relation that a generator v1 field record breaks.

    Each tax applies to the line amounts in its category; the invoice total is
    subtotal + taxes + shipping - discount. A missing total is not an arithmetic failure.
    """
    lines = fields["line_items"]
    failures: list[str] = []
    if any(line["qty"] * line["unit_price_cents"] != line["amount_cents"] for line in lines):
        failures.append("line_amount_mismatch")
    if sum(line["amount_cents"] for line in lines) != fields["subtotal_cents"]:
        failures.append("line_sum_mismatch")
    for tax in fields["taxes"]:
        base = sum(
            line["amount_cents"] for line in lines if line["tax_category"] == tax["category"]
        )
        if tax["amount_cents"] != tax_cents(base, tax["rate"]):
            failures.append("tax_mismatch")
            break
    if fields["total_cents"] is not None:
        expected_total = (
            fields["subtotal_cents"]
            + sum(tax["amount_cents"] for tax in fields["taxes"])
            + fields["shipping_cents"]
            - fields["discount_cents"]
        )
        if expected_total != fields["total_cents"]:
            failures.append("total_mismatch")
    return failures


def tax_fits_a_misread_mark(fields: Mapping[str, Any]) -> bool:
    """Whether every tax comes out exactly right if one tax mark was misread: one line
    belongs to another category, or every line of one category does.

    Only these simple changes are tried. Trying every mix of categories would find one that
    fits almost any wrong tax on a long invoice.
    """
    lines: list[Mapping[str, Any]] = fields["line_items"]
    read = [line["tax_category"] for line in lines]
    possible = {"standard", "exempt"} | {tax["category"] for tax in fields["taxes"]}
    for new in possible:
        one_line = [[*read[:i], new, *read[i + 1 :]] for i in range(len(read))]
        one_mark = [[new if c == old else c for c in read] for old in set(read)]
        for categories in one_line + one_mark:
            changed = [
                {**line, "tax_category": category}
                for line, category in zip(lines, categories, strict=True)
            ]
            if "tax_mismatch" not in arithmetic_failures({**fields, "line_items": changed}):
                return True
    return False


def _parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def date_failures(fields: Mapping[str, Any], received_date: date) -> list[str]:
    """Impossible dates, an issue date after the invoice arrived, or a due date before issue."""
    issue, due = _parse_date(fields["issue_date"]), _parse_date(fields["due_date"])
    if issue is None or due is None:
        return ["impossible_date"]
    failures: list[str] = []
    if issue > received_date:
        failures.append("issue_in_future")
    if due < issue:
        failures.append("due_before_issue")
    return failures


def due_date_fits_terms(fields: Mapping[str, Any], terms_days: int) -> bool:
    """Whether the due date is the issue date plus the printed terms ("Net 30" is 30 days).
    True when a date is impossible or the due date comes before the issue date, since
    ``date_failures`` reports those."""
    issue, due = _parse_date(fields["issue_date"]), _parse_date(fields["due_date"])
    if issue is None or due is None or due < issue:
        return True
    return due == issue + timedelta(days=terms_days)


def vendor_key(name: str) -> str:
    """A vendor's identity: its name without case or spacing differences (some layouts
    print the name in capitals)."""
    return " ".join(name.split()).casefold()


def is_known_vendor(name: str, known_vendors: Iterable[str]) -> bool:
    """Whether ``name`` is on the vendor list, matched as ``vendor_key`` matches."""
    return vendor_key(name) in {vendor_key(known) for known in known_vendors}


def reference_failures(fields: Mapping[str, Any], context: CheckContext) -> list[str]:
    """A malformed tax ID, or a vendor missing from the vendor list."""
    vendor = fields["vendor_name"]
    failures: list[str] = []
    if not TAX_ID_PATTERN.fullmatch(fields["vendor_tax_id"]):
        failures.append("malformed_tax_id")
    if vendor is not None and not is_known_vendor(vendor, context.known_vendors):
        failures.append("unknown_vendor")
    return failures


def _period(issue: str | None, cadence: str) -> tuple[int, int] | None:
    """The billing period a date falls in: its month, or its quarter."""
    day = None if issue is None else _parse_date(issue)
    if day is None:
        return None
    return (day.year, day.month if cadence == "monthly" else (day.month - 1) // 3)


def _days_between(earlier: str | None, later: str | None) -> int | None:
    first = None if earlier is None else _parse_date(earlier)
    second = None if later is None else _parse_date(later)
    return None if first is None or second is None else (second - first).days


def history_matches(fields: Mapping[str, Any], context: CheckContext) -> list[tuple[str, str]]:
    """Each history failure with the earlier invoice it relates to (ADR 0010).

    A copy of an earlier invoice is only a copy. Otherwise a reused number is reported, and
    then either the recurring-series rules (vendor with a cadence) or double billing.
    """
    if fields["vendor_name"] is None:
        return []
    vendor = vendor_key(fields["vendor_name"])
    number, issue, total = fields["invoice_number"], fields["issue_date"], fields["total_cents"]
    amounts = tuple(sorted(line["amount_cents"] for line in fields["line_items"]))
    same_vendor = [
        e for e in context.earlier if e.vendor_name and vendor_key(e.vendor_name) == vendor
    ]
    for e in same_vendor:
        same_content = (
            total is not None
            and issue is not None
            and (e.total_cents == total and e.issue_date == issue)
        )
        if same_content and (
            (number is not None and e.invoice_number == number) or e.line_amounts == amounts
        ):
            return [("returned_copy" if e.returned is not None else "duplicate_copy", e.invoice_id)]
    # A returned invoice is disputed and unpaid (ADR 0015): its reissue may reuse its number
    # and lines, so it is history for no other check.
    same_vendor = [e for e in same_vendor if e.returned is None]
    matches = [
        ("duplicate_invoice_number", e.invoice_id)
        for e in same_vendor
        if number is not None and e.invoice_number == number
    ][:1]
    cadence = context.cadences.get(vendor)
    if cadence is not None:
        matches += _recurring_matches(same_vendor, number, issue, total, amounts, cadence)
        return matches
    received = context.received_date.isoformat()
    for e in same_vendor:
        # Issued within the window, or arrived within it: an arrival date is never misread,
        # so a misread issue date on either page does not hide a double bill.
        gap = _days_between(e.issue_date, issue)
        arrival_gap = _days_between(e.received_date, received)
        if (
            (
                (gap is not None and 0 < gap <= DOUBLE_BILLING_DAYS)
                or (arrival_gap is not None and 0 <= arrival_gap <= DOUBLE_BILLING_DAYS)
            )
            and total is not None
            and e.total_cents == total
            and e.line_amounts == amounts
            and e.invoice_number != number
        ):
            matches.append(("double_billing", e.invoice_id))
            break
    return matches


def replaced_return(fields: Mapping[str, Any], context: CheckContext) -> str | None:
    """The returned invoice this one reissues, if any (ADR 0015): the same vendor, and the
    returned invoice's number, or a number that starts with it ("BW-01000-R1")."""
    vendor, number = fields["vendor_name"], fields["invoice_number"]
    if vendor is None or number is None:
        return None
    for e in reversed(context.earlier):
        if (
            e.returned is not None
            and e.vendor_name is not None
            and vendor_key(e.vendor_name) == vendor_key(vendor)
            and e.invoice_number
            and number.startswith(e.invoice_number)
        ):
            return e.invoice_id
    return None


def _recurring_matches(
    series: list[LedgerEntry],
    number: str | None,
    issue: str | None,
    total: int | None,
    amounts: tuple[int, ...],
    cadence: str,
) -> list[tuple[str, str]]:
    """A second charge in one billing period, or a change from the last accepted charge."""
    period = _period(issue, cadence)
    if period is not None:
        for e in series:
            if _period(e.issue_date, cadence) == period and e.invoice_number != number:
                return [("recurring_two_in_period", e.invoice_id)]
    accepted = [e for e in series if e.verdict == "accept"]
    if not accepted:
        return []
    baseline = accepted[-1]
    if Counter(baseline.line_amounts) < Counter(amounts):
        return [("recurring_extra_line", baseline.invoice_id)]
    if total is not None and baseline.total_cents is not None and total != baseline.total_cents:
        return [("recurring_amount_change", baseline.invoice_id)]
    return []


def history_failures(fields: Mapping[str, Any], context: CheckContext) -> list[str]:
    """The details of ``history_matches``."""
    return [detail for detail, _ in history_matches(fields, context)]


def missing_field_failures(fields: Mapping[str, Any]) -> list[str]:
    """Required fields the page does not show."""
    required = {
        "invoice_number": "missing_invoice_number",
        "total_cents": "missing_total",
        "vendor_name": "missing_vendor",
    }
    return [detail for field, detail in required.items() if fields[field] is None]


def invoice_failures(fields: Mapping[str, Any], context: CheckContext) -> list[str]:
    """Every deterministic check, in a fixed order; an empty list means accept."""
    return (
        missing_field_failures(fields)
        + arithmetic_failures(fields)
        + date_failures(fields, context.received_date)
        + reference_failures(fields, context)
        + history_failures(fields, context)
    )


def classify(extraction: Extraction) -> Classification:
    """Return accept only when the configured invoice arithmetic balances."""
    fields = extraction.fields
    expected_total = fields.subtotal_cents + sum(tax.amount_cents for tax in fields.taxes)
    expected_total += fields.shipping_cents - fields.discount_cents
    failed_checks = [] if expected_total == fields.total_cents else ["invoice_total"]
    return Classification(
        verdict="accept" if not failed_checks else "flag",
        reasons=[] if not failed_checks else ["arithmetic"],
        failed_checks=failed_checks,
    )
