"""The vendor list and billing cycles (ADR 0021): a settings file the reviewer edits in the
app. A bad list is refused, so a check never runs against half a list."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from invoice_processing.checks import vendor_key
from invoice_processing.generator_v1 import KNOWN_VENDOR_NAMES, RECURRING_CADENCES
from invoice_processing.vendors import (
    Vendor,
    VendorsError,
    load_vendors,
    parse_vendors,
    save_vendors,
)

REPO_FILE = Path(__file__).parents[1] / "config" / "vendors.json"


def test_the_starting_list_is_the_one_the_test_invoices_were_made_with() -> None:
    vendors = load_vendors(REPO_FILE)
    assert {v.name for v in vendors} == KNOWN_VENDOR_NAMES
    assert {vendor_key(v.name): v.billing for v in vendors if v.billing} == RECURRING_CADENCES


def test_a_saved_list_reads_back_the_same(tmp_path: Path) -> None:
    vendors = (Vendor("Café Söhne", "monthly"), Vendor("Ninefold IT Support", None))
    save_vendors(tmp_path / "vendors.json", vendors)
    assert load_vendors(tmp_path / "vendors.json") == vendors
    assert [p.name for p in tmp_path.iterdir()] == ["vendors.json"]


def test_extra_spaces_in_a_name_are_removed() -> None:
    assert parse_vendors({"vendors": [{"name": "  Acme   Co ", "billing": None}]}) == (
        Vendor("Acme Co", None),
    )


def row(**changes: Any) -> dict[str, Any]:
    return {"name": "Acme", "billing": None} | changes


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([], "vendors"),
        ({"vendors": "Acme"}, "vendors"),
        ({"vendors": [], "limits": 1}, "vendors"),
        ({"vendors": ["Acme"]}, "vendor 1"),
        ({"vendors": [{"name": "Acme"}]}, "vendor 1"),
        ({"vendors": [row(name="  ")]}, "needs a name"),
        ({"vendors": [row(name=7)]}, "needs a name"),
        ({"vendors": [row(name="A" * 101)]}, "100 characters"),
        ({"vendors": [row(billing="weekly")]}, "monthly"),
        ({"vendors": [row(), row(name="ACME")]}, "listed twice"),
        # The reader drops what follows a dash, so this name could never match a page.
        ({"vendors": [row(name="Acme — Springfield")]}, "dash"),
    ],
)
def test_a_list_the_checks_could_not_use_is_refused(raw: object, message: str) -> None:
    with pytest.raises(VendorsError, match=message):
        parse_vendors(raw)


def test_a_file_that_is_not_json_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "vendors.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        load_vendors(path)
