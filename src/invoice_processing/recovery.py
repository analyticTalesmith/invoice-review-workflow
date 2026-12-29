"""Bounded recovery (ADR 0014): before an invoice goes to a person, try up to three
read-only steps that fixed rules choose, and keep the result only if it passes every check.

The rules, in order; each tool runs at most once per invoice:

1. an unconfirmed vendor name: **vendor lookup**, a known vendor's name that OCR reads on
   the page and that is close to the vision model's reading;
2. each other unconfirmed key field: **field re-read**, OCR on an enlarged crop of the row
   that holds the field's label (the whole page when no label is found);
3. an amount still unconfirmed, an arithmetic flag or an unreadable amount: **amounts
   re-read**, the vision model and OCR on an enlarged crop of the amounts block.

Recovery only touches reviews and flags whose every failure is arithmetic; a history flag
or any other flag goes to the reviewer untouched. A recovery counts when the recovered
reading is accepted by the ordinary rules (``decide``). An amounts re-read counts only if
OCR backs it (``_unbacked``): every amount it uses is printed in the region and every amount
printed there is used, and quantities, tax rates and tax categories stay as first read.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal, Protocol

from invoice_processing.checks import CheckContext
from invoice_processing.extraction import OcrLine
from invoice_processing.reconcile import labelled_lines, normalize_vendor_name, printed_amounts
from invoice_processing.verdict import Decision, decide
from invoice_processing.vision import VisionFields, VisionLine, VisionTax, dollars_to_cents

MAX_STEPS = 3
ARITHMETIC = frozenset(
    {"line_amount_mismatch", "line_sum_mismatch", "tax_mismatch", "total_mismatch"}
)
VENDOR_SIMILARITY = 0.85
_KEY_FIELDS = (
    "vendor_name",
    "vendor_tax_id",
    "invoice_number",
    "issue_date",
    "due_date",
    "subtotal_cents",
    "total_cents",
)
_AMOUNT_FIELDS = frozenset({"subtotal_cents", "total_cents"})
_HAS_AMOUNT = re.compile(r"(?<![\d.])\d+\.\d{2}(?!\.?\d)")  # not a date such as 03.12.2026

_BACKED = "enlarged; OCR reads every value it uses"

Box = tuple[int, int, int, int]
Tool = Literal["vendor_lookup", "reread_field", "reread_amounts"]


class RegionReader(Protocol):
    """Reads one region of a page, enlarged; ``None`` is the whole page. OCR lines come
    back in page coordinates."""

    def ocr(self, page: Path, box: Box | None) -> list[OcrLine]: ...

    def vision(self, page: Path, box: Box | None) -> VisionFields: ...


@dataclass(frozen=True)
class Step:
    tool: Tool
    field: str | None
    outcome: str  # what the step found, in plain words


@dataclass(frozen=True)
class Recovery:
    resolved: bool
    steps: tuple[Step, ...]
    read: VisionFields  # the recovered reading when resolved, else the original
    lines: list[OcrLine]
    decision: Decision
    # Both readers agree on the amounts, as OCR backs the second reading, and they still do
    # not add up: the invoice itself is wrong, a case for returning it (ADR 0015).
    printed_error: bool = False


@dataclass(frozen=True)
class Change:
    field: str  # in words: "total", "line 2 unit price", "tax 1 amount"
    before: str | None
    after: str | None


def changed_values(before: VisionFields, after: VisionFields) -> list[Change]:
    """What a recovery changed in the reading, for the reviewer to check."""

    def text(value: object) -> str | None:
        if value is None:
            return None
        return f"{value:,.2f}" if isinstance(value, float) else str(value)

    pairs: list[tuple[str, object, object]] = [
        ("vendor_name", before.vendor_name, after.vendor_name)
    ]
    for name in ("subtotal", "shipping", "discount", "total"):
        pairs.append((name, getattr(before, name), getattr(after, name)))
    for i in range(max(len(before.line_items), len(after.line_items))):
        old = before.line_items[i] if i < len(before.line_items) else VisionLine()
        new = after.line_items[i] if i < len(after.line_items) else VisionLine()
        for name, label in _LINE_PARTS:
            pairs.append((f"line {i + 1} {label}", getattr(old, name), getattr(new, name)))
    for i in range(max(len(before.taxes), len(after.taxes))):
        old_tax = before.taxes[i] if i < len(before.taxes) else VisionTax()
        new_tax = after.taxes[i] if i < len(after.taxes) else VisionTax()
        pairs.append((f"tax {i + 1} rate", old_tax.rate_percent, new_tax.rate_percent))
        pairs.append((f"tax {i + 1} amount", old_tax.amount, new_tax.amount))
    return [Change(name, text(old), text(new)) for name, old, new in pairs if old != new]


_LINE_PARTS = (
    ("qty", "quantity"),
    ("unit_price", "unit price"),
    ("amount", "amount"),
    ("tax_category", "tax category"),
)


def eligible(verdict: str, failures: Sequence[str]) -> bool:
    """Recovery may clear a review, or a flag whose every failure is arithmetic."""
    return verdict == "review" or (
        verdict == "flag" and bool(failures) and set(failures) <= ARITHMETIC
    )


def next_step(
    decision: Decision, tried: set[tuple[Tool, str | None]]
) -> tuple[Tool, str | None] | None:
    """The fixed rules: which tool to try next, or None when none applies."""
    if "vendor_name" in decision.unconfirmed and ("vendor_lookup", "vendor_name") not in tried:
        return "vendor_lookup", "vendor_name"
    for name in _KEY_FIELDS:
        if name in decision.unconfirmed and ("reread_field", name) not in tried:
            return "reread_field", name
    needs_amounts = (
        decision.unreadable
        or bool(_AMOUNT_FIELDS & set(decision.unconfirmed))
        or bool(set(decision.failures) & ARITHMETIC)
    )
    if needs_amounts and ("reread_amounts", None) not in tried:
        return "reread_amounts", None
    return None


def recover(
    read: VisionFields,
    lines: list[OcrLine],
    context: CheckContext,
    *,
    page: Path,
    regions: RegionReader,
) -> Recovery:
    original = decide(read, lines, context)
    current_read, current_lines, decision = read, lines, original
    steps: list[Step] = []
    tried: set[tuple[Tool, str | None]] = set()
    amounts_backed = False
    while len(steps) < MAX_STEPS and eligible(decision.verdict, decision.failures):
        step = next_step(decision, tried)
        if step is None:
            break
        tried.add(step)
        tool, name = step
        if tool == "vendor_lookup":
            current_read, outcome = _vendor_lookup(current_read, current_lines, context)
        elif tool == "reread_field":
            assert name is not None
            current_lines, outcome = _reread_field(name, current_lines, page, regions)
        else:
            current_read, current_lines, outcome = _reread_amounts(
                current_read, current_lines, page, regions
            )
            amounts_backed = outcome == _BACKED
        steps.append(Step(tool, name, outcome))
        decision = decide(current_read, current_lines, context)
        if decision.verdict == "accept":
            return Recovery(True, tuple(steps), current_read, current_lines, decision)
    # Not a tax alone: on correct pages our tax rule can disagree with a vendor's rounding.
    printed_error = amounts_backed and bool(
        set(decision.failures) & (ARITHMETIC - {"tax_mismatch"})
    )
    return Recovery(False, tuple(steps), read, lines, original, printed_error)


def _name_key(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def _prints(name: str, lines: Sequence[OcrLine]) -> bool:
    """OCR reads exactly this name as a line of its own, not inside a longer name: a page
    from "Ninefold IT Support Co" does not print the known "Ninefold IT Support"."""
    key = _name_key(name)
    return any(_name_key(normalize_vendor_name(line.text) or "") == key for line in lines)


def _vendor_lookup(
    read: VisionFields, lines: Sequence[OcrLine], context: CheckContext
) -> tuple[VisionFields, str]:
    seen = (normalize_vendor_name(read.vendor_name) or "").casefold()
    matches = [
        known
        for known in sorted(context.known_vendors)
        if _prints(known, lines)
        and SequenceMatcher(None, seen, known.casefold()).ratio() >= VENDOR_SIMILARITY
    ]
    if len(matches) != 1:
        return read, "no single known vendor printed on the page matches the reading"
    return (
        read.model_copy(update={"vendor_name": matches[0]}),
        f"known vendor printed on the page: {matches[0]}",
    )


def _page_width(lines: Sequence[OcrLine]) -> int:
    return max((line.bbox[2] for line in lines), default=0) + 40


def _merge(lines: Sequence[OcrLine], region: Sequence[OcrLine], box: Box | None) -> list[OcrLine]:
    """The page's lines with those inside ``box`` replaced by the region's own reading."""
    if box is None:
        return list(region)
    return [line for line in lines if not _inside(line, box)] + list(region)


def _reread_field(
    name: str, lines: list[OcrLine], page: Path, regions: RegionReader
) -> tuple[list[OcrLine], str]:
    labelled = labelled_lines(name, lines)
    box: Box | None = None
    if labelled:
        _, y0, _, y1 = labelled[0].bbox
        pad = (y1 - y0) // 2
        box = (0, max(0, y0 - pad), _page_width(lines), y1 + pad)
    region = regions.ocr(page, box)
    if not region:
        return lines, "the enlarged re-read found no text"
    where = "the labelled row" if box else "the whole page"
    return _merge(lines, region, box), f"OCR re-read {where}, enlarged"


def _inside(line: OcrLine, box: Box | None) -> bool:
    if box is None:
        return True
    x0, y0, x1, y1 = box
    return (
        x0 <= (line.bbox[0] + line.bbox[2]) / 2 <= x1
        and y0 <= (line.bbox[1] + line.bbox[3]) / 2 <= y1
    )


def _reread_amounts(
    read: VisionFields, lines: list[OcrLine], page: Path, regions: RegionReader
) -> tuple[VisionFields, list[OcrLine], str]:
    rows = [line for line in lines if _HAS_AMOUNT.search(line.text)]
    box: Box | None = None
    if rows:
        top = min(line.bbox[1] for line in rows)
        bottom = max(line.bbox[3] for line in rows)
        pad = max(line.bbox[3] - line.bbox[1] for line in rows)
        box = (0, max(0, top - pad), _page_width(lines), bottom + pad)
    region = regions.ocr(page, box)
    merged = _merge(lines, region, box) if region else lines
    second = regions.vision(page, box)
    if not second.line_items:
        return read, merged, "the second reading found no line items"
    update: dict[str, object] = {"line_items": second.line_items, "taxes": second.taxes}
    for name in ("subtotal", "shipping", "discount", "total"):
        if getattr(second, name) is not None:
            update[name] = getattr(second, name)
    candidate = read.model_copy(update=update)
    refusal = _unbacked(read, candidate, [line for line in merged if _inside(line, box)])
    if refusal:
        return read, merged, refusal
    return candidate, merged, _BACKED


def _unbacked(first: VisionFields, second: VisionFields, shown: Sequence[OcrLine]) -> str | None:
    """Why OCR does not back the second reading, or None when it does.

    The second reading is kept only when it passes the checks, so any value OCR does not
    hold it to is a value a bad page could be bent through. Every amount it uses must be
    printed in the region, as often as it uses it, and every amount printed there must be
    one it uses (a dropped line leaves its amount unused). The number of lines and their
    tax categories stay as first read; a quantity may change only from unread to one OCR
    prints. Every tax the first reading found at a rate stays a tax at that rate, and a new
    rate must be printed.
    """
    if first.line_items and len(second.line_items) != len(first.line_items):
        return "the second reading has a different number of lines"
    text = " ".join(line.text for line in shown)
    for i, new in enumerate(second.line_items):
        old = first.line_items[i] if first.line_items else VisionLine()
        if new.tax_category != old.tax_category:
            return "the second reading changes a line's tax category"
        if new.qty != old.qty and not (old.qty is None and _prints_number(new.qty, text)):
            return "the second reading changes a quantity OCR does not read"
    # A tax the first reading found at a real rate stays a tax at that rate: relabelled as
    # shipping, a wrong tax amount would escape the tax check. A line read without a rate
    # (freight "FRT", merchandise "MDSE") may be read again as what it is.
    first_rates = Counter(tax.rate_percent for tax in first.taxes if tax.rate_percent)
    second_rates = Counter(tax.rate_percent for tax in second.taxes if tax.rate_percent)
    if first_rates - second_rates:
        return "the second reading drops a tax the first reading found"
    for rate in second_rates - first_rates:
        if not _prints_rate(rate, text):
            return "the second reading adds a tax rate OCR does not read"
    used = Counter(
        abs(cents)
        for dollars in _money_values(second)
        if (cents := dollars_to_cents(dollars)) is not None and cents != 0
    )
    printed = Counter({abs(c): n for c, n in printed_amounts(shown).items() if c != 0})
    if used - printed:
        return "OCR does not read every amount the second reading uses"
    if set(printed) - set(used):
        return "OCR reads an amount in the block that the second reading leaves out"
    return None


def _money_values(read: VisionFields) -> list[float | None]:
    values: list[float | None] = []
    for line in read.line_items:
        values += [line.unit_price, line.amount]
    values += [tax.amount for tax in read.taxes]
    values += [read.subtotal, read.shipping, read.discount, read.total]
    return values


def _prints_number(value: int | None, text: str) -> bool:
    pattern = rf"(?<![\w.,$]){value}(?![\w%]|[.,]\d)"  # a whole number, not part of an amount
    return value is not None and re.search(pattern, text) is not None


def _prints_rate(rate: float | None, text: str) -> bool:
    if rate is None:
        return False
    shown = f"{Decimal(repr(rate)).normalize():f}"
    return re.search(rf"(?<![\d.]){re.escape(shown)}(?:\.0+)?\s*%", text) is not None
