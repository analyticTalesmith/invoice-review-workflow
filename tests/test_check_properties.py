"""Property tests for every deterministic check (milestone 3).

Strategies build invoices that are consistent by construction; each property either
asserts that a consistent invoice passes or that breaking exactly one relation fails
exactly that check.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from hypothesis import assume, given
from hypothesis import strategies as st

from invoice_processing.checks import (
    TAX_ID_PATTERN,
    CheckContext,
    arithmetic_failures,
    date_failures,
    history_failures,
    invoice_failures,
    missing_field_failures,
    reference_failures,
    tax_cents,
    vendor_key,
)
from invoice_processing.generator_v1 import format_date, format_money
from invoice_processing.ledger import LedgerEntry
from invoice_processing.reconcile import date_renderings, normalize_invoice_number
from invoice_processing.vision import money_to_cents

CATEGORIES = ("standard", "reduced", "exempt")
cents = st.integers(min_value=-10_000_000, max_value=10_000_000)
rates_bp = st.integers(min_value=0, max_value=1_500)
deltas = st.integers(min_value=-100_000, max_value=100_000).filter(bool)


@st.composite
def consistent_fields(draw: st.DrawFn) -> dict[str, Any]:
    lines: list[dict[str, Any]] = [
        {
            "qty": draw(st.integers(1, 50)),
            "unit_price_cents": draw(st.integers(-100_000, 100_000)),
            "tax_category": draw(st.sampled_from(CATEGORIES)),
        }
        for _ in range(draw(st.integers(1, 16)))
    ]
    for line in lines:
        line["amount_cents"] = line["qty"] * line["unit_price_cents"]
    subtotal = sum(line["amount_cents"] for line in lines)
    taxes: list[dict[str, Any]] = []
    for label in draw(st.sampled_from((["Sales tax"], ["State sales tax", "Local sales tax"]))):
        taxes.append({"label": label, "category": "standard", "rate": draw(rates_bp) / 10_000})
    if any(line["tax_category"] == "reduced" for line in lines):
        taxes.append({"label": "Reduced", "category": "reduced", "rate": draw(rates_bp) / 10_000})
    for tax in taxes:
        base = sum(
            item["amount_cents"] for item in lines if item["tax_category"] == tax["category"]
        )
        tax["amount_cents"] = tax_cents(base, tax["rate"])
    shipping = draw(st.integers(0, 5_000))
    discount = draw(st.integers(0, max(0, subtotal)))
    total = subtotal + sum(t["amount_cents"] for t in taxes) + shipping - discount
    return {
        "vendor_name": "Ninefold IT Support",
        "vendor_tax_id": "00-5488175",
        "invoice_number": "NF01114",
        "issue_date": "2026-03-02",
        "due_date": "2026-04-01",
        "line_items": lines,
        "subtotal_cents": subtotal,
        "taxes": taxes,
        "shipping_cents": shipping,
        "discount_cents": discount,
        "total_cents": total,
    }


def _recompute_total(fields: dict[str, Any]) -> None:
    fields["total_cents"] = (
        fields["subtotal_cents"]
        + sum(t["amount_cents"] for t in fields["taxes"])
        + fields["shipping_cents"]
        - fields["discount_cents"]
    )


# ------------------------------------------------------------------ tax rounding


@given(cents, rates_bp)
def test_tax_on_a_credit_mirrors_the_tax_on_the_invoice(base: int, bp: int) -> None:
    assert tax_cents(-base, bp / 10_000) == -tax_cents(base, bp / 10_000)


@given(cents, rates_bp)
def test_tax_is_within_half_a_cent_of_the_exact_amount(base: int, bp: int) -> None:
    exact_times_10k = base * bp
    assert abs(tax_cents(base, bp / 10_000) * 10_000 - exact_times_10k) <= 5_000


@given(st.integers(0, 10_000_000), st.integers(0, 10_000), rates_bp)
def test_tax_never_falls_as_the_base_grows(base: int, more: int, bp: int) -> None:
    assert tax_cents(base + more, bp / 10_000) >= tax_cents(base, bp / 10_000)


# ------------------------------------------------------------------ arithmetic


@given(consistent_fields())
def test_a_consistent_invoice_passes_every_arithmetic_check(fields: dict[str, Any]) -> None:
    assert arithmetic_failures(fields) == []


@given(consistent_fields(), deltas, st.data())
def test_a_wrong_line_amount_carried_forward_fails_only_that_check(
    fields: dict[str, Any], delta: int, data: st.DataObject
) -> None:
    line = data.draw(st.sampled_from(fields["line_items"]))
    line["amount_cents"] += delta
    lines = fields["line_items"]
    fields["subtotal_cents"] = sum(item["amount_cents"] for item in lines)
    for tax in fields["taxes"]:
        base = sum(
            item["amount_cents"] for item in lines if item["tax_category"] == tax["category"]
        )
        tax["amount_cents"] = tax_cents(base, tax["rate"])
    _recompute_total(fields)
    assert arithmetic_failures(fields) == ["line_amount_mismatch"]


@given(consistent_fields(), deltas)
def test_a_wrong_subtotal_carried_forward_fails_only_the_line_sum(
    fields: dict[str, Any], delta: int
) -> None:
    fields["subtotal_cents"] += delta
    _recompute_total(fields)
    assert arithmetic_failures(fields) == ["line_sum_mismatch"]


@given(consistent_fields(), deltas, st.data())
def test_a_wrong_tax_carried_forward_fails_only_the_tax_check(
    fields: dict[str, Any], delta: int, data: st.DataObject
) -> None:
    data.draw(st.sampled_from(fields["taxes"]))["amount_cents"] += delta
    _recompute_total(fields)
    assert arithmetic_failures(fields) == ["tax_mismatch"]


@given(consistent_fields(), deltas)
def test_a_wrong_total_fails_only_the_total_check(fields: dict[str, Any], delta: int) -> None:
    fields["total_cents"] += delta
    assert arithmetic_failures(fields) == ["total_mismatch"]


@given(consistent_fields())
def test_a_missing_total_is_not_an_arithmetic_failure(fields: dict[str, Any]) -> None:
    fields["total_cents"] = None
    assert arithmetic_failures(fields) == []


# ------------------------------------------------------------------ dates

days = st.dates(min_value=date(2020, 1, 1), max_value=date(2030, 12, 31))


@given(days, st.integers(0, 120), st.integers(0, 30))
def test_dates_in_order_pass(issue: date, terms: int, transit: int) -> None:
    fields = {"issue_date": issue.isoformat(), "due_date": (issue + timedelta(terms)).isoformat()}
    assert date_failures(fields, issue + timedelta(transit)) == []


@given(days, st.integers(1, 120))
def test_a_due_date_before_issue_fails(issue: date, early: int) -> None:
    fields = {"issue_date": issue.isoformat(), "due_date": (issue - timedelta(early)).isoformat()}
    assert date_failures(fields, issue) == ["due_before_issue"]


@given(days, st.integers(1, 120))
def test_an_issue_date_after_receipt_fails(issue: date, ahead: int) -> None:
    fields = {"issue_date": issue.isoformat(), "due_date": (issue + timedelta(30)).isoformat()}
    assert date_failures(fields, issue - timedelta(ahead)) == ["issue_in_future"]


@given(st.integers(2020, 2030), st.integers(1, 12), st.integers(29, 32))
def test_a_date_that_cannot_exist_fails_as_impossible(year: int, month: int, day: int) -> None:
    iso = f"{year}-{month:02d}-{day:02d}"
    try:
        date.fromisoformat(iso)
        assume(False)  # a real date: not this property's case
    except ValueError:
        pass
    fields = {"issue_date": iso, "due_date": "2031-01-01"}
    assert date_failures(fields, date(2031, 1, 1)) == ["impossible_date"]


# ------------------------------------------------------------------ references

tax_ids = st.from_regex(TAX_ID_PATTERN, fullmatch=True)
names = st.text(alphabet=st.characters(categories=("L", "N", "Zs")), min_size=1, max_size=30)


@given(tax_ids, names, names)
def test_a_known_vendor_with_a_new_number_and_valid_tax_id_passes(
    tax_id: str, vendor: str, number: str
) -> None:
    context = CheckContext(date(2026, 3, 9), frozenset({vendor}))
    fields = {"vendor_name": vendor, "invoice_number": number, "vendor_tax_id": tax_id}
    assert reference_failures(fields, context) == []


@given(st.text(max_size=14).filter(lambda t: not TAX_ID_PATTERN.fullmatch(t)))
def test_any_tax_id_off_the_pattern_is_malformed(tax_id: str) -> None:
    context = CheckContext(date(2026, 3, 9), frozenset({"V"}))
    fields = {"vendor_name": "V", "invoice_number": "1", "vendor_tax_id": tax_id}
    assert reference_failures(fields, context) == ["malformed_tax_id"]


@given(consistent_fields(), st.integers(1, 10_000))
def test_a_number_already_billed_by_the_vendor_with_other_content_is_a_duplicate(
    fields: dict[str, Any], extra_cents: int
) -> None:
    earlier = LedgerEntry.from_record("inv-1", fields, "accept")
    reused = fields | {"total_cents": fields["total_cents"] + extra_cents}
    context = CheckContext(date(2026, 3, 9), frozenset({fields["vendor_name"]}), (earlier,))
    assert history_failures(reused, context) == ["duplicate_invoice_number"]


@given(names, st.sets(names, max_size=5))
def test_a_vendor_off_the_list_is_unknown(vendor: str, known: set[str]) -> None:
    # Off the list as the check matches names: without case or spacing differences.
    assume(vendor_key(vendor) not in {vendor_key(name) for name in known})
    context = CheckContext(date(2026, 3, 9), frozenset(known))
    fields = {"vendor_name": vendor, "invoice_number": "1", "vendor_tax_id": "00-1234567"}
    assert reference_failures(fields, context) == ["unknown_vendor"]


# ------------------------------------------------------------------ missing fields and the verdict

REQUIRED = {
    "invoice_number": "missing_invoice_number",
    "total_cents": "missing_total",
    "vendor_name": "missing_vendor",
}


@given(consistent_fields(), st.sets(st.sampled_from(sorted(REQUIRED))))
def test_exactly_the_missing_required_fields_are_reported(
    fields: dict[str, Any], missing: set[str]
) -> None:
    for field in missing:
        fields[field] = None
    assert set(missing_field_failures(fields)) == {REQUIRED[f] for f in missing}


@given(consistent_fields())
def test_a_consistent_invoice_from_a_known_vendor_is_accepted(fields: dict[str, Any]) -> None:
    context = CheckContext(date(2026, 3, 9), frozenset({fields["vendor_name"]}))
    assert invoice_failures(fields, context) == []


# ------------------------------------------------------------------ reading printed values


@given(cents, st.sampled_from(("symbol", "plain", "code")))
def test_every_printed_money_format_reads_back_to_the_same_cents(value: int, style: str) -> None:
    assert money_to_cents(format_money(value, style)) == value


@given(days, st.sampled_from(("iso", "us", "long", "short")))
def test_every_printed_date_format_is_among_the_renderings(day: date, style: str) -> None:
    assert format_date(day.isoformat(), style) in date_renderings(day.isoformat())


# A prefix ending in the letter O ("AO00000") is read as a misread 0: the two cannot be
# told apart, and no generated prefix ends in O. See normalize_invoice_number.
@given(st.from_regex(re.compile(r"[A-Z]{1,2}[A-NP-Z]-?[0-9]{5}"), fullmatch=True))
def test_invoice_number_normalization_keeps_a_clean_number(number: str) -> None:
    assert normalize_invoice_number(number) == number
