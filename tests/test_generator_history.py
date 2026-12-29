"""The history corpus: a year of invoices with copies, double bills and recurring series."""

import hashlib
import json
from collections import Counter
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

from invoice_processing.checks import REASON_BY_DETAIL, CheckContext, invoice_failures
from invoice_processing.generator_v1 import (
    KNOWN_VENDOR_NAMES,
    RECURRING_CADENCES,
    TEMPLATE_CATALOG,
    build_history_batch,
    build_v1_batch,
    render_invoices,
)
from invoice_processing.ledger import LedgerEntry

HISTORY_DETAILS = {
    "duplicate_copy": 30,
    "double_billing": 30,
    "recurring_two_in_period": 6,
    "recurring_amount_change": 6,
    "recurring_extra_line": 6,
}


@cache
def history() -> tuple[dict[str, Any], ...]:
    return tuple(build_history_batch(seed=410))


def test_the_v1_corpora_are_unchanged() -> None:
    # Milestones 2 and 3 report against these; ADR 0010 keeps history cases out of them.
    digests = {
        composition: hashlib.sha256(
            json.dumps(build_v1_batch(304, composition), sort_keys=True).encode()
        ).hexdigest()
        for composition in ("demo", "full")
    }
    assert digests == {
        "demo": "1832a796697c3f2f75b493ef8c7e8a842ca73ca493f7fc6d9a5f6a44174dc969",
        "full": "d49f4fb0c8298deda7418612ca4347f6dc9b2d9ec940d89c3b42d6b770c55226",
    }


def test_the_corpus_has_every_history_case_in_its_planned_count() -> None:
    invoices = history()
    details = Counter(e["detail"] for i in invoices for e in i["injected_errors"])
    assert details == HISTORY_DETAILS
    cases = Counter(i["case_type"] for i in invoices)
    assert cases["same_file"] == 15
    assert cases["recurring"] == 56
    assert cases["repeat_order"] == 24
    assert cases["correct"] + cases["tricky_correct"] == 150


def test_the_sequence_is_ordered_by_arrival() -> None:
    invoices = history()
    assert [i["sequence"]["position"] for i in invoices] == list(range(1, len(invoices) + 1))
    assert [i["id"] for i in invoices] == [f"inv-{n:06d}" for n in range(1, len(invoices) + 1)]
    received = [i["received_date"] for i in invoices]
    assert received == sorted(received)


def test_every_related_invoice_is_earlier_in_the_sequence() -> None:
    invoices = history()
    position = {i["id"]: i["sequence"]["position"] for i in invoices}
    related = [i for i in invoices if i["sequence"]["related_invoice_id"]]
    assert len(related) == sum(HISTORY_DETAILS.values()) + 15 + 24
    for invoice in related:
        assert position[invoice["sequence"]["related_invoice_id"]] < invoice["sequence"]["position"]


def test_a_copy_prints_what_its_original_prints_and_keeps_its_template() -> None:
    by_id = {i["id"]: i for i in history()}
    copies = [
        i
        for i in history()
        if i["case_type"] == "same_file"
        or [e["detail"] for e in i["injected_errors"]] == ["duplicate_copy"]
    ]
    assert len(copies) == 45
    for invoice in copies:
        original = by_id[invoice["sequence"]["related_invoice_id"]]
        assert invoice["printed_fields"] == original["printed_fields"]
        assert invoice["template_id"] == original["template_id"]
        if invoice["case_type"] == "same_file":
            assert invoice["scan"] == original["scan"]
            assert invoice["expected_verdict"] == "skip"
        else:
            assert invoice["scan"] != original["scan"]


def test_a_recurring_vendor_keeps_one_template_and_a_regular_cadence() -> None:
    series: dict[str, list[dict[str, Any]]] = {}
    for invoice in history():
        series_id = invoice["sequence"]["recurring_series_id"]
        if series_id:
            series.setdefault(series_id, []).append(invoice)
    assert len(series) == 7
    for invoices in series.values():
        assert len({i["template_id"] for i in invoices}) == 1
        assert len({i["printed_fields"]["vendor_name"] for i in invoices}) == 1


def test_each_invoice_fails_exactly_its_injected_check_against_the_ledger() -> None:
    """The generator's acceptance check: run the reference checks over the printed truth,
    in sequence, skipping a file already seen."""
    earlier: list[LedgerEntry] = []
    for invoice in history():
        if invoice["case_type"] == "same_file":
            continue
        printed = invoice["printed_fields"]
        context = CheckContext(
            date.fromisoformat(invoice["received_date"]),
            KNOWN_VENDOR_NAMES,
            earlier=tuple(earlier),
            cadences=RECURRING_CADENCES,
        )
        details = [e["detail"] for e in invoice["injected_errors"]]
        assert invoice_failures(printed, context) == details, invoice["id"]
        assert invoice["expected_reasons"] == [REASON_BY_DETAIL[d] for d in details]
        assert invoice["expected_verdict"] == ("flag" if details else "accept")
        earlier.append(
            LedgerEntry.from_record(
                invoice["id"], printed, invoice["expected_verdict"], invoice["received_date"]
            )
        )


def test_history_reasons_follow_the_spec() -> None:
    assert REASON_BY_DETAIL["duplicate_copy"] == "duplicate_copy"
    assert REASON_BY_DETAIL["double_billing"] == "double_billing"
    for detail in ("recurring_two_in_period", "recurring_amount_change", "recurring_extra_line"):
        assert REASON_BY_DETAIL[detail] == "recurring_anomaly"


def test_the_history_corpus_uses_the_frozen_template_split() -> None:
    template_split = {t.id: t.split for t in TEMPLATE_CATALOG}
    splits = Counter(i["split"] for i in history())
    assert set(splits) == {"dev", "test", "heldout_template"}
    for invoice in history():
        frozen = template_split[invoice["template_id"]]
        assert invoice["split"] in ({"dev", "test"} if frozen == "dev" else {frozen})


def test_the_same_file_again_is_byte_identical_to_its_original(tmp_path: Path) -> None:
    # A scanned page: re-rendering it would draw different noise, so equal bytes mean a copy.
    again = next(i for i in history() if i["case_type"] == "same_file" and i["scan"] == "heavy")
    original = next(i for i in history() if i["id"] == again["sequence"]["related_invoice_id"])
    render_invoices(json.loads(json.dumps([original, again])), tmp_path, seed=410)
    for suffix in (".png", ".pdf"):
        first = (tmp_path / f"{original['id']}{suffix}").read_bytes()
        assert (tmp_path / f"{again['id']}{suffix}").read_bytes() == first
