"""The money limits file (ADR 0017): which invoices may wait in the clean list, and which
need the large-payment approval. Read once at start; a bad file stops the server."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from invoice_processing.limits import LimitsError, MoneyLimits, load_limits, parse_limits

REPO_FILE = Path(__file__).parents[1] / "config" / "limits.json"


def limits(**changes: Any) -> dict[str, Any]:
    return {"clean_list_max_dollars": 1_000, "large_payment_from_dollars": 10_000} | changes


def test_the_repository_file_keeps_the_limits_the_project_was_measured_with() -> None:
    assert load_limits(REPO_FILE) == MoneyLimits(
        clean_list_max_cents=100_000, large_payment_from_cents=1_000_000
    )


def test_whole_dollars_become_cents() -> None:
    assert parse_limits(limits(clean_list_max_dollars=250)) == MoneyLimits(25_000, 1_000_000)


def test_a_zero_clean_list_limit_sends_every_invoice_to_full_review() -> None:
    assert parse_limits(limits(clean_list_max_dollars=0)).clean_list_max_cents == 0


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (limits(clean_list_max_dollars=-1), "clean_list_max_dollars"),
        (limits(clean_list_max_dollars=999.5), "clean_list_max_dollars"),
        (limits(clean_list_max_dollars="1000"), "clean_list_max_dollars"),
        (limits(clean_list_max_dollars=True), "clean_list_max_dollars"),
        (limits(large_payment_from_dollars=0), "large_payment_from_dollars"),
        # A clean list reaching the large-payment approval would skip it for a batch click.
        (limits(clean_list_max_dollars=10_000), "below"),
        (limits(clean_list_max_dollars=20_000), "below"),
        # A misspelt key must not silently leave the default in force.
        (limits(clean_list_max_dolars=500), "clean_list_max_dolars"),
        ({"clean_list_max_dollars": 1_000}, "large_payment_from_dollars"),
        ([1_000, 10_000], "object"),
    ],
)
def test_a_bad_file_is_refused_with_the_reason(raw: object, message: str) -> None:
    with pytest.raises(LimitsError, match=message):
        parse_limits(raw)


def test_the_server_routes_with_the_file_it_is_pointed_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from invoice_processing.review_server import workflow_settings
    from invoice_processing.workflow import payment_tool

    stricter = tmp_path / "limits.json"
    stricter.write_text(json.dumps(limits(clean_list_max_dollars=200)), encoding="utf-8")
    monkeypatch.setenv("LIMITS_FILE", str(stricter))
    settings = workflow_settings()

    clean_250: dict[str, Any] = {
        "verdict": "accept",
        "failures": [],
        "confidence": 0.99,
        "disagreements": {},
        "total_cents": 25_000,
        "vendor_known": True,
    }
    assert payment_tool(clean_250, settings) == "approve_for_payment"
    assert payment_tool(clean_250 | {"total_cents": 20_000}, settings) == "auto_approve_clean"
    assert payment_tool(clean_250 | {"total_cents": 1_000_000}, settings) == (
        "approve_large_payment"
    )
