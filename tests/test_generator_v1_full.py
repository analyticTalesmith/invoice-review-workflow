"""Spec-scale generator v1: composition, acceptance checks and rendering of edge cases."""

import json
from collections import Counter
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any, cast

from PIL import Image

from invoice_processing.checks import (
    REASON_BY_DETAIL,
    CheckContext,
    invoice_failures,
    tax_cents,
)
from invoice_processing.generator_v1 import (
    ERROR_DETAILS_BY_TYPE,
    KNOWN_VENDOR_NAMES,
    build_v1_batch,
    render_invoices,
)
from invoice_processing.ledger import LedgerEntry

ERROR_TYPES = ("arithmetic", "date_logic", "reference", "missing_field")
CELLS = [(c, s) for c in ("clean", "typical", "muddled") for s in ("none", "light", "heavy")]


@cache
def full_batch() -> tuple[dict[str, Any], ...]:
    return tuple(build_v1_batch(seed=304, composition="full"))


def test_full_batch_is_balanced_across_cells_and_error_types() -> None:
    invoices = full_batch()
    assert len(invoices) == 990
    for cell in CELLS:
        in_cell = [i for i in invoices if (i["clarity"], i["scan"]) == cell]
        cases = Counter(i["case_type"] for i in in_cell)
        assert cases == {"correct": 33, "tricky_correct": 33, "error": 44}
        types = Counter(e["type"] for i in in_cell for e in i["injected_errors"])
        assert types == dict.fromkeys(ERROR_TYPES, 11)
    assert sum(1 for i in invoices if i["injected_errors"]) / len(invoices) == 0.4


def test_every_tricky_kind_and_error_detail_appears_in_every_tier() -> None:
    by_tier: dict[str, set[str]] = {}
    for invoice in full_batch():
        kinds = by_tier.setdefault(invoice["clarity"], set())
        if invoice["tricky_kind"]:
            kinds.add(invoice["tricky_kind"])
        kinds.update(e["detail"] for e in invoice["injected_errors"])
    expected = {
        "discount",
        "tax_exempt_line",
        "mixed_tax_rates",
        "rounding_half_cent",
        "credit_note",
        "zero_price_line",
        "shipping_and_discount",
    } | {d for details in ERROR_DETAILS_BY_TYPE.values() for d in details}
    assert all(kinds == expected for kinds in by_tier.values())


def test_each_invoice_fails_exactly_its_injected_check_in_sequence() -> None:
    earlier: list[LedgerEntry] = []
    for invoice in full_batch():
        context = CheckContext(
            received_date=date.fromisoformat(invoice["received_date"]),
            known_vendors=KNOWN_VENDOR_NAMES,
            earlier=tuple(earlier),
        )
        printed = invoice["printed_fields"]
        details = [e["detail"] for e in invoice["injected_errors"]]
        assert invoice_failures(printed, context) == details, invoice["id"]
        assert invoice["expected_reasons"] == [REASON_BY_DETAIL[d] for d in details]
        assert invoice["expected_verdict"] == ("flag" if details else "accept")
        earlier.append(
            LedgerEntry.from_record(
                invoice["id"], printed, invoice["expected_verdict"], invoice["received_date"]
            )
        )


def test_duplicate_numbers_point_to_an_earlier_invoice_of_the_same_vendor() -> None:
    invoices = full_batch()
    by_id = {i["id"]: i for i in invoices}
    duplicates = [
        i
        for i in invoices
        if any(e["detail"] == "duplicate_invoice_number" for e in i["injected_errors"])
    ]
    assert duplicates
    for invoice in duplicates:
        related = by_id[invoice["sequence"]["related_invoice_id"]]
        assert related["sequence"]["position"] < invoice["sequence"]["position"]
        for key in ("vendor_name", "invoice_number"):
            assert related["printed_fields"][key] == invoice["printed_fields"][key]
        assert related["printed_fields"]["total_cents"] != invoice["printed_fields"]["total_cents"]


def test_credit_notes_are_negative_and_balance() -> None:
    credit_notes = [i for i in full_batch() if i["tricky_kind"] == "credit_note"]
    assert credit_notes
    for invoice in credit_notes:
        assert invoice["document_type"] == "credit_note"
        assert invoice["printed_fields"]["total_cents"] < 0
        assert invoice["expected_verdict"] == "accept"


def test_tax_rounds_half_away_from_zero_for_credit_notes() -> None:
    assert tax_cents(50, 0.01) == 1
    assert tax_cents(-50, 0.01) == -1
    assert tax_cents(-149, 0.01) == -1


def test_quantities_are_plausible_for_the_item_price() -> None:
    for invoice in full_batch():
        for line in invoice["fields"]["line_items"]:
            if abs(line["unit_price_cents"]) >= 20_000:
                assert abs(line["qty"]) <= 4, invoice["id"]


def test_edge_cases_render_without_placeholders_and_with_in_bounds_regions(
    tmp_path: Path,
) -> None:
    wanted = ("missing_total", "missing_vendor", "impossible_date")
    picks = [
        next(i for i in full_batch() if any(e["detail"] == w for e in i["injected_errors"]))
        for w in wanted
    ]
    picks.append(next(i for i in full_batch() if i["tricky_kind"] == "credit_note"))
    render_invoices([dict(i) for i in picks], tmp_path, seed=304)
    for invoice in picks:
        html = (tmp_path / f"{invoice['id']}.html").read_text(encoding="utf-8")
        assert "None" not in html
        truth = json.loads((tmp_path / f"{invoice['id']}.json").read_text(encoding="utf-8"))
        regions = truth["field_regions"]
        for field, value in truth["printed_fields"].items():
            if value is None:
                assert field not in regions
        with Image.open(tmp_path / f"{invoice['id']}.png") as image:
            width, height = image.size
        for region in regions.values():
            boxes = cast(list[dict[str, Any]], region if isinstance(region, list) else [region])
            for box in boxes:
                x0, y0, x1, y1 = box["bbox"]
                assert 0 <= x0 < x1 <= width
                assert 0 <= y0 < y1 <= height
                assert len(box["quad"]) == 4
                assert all(0 <= x <= width and 0 <= y <= height for x, y in box["quad"])
    credit = json.loads((tmp_path / f"{picks[-1]['id']}.json").read_text(encoding="utf-8"))
    assert "CREDIT NOTE" in (tmp_path / f"{credit['id']}.html").read_text(encoding="utf-8")


def test_error_details_are_balanced_within_each_type() -> None:
    details = Counter(e["detail"] for i in full_batch() for e in i["injected_errors"])
    for error_type in ERROR_TYPES:
        counts = [n for d, n in details.items() if REASON_BY_DETAIL[d] == error_type]
        assert max(counts) - min(counts) <= 1, (error_type, counts)


def test_malformed_tax_ids_use_only_digits_and_hyphens() -> None:
    # A letter O for a zero is indistinguishable from the readers' 0/O confusion (ADR 0009).
    malformed = [
        i["printed_fields"]["vendor_tax_id"]
        for i in full_batch()
        if any(e["detail"] == "malformed_tax_id" for e in i["injected_errors"])
    ]
    assert malformed
    assert all(set(tax_id) <= set("0123456789-") for tax_id in malformed)
