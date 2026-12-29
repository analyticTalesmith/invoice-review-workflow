"""History checks against the ledger: copies, reused numbers, double billing, recurring series."""

import sqlite3
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoice_processing.checks import (
    CheckContext,
    history_failures,
    history_matches,
    replaced_return,
)
from invoice_processing.ledger import Ledger, LedgerEntry

VENDOR = "Bramblewick Paper & Supply Co."
SAAS = "Cobaltline Cloud Services"
CADENCES = {"cobaltline cloud services": "monthly", "pellridge pest control": "quarterly"}


def record(
    number: str = "BW-01000",
    issue: str = "2026-03-02",
    amounts: tuple[int, ...] = (5_000, 2_500),
    vendor: str | None = VENDOR,
    total: int | None = None,
) -> dict[str, Any]:
    subtotal = sum(amounts)
    return {
        "vendor_name": vendor,
        "vendor_tax_id": "00-1234567",
        "invoice_number": number,
        "issue_date": issue,
        "due_date": "2026-12-31",
        "line_items": [
            {
                "description": f"item {n}",
                "qty": 1,
                "unit_price_cents": a,
                "amount_cents": a,
                "tax_category": "standard",
            }
            for n, a in enumerate(amounts)
        ],
        "subtotal_cents": subtotal,
        "taxes": [],
        "shipping_cents": 0,
        "discount_cents": 0,
        "total_cents": subtotal if total is None else total,
    }


def entry(invoice_id: str, fields: dict[str, Any], verdict: str = "accept") -> LedgerEntry:
    return LedgerEntry.from_record(invoice_id, fields, verdict)


def context(*earlier: LedgerEntry) -> CheckContext:
    return CheckContext(
        date(2026, 12, 31),
        frozenset({VENDOR, SAAS, "Pellridge Pest Control"}),
        earlier=earlier,
        cadences=CADENCES,
    )


# ------------------------------------------------------------------ copies and reused numbers


def test_an_invoice_with_no_history_passes() -> None:
    assert history_failures(record(), context()) == []


def test_a_second_copy_of_an_invoice_is_a_duplicate_copy_of_the_first() -> None:
    first = entry("inv-1", record())
    assert history_matches(record(), context(first)) == [("duplicate_copy", "inv-1")]


def test_a_copy_whose_number_was_misread_is_still_a_copy() -> None:
    first = entry("inv-1", record(number="BW-01000"))
    assert history_failures(record(number="BW-01080"), context(first)) == ["duplicate_copy"]


def test_vendor_identity_ignores_case_and_spacing() -> None:
    first = entry("inv-1", record())
    shouted = record(vendor="BRAMBLEWICK  PAPER & SUPPLY CO.")
    assert history_failures(shouted, context(first)) == ["duplicate_copy"]


def test_a_reused_number_with_other_content_is_a_duplicate_number() -> None:
    first = entry("inv-1", record(amounts=(9_900,)))
    matches = history_matches(record(), context(first))
    assert matches == [("duplicate_invoice_number", "inv-1")]


def test_another_vendors_invoice_is_not_history() -> None:
    first = entry("inv-1", record(vendor="Quillmore Office Goods"))
    assert history_failures(record(), context(first)) == []


def test_an_unread_vendor_has_no_history() -> None:
    first = entry("inv-1", record(vendor=None))
    assert history_failures(record(vendor=None), context(first)) == []


# ------------------------------------------------------------------ double billing


def test_the_same_items_billed_again_under_a_new_number_is_double_billing() -> None:
    first = entry("inv-1", record(issue="2026-03-02"))
    again = record(number="BW-01004", issue="2026-04-16")  # 45 days later
    assert history_matches(again, context(first)) == [("double_billing", "inv-1")]


def test_the_same_items_more_than_45_days_later_are_not_double_billing() -> None:
    first = entry("inv-1", record(issue="2026-03-02"))
    later = record(number="BW-01004", issue="2026-04-17")
    assert history_failures(later, context(first)) == []


def test_a_repeat_order_in_other_quantities_is_not_double_billing() -> None:
    first = entry("inv-1", record(amounts=(5_000, 2_500)))
    repeat = record(number="BW-01004", issue="2026-03-20", amounts=(10_000, 2_500))
    assert history_failures(repeat, context(first)) == []


def test_a_double_bill_is_caught_by_arrival_when_the_earlier_date_was_misread() -> None:
    misread = record(issue="2026-04-24")  # printed 2026-10-24
    first = LedgerEntry.from_record("inv-1", misread, "review", received_date="2026-10-29")
    again = record("BW-01004", "2026-12-07")
    ctx = context(first)
    ctx = CheckContext(date(2026, 12, 10), ctx.known_vendors, ctx.earlier, ctx.cadences)
    assert history_failures(again, ctx) == ["double_billing"]


