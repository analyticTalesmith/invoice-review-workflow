"""Canonical JSON shared with the TypeScript variant, so equal values hash the same in both.

Only plain JSON values are accepted: None, bool, safe integers, finite floats, str, list/tuple
and dicts with str keys. Anything else raises TypeError, so callers fail closed instead of
letting two different values collapse to one digest.
"""

import json
import math
from decimal import Decimal

MAX_SAFE_INTEGER = 2**53 - 1


def canonical_json(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return _integer(value)
    if isinstance(value, float):
        return _float(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, list | tuple):
        elements: list[object] = list(value)  # pyright: ignore[reportUnknownArgumentType]
        return "[" + ",".join(canonical_json(item) for item in elements) + "]"
    if isinstance(value, dict):
        items: dict[object, object] = value  # pyright: ignore[reportUnknownVariableType]
        if not all(isinstance(key, str) for key in items):
            raise TypeError("object keys must be strings")
        for key in items:
            _string(str(key))
        keys = sorted(items, key=lambda key: str(key).encode("utf-16-be"))
        pairs = (f"{canonical_json(key)}:{canonical_json(items[key])}" for key in keys)
        return "{" + ",".join(pairs) + "}"
    raise TypeError(f"{type(value).__name__} is not a plain JSON value")


def _string(value: str) -> str:
    if any("\ud800" <= character <= "\udfff" for character in value):
        raise TypeError("strings must be well-formed Unicode (no lone surrogates)")
    return json.dumps(value, ensure_ascii=False)


def _integer(value: int) -> str:
    if abs(value) > MAX_SAFE_INTEGER:
        raise TypeError("integer outside the safe range shared with JavaScript")
    return str(value)


def _float(value: float) -> str:
    if not math.isfinite(value):
        raise TypeError("NaN and infinities are not JSON")
    if value.is_integer():
        return _integer(int(value))
    # Match ECMAScript Number::toString: positional for exponents -7 < e < 21.
    shortest = repr(value)
    if "e" not in shortest:
        return shortest
    mantissa, exponent_text = shortest.split("e")
    exponent = int(exponent_text)
    if -7 < exponent < 21:
        return format(Decimal(shortest), "f")
    return f"{mantissa}e{'+' if exponent > 0 else '-'}{abs(exponent)}"
