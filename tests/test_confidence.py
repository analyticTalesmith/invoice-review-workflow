"""Field and invoice confidence calibrated on reading status (ADR 0011)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoice_processing.confidence import (
    FIELD_RATES,
    expected_calibration_error,
    field_confidence,
    fit_rates,
    invoice_confidence,
    reliability,
)


def test_rates_are_smoothed_shares_of_correct_readings() -> None:
    observations = [("confirmed", True)] * 8 + [("unconfirmed", False)] * 2
    rates = fit_rates(observations)
    assert rates["confirmed"] == pytest.approx(9 / 10)
    assert rates["unconfirmed"] == pytest.approx(1 / 4)
    assert rates["absent"] == pytest.approx(1 / 2)  # no evidence: an even chance


def test_the_shipped_rates_rank_confirmed_above_unconfirmed() -> None:
    assert FIELD_RATES["confirmed"] > 0.99
    assert FIELD_RATES["unconfirmed"] < 0.5
    assert field_confidence("confirmed") == FIELD_RATES["confirmed"]


def test_invoice_confidence_is_the_product_of_its_fields() -> None:
    statuses = ["confirmed"] * 6 + ["unconfirmed"]
    expected = FIELD_RATES["confirmed"] ** 6 * FIELD_RATES["unconfirmed"]
    assert invoice_confidence(statuses) == pytest.approx(expected)


def test_reliability_bins_predictions_and_reports_observed_accuracy() -> None:
    pairs = [(0.95, True)] * 9 + [(0.95, False)] + [(0.2, False)] * 3 + [(0.2, True)]
    bins = reliability(pairs, edges=(0.0, 0.5, 1.0))
    assert bins == [
        {"low": 0.0, "high": 0.5, "count": 4, "mean_predicted": 0.2, "observed": 0.25},
        {"low": 0.5, "high": 1.0, "count": 10, "mean_predicted": 0.95, "observed": 0.9},
    ]
    assert expected_calibration_error(bins) == pytest.approx((4 * 0.05 + 10 * 0.05) / 14)


@given(st.lists(st.tuples(st.floats(0, 1), st.booleans()), min_size=1, max_size=50))
def test_calibration_error_is_between_zero_and_one(pairs: list[tuple[float, bool]]) -> None:
    error = expected_calibration_error(reliability(pairs))
    assert 0.0 <= error <= 1.0


def test_a_perfectly_calibrated_bin_has_no_error() -> None:
    pairs = [(0.75, True)] * 3 + [(0.75, False)]
    assert expected_calibration_error(reliability(pairs)) == pytest.approx(0.0)