def test_the_same_bill_arriving_more_than_45_days_later_is_not_double_billing() -> None:
    first = LedgerEntry.from_record("inv-1", record(), "accept", received_date="2026-03-04")
    later = record("BW-01004", "2026-04-20")
    ctx = context(first)
    ctx = CheckContext(date(2026, 4, 22), ctx.known_vendors, ctx.earlier, ctx.cadences)
    assert history_failures(later, ctx) == []


def test_two_unread_totals_are_not_the_same_bill() -> None:
    first = entry("inv-1", record() | {"total_cents": None})
    again = record("BW-01004", "2026-03-20") | {"total_cents": None}
    assert history_failures(again, context(first)) == []


def test_a_recurring_vendor_is_never_double_billing() -> None:
    january = entry("inv-1", record("CCS01000", "2026-01-05", vendor=SAAS))
    february = record("CCS01003", "2026-02-05", vendor=SAAS)
    assert history_failures(february, context(january)) == []


# ------------------------------------------------------------------ recurring series


def saas(number: str, issue: str, amounts: tuple[int, ...] = (4_900, 1_500)) -> dict[str, Any]:
    return record(number, issue, amounts, vendor=SAAS)


def test_the_first_invoice_of_a_series_passes() -> None:
    assert history_failures(saas("CCS01000", "2026-01-05"), context()) == []


def test_a_second_charge_in_the_same_month_is_an_anomaly() -> None:
    january = entry("inv-1", saas("CCS01000", "2026-01-05"))
    again = saas("CCS01002", "2026-01-21")
    assert history_matches(again, context(january)) == [("recurring_two_in_period", "inv-1")]


def test_a_quarterly_vendor_bills_once_a_quarter() -> None:
    pest = "Pellridge Pest Control"
    january = entry("inv-1", record("PPC00100", "2026-01-12", vendor=pest))
    march = record("PPC00104", "2026-03-30", vendor=pest)
    april = record("PPC00104", "2026-04-12", vendor=pest)
    assert history_failures(march, context(january)) == ["recurring_two_in_period"]
    assert history_failures(april, context(january)) == []


def test_an_extra_line_in_a_series_is_an_anomaly() -> None:
    january = entry("inv-1", saas("CCS01000", "2026-01-05"))
    february = saas("CCS01003", "2026-02-05", amounts=(4_900, 1_500, 2_500))
    assert history_matches(february, context(january)) == [("recurring_extra_line", "inv-1")]


def test_a_changed_amount_in_a_series_is_an_anomaly() -> None:
    january = entry("inv-1", saas("CCS01000", "2026-01-05"))
    february = saas("CCS01003", "2026-02-05", amounts=(5_400, 1_500))
    assert history_failures(february, context(january)) == ["recurring_amount_change"]


def test_a_flagged_month_is_not_the_next_months_baseline() -> None:
    january = entry("inv-1", saas("CCS01000", "2026-01-05"))
    february = entry("inv-2", saas("CCS01003", "2026-02-05", (5_400, 1_500)), "flag")
    march = saas("CCS01005", "2026-03-05")
    assert history_failures(march, context(january, february)) == []


def test_a_copy_of_a_series_invoice_is_a_copy_not_two_in_a_period() -> None:
    january = entry("inv-1", saas("CCS01000", "2026-01-05"))
    assert history_failures(saas("CCS01000", "2026-01-05"), context(january)) == ["duplicate_copy"]


# ------------------------------------------------------------------ properties

amounts = st.lists(st.integers(1, 500_000), min_size=1, max_size=8).map(tuple)
issue_dates = st.dates(date(2026, 1, 1), date(2026, 12, 31))


@given(amounts, issue_dates)
def test_any_invoice_seen_before_is_exactly_a_duplicate_copy(
    lines: tuple[int, ...], issue: date
) -> None:
    fields = record(issue=issue.isoformat(), amounts=lines)
    assert history_failures(fields, context(entry("inv-1", fields))) == ["duplicate_copy"]


@given(amounts, issue_dates, st.integers(1, 45))
def test_the_same_bill_under_a_new_number_within_45_days_is_double_billing(
    lines: tuple[int, ...], issue: date, gap: int
) -> None:
    first = record(issue=issue.isoformat(), amounts=lines)
    again = record("BW-09999", (issue + timedelta(days=gap)).isoformat(), lines)
    assert history_failures(again, context(entry("inv-1", first))) == ["double_billing"]


@given(amounts, st.integers(1, 11), st.integers(1, 28))
def test_an_unchanged_monthly_charge_passes_every_month(
    lines: tuple[int, ...], month: int, day: int
) -> None:
    before = saas("CCS01000", date(2026, month, day).isoformat(), lines)
    after = saas("CCS01001", date(2026, month + 1, day).isoformat(), lines)
    assert history_failures(after, context(entry("inv-1", before))) == []


# ------------------------------------------------------------------ the ledger


