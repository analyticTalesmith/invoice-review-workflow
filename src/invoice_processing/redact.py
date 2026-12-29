"""Scrub card and bank numbers from text before it reaches a log, trace or review item.

A card number is 13 to 19 digits, optionally grouped by spaces or dashes, that passes the
Luhn checksum. A bank number is the digits after an account, routing or IBAN label.
"""

from __future__ import annotations

import re

_CARD = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")
_BANK = re.compile(
    r"(?P<label>\b(?:account|acct|routing|aba|iban)\b(?:\s*(?:no\.?|number|#))?\s*:?\s*)"
    r"(?P<number>[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,3})?|\d[\d -]{4,20}\d)",
    re.IGNORECASE,
)


def _luhn(digits: str) -> bool:
    total = 0
    for position, digit in enumerate(int(d) for d in reversed(digits)):
        if position % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total % 10 == 0


def _card(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group())
    return "[card number]" if _luhn(digits) else match.group()


def scrub(text: str) -> str:
    text = _BANK.sub(lambda m: f"{m.group('label')}[bank number]", text)
    return _CARD.sub(_card, text)
