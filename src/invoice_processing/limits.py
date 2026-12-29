"""The money limits file (ADR 0017): how large an invoice may be and still wait in the
clean list, and from what total a payment needs the large-payment approval.

Whoever runs the service sets these in ``config/limits.json``; the reviewer cannot change
them, so they cannot widen their own one-click list. Read once at start: a bad file stops
the server instead of leaving a default in force.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

CLEAN_LIST_KEY = "clean_list_max_dollars"
LARGE_PAYMENT_KEY = "large_payment_from_dollars"


class LimitsError(ValueError):
    """The limits file is malformed or sets limits that would skip an approval."""


@dataclass(frozen=True)
class MoneyLimits:
    clean_list_max_cents: int  # an invoice up to this total may wait in the clean list
    large_payment_from_cents: int  # from this total, approve_large_payment


def load_limits(path: Path) -> MoneyLimits:
    return parse_limits(json.loads(path.read_text(encoding="utf-8")))


def parse_limits(raw: object) -> MoneyLimits:
    if not isinstance(raw, dict):
        raise LimitsError("the limits file must be an object")
    document: dict[object, object] = raw  # pyright: ignore[reportUnknownVariableType]
    expected = {CLEAN_LIST_KEY, LARGE_PAYMENT_KEY}
    unknown = sorted(str(key) for key in document.keys() - expected)
    if unknown:
        raise LimitsError(f"unknown keys {unknown}; expected {sorted(expected)}")
    missing = sorted(expected - document.keys())
    if missing:
        raise LimitsError(f"missing {missing}")
    clean = _whole_dollars(document[CLEAN_LIST_KEY], CLEAN_LIST_KEY, minimum=0)
    large = _whole_dollars(document[LARGE_PAYMENT_KEY], LARGE_PAYMENT_KEY, minimum=1)
    if clean >= large:
        # Otherwise a large payment could be approved in a batch click.
        raise LimitsError(f"{CLEAN_LIST_KEY} must be below {LARGE_PAYMENT_KEY}")
    return MoneyLimits(clean_list_max_cents=clean * 100, large_payment_from_cents=large * 100)


def _whole_dollars(value: object, key: str, *, minimum: int) -> int:
    if type(value) is not int or value < minimum:
        raise LimitsError(f"{key} must be a whole number of dollars, at least {minimum}")
    return value