def test_the_ledger_keeps_entries_in_order(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite")
    first, second = entry("inv-1", record()), entry("inv-2", record("BW-01001"), "flag")
    ledger.record(first, "a" * 64)
    ledger.record(second, "b" * 64)
    assert ledger.entries() == (first, second)
    assert Ledger(tmp_path / "ledger.sqlite").entries() == (first, second)


def test_the_ledger_knows_a_file_it_has_seen(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite")
    ledger.record(entry("inv-1", record()), "a" * 64)
    assert ledger.seen("a" * 64) == "inv-1"
    assert ledger.seen("b" * 64) is None


def test_the_ledger_refuses_the_same_file_twice(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite")
    ledger.record(entry("inv-1", record()), "a" * 64)
    with pytest.raises(sqlite3.IntegrityError):
        ledger.record(entry("inv-2", record("BW-01001")), "a" * 64)
    assert len(ledger.entries()) == 1


def test_an_entry_keeps_what_was_read() -> None:
    fields = record(total=None) | {"total_cents": None, "issue_date": None}
    kept = entry("inv-1", fields, "review")
    assert kept == LedgerEntry("inv-1", VENDOR, "BW-01000", None, None, (2_500, 5_000), "review")


def test_the_ledger_keeps_the_arrival_date(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite")
    kept = LedgerEntry.from_record("inv-1", record(), "accept", received_date="2026-03-04")
    ledger.record(kept, "a" * 64)
    assert ledger.entries() == (kept,)


def test_a_revised_ledger_row_replaces_the_values_for_that_file(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite")
    first = entry("inv-1", record())
    ledger.record(first, "sha-1")
    corrected = replace(first, total_cents=8_000, verdict="review")
    ledger.revise(corrected, "sha-1")
    assert ledger.entries() == (corrected,)


# ------------------------------------------------- invoices returned to the vendor (ADR 0015)


def returned(invoice_id: str, fields: dict[str, Any]) -> LedgerEntry:
    return replace(entry(invoice_id, fields, "flag"), returned="Line 2 is billed twice.")


def test_the_returned_invoice_sent_again_unchanged_is_a_returned_copy() -> None:
    first = returned("inv-1", record())
    assert history_matches(record(), context(first)) == [("returned_copy", "inv-1")]


def test_a_reissue_under_the_same_number_is_not_a_reused_number() -> None:
    first = returned("inv-1", record(amounts=(5_000, 2_500, 2_500)))
    fixed = record(issue="2026-03-09")  # the duplicated line removed
    assert history_failures(fixed, context(first)) == []
    assert replaced_return(fixed, context(first)) == "inv-1"


def test_a_reissue_numbered_after_the_returned_one_replaces_it() -> None:
    first = returned("inv-1", record(number="BW-01000", amounts=(9_900,)))
    assert replaced_return(record(number="BW-01000-R1"), context(first)) == "inv-1"


def test_a_returned_invoice_is_not_billed_twice_by_its_replacement() -> None:
    first = returned("inv-1", record(issue="2026-03-02"))  # disputed, so never paid
    again = record(number="BW-01004", issue="2026-03-20")
    assert history_failures(again, context(first)) == []
    assert replaced_return(again, context(first)) is None  # an unrelated number is not linked


def test_a_returned_invoice_is_not_a_recurring_charge() -> None:
    first = returned("inv-1", record(vendor=SAAS, number="CC-1", issue="2026-03-02"))
    second = record(vendor=SAAS, number="CC-1", issue="2026-03-05", amounts=(4_000,))
    assert history_failures(second, context(first)) == []


def test_an_invoice_that_was_not_returned_replaces_nothing() -> None:
    first = entry("inv-1", record(amounts=(9_900,)))
    assert replaced_return(record(), context(first)) is None


def test_the_ledger_keeps_a_return_and_its_reason(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite")
    ledger.record(entry("inv-1", record()), "sha-1")
    ledger.mark_returned("sha-1", "Line 2 is billed twice.")
    [kept] = ledger.entries()
    assert kept.returned == "Line 2 is billed twice."


def test_a_ledger_from_before_returns_gains_the_column(tmp_path: Path) -> None:
    path = tmp_path / "ledger.sqlite"
    with sqlite3.connect(path) as old:
        old.execute(
            "CREATE TABLE invoices (seq INTEGER PRIMARY KEY AUTOINCREMENT, file_sha256 TEXT"
            " NOT NULL UNIQUE, invoice_id TEXT NOT NULL, vendor_name TEXT, invoice_number"
            " TEXT, issue_date TEXT, total_cents INTEGER, line_amounts TEXT NOT NULL,"
            " verdict TEXT NOT NULL, received_date TEXT)"
        )
        old.execute(
            "INSERT INTO invoices (file_sha256, invoice_id, line_amounts, verdict)"
            " VALUES ('sha-1', 'inv-1', '[]', 'accept')"
        )
    [kept] = Ledger(path).entries()
    assert kept.returned is None
