"""How far to trust a reading (ADR 0011).

A key field's confidence is the rate of correct readings for its status (confirmed by
OCR, unconfirmed, or absent) on the dev pages, with add-one smoothing. An invoice's
confidence is the product over its key fields: the chance that every one is right, if
fields fail independently. ``reliability`` and ``expected_calibration_error`` measure how
well the numbers hold on other pages.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

STATUSES = ("confirmed", "unconfirmed", "absent")

# Fitted by fit_rates on the 134 cached dev pages (spikes/calibration-eval); counts in
# evidence/calibration-v1.md. Refit when a reader changes.
FIELD_RATES = {
    "confirmed": 0.9978,
    "unconfirmed": 0.25,
    "absent": 0.8889,
}


def fit_rates(observations: Iterable[tuple[str, bool]]) -> dict[str, float]:
    """The smoothed share of correct readings per status: (correct + 1) / (n + 2)."""
    counts = {status: [0, 0] for status in STATUSES}
    for status, correct in observations:
        counts[status][0] += correct
        counts[status][1] += 1
    return {status: (right + 1) / (n + 2) for status, (right, n) in counts.items()}


def field_confidence(status: str) -> float:
    return FIELD_RATES[status]


def invoice_confidence(statuses: Iterable[str]) -> float:
    confidence = 1.0
    for status in statuses:
        confidence *= field_confidence(status)
    return confidence


def reliability(
    pairs: Sequence[tuple[float, bool]],
    edges: Sequence[float] = tuple(n / 10 for n in range(11)),
) -> list[dict[str, Any]]:
    """Predicted confidence against observed accuracy, per bin of predictions. A bin is
    ``low <= p < high``; the last bin includes its top edge."""
    bins: list[dict[str, Any]] = []
    for index, (low, high) in enumerate(zip(edges, edges[1:], strict=False)):
        last = index == len(edges) - 2
        inside = [(p, ok) for p, ok in pairs if low <= p < high or (last and p == high)]
        if not inside:
            continue
        bins.append(
            {
                "low": low,
                "high": high,
                "count": len(inside),
                "mean_predicted": round(sum(p for p, _ in inside) / len(inside), 4),
                "observed": round(sum(ok for _, ok in inside) / len(inside), 4),
            }
        )
    return bins


def expected_calibration_error(bins: Sequence[dict[str, Any]]) -> float:
    """The count-weighted mean gap between predicted and observed accuracy."""
    total = sum(b["count"] for b in bins)
    if not total:
        return 0.0
    return sum(b["count"] * abs(b["mean_predicted"] - b["observed"]) for b in bins) / total
