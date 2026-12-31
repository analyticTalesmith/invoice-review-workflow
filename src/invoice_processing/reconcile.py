"""Combine the two readers: the vision model says what each field is, OCR confirms that
exactly those characters are printed and says where.

A field OCR also read, next to its own label or no label, is ``confirmed`` and carries
the OCR line as evidence. Otherwise it is ``unconfirmed``, with a reason: OCR did not read
it, or the nearest label before it belongs to another field (a "Subtotal" amount read as
the total). That catches the vision model filling a field the page does not print with
nearby text. A field the vision model reports as not printed is ``absent``.

A vendor name must be a printed line of its own: found only inside a longer line, it may be
a shortened reading of a lookalike's name, so it is ``unconfirmed``.

When OCR cannot find the vision model's subtotal or total but reads another amount under
that field's own label, the readers disagree: the reading keeps both values (ADR 0011).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from invoice_processing.extraction import OcrLine
from invoice_processing.schemas import Evidence
from invoice_processing.vision import VisionFields, dollars_to_cents, money_to_cents

Status = Literal["confirmed", "unconfirmed", "absent"]
PART_OF_LINE = "part of a longer line"  # why a vendor name inside a longer one is not confirmed

_NUMBER_LABELS = frozenset(
    ("invoice", "inv", "inv.", "no", "no.", "number", "#", "ref", "ref.", "doc", "document")
)
_TAX_ID_LABELS = frozenset(("ein", "fein", "tin", "federal", "tax", "id", "id#", "#"))
_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_AMOUNT = re.compile(r"\(?-?(?:USD\s?)?\$?\s?\d[\d,]*\.\d{2}-?\)?")


@dataclass(frozen=True)
class FieldReading:
    field: str
    value: str | int | None
    status: Status
    evidence: Evidence | None
    reason: str | None = None
    ocr_value: int | None = None  # OCR's own reading, when the readers disagree


def _strip_labels(text: str, labels: frozenset[str]) -> str:
    tokens = text.split()
    while len(tokens) > 1 and tokens[0].lower().rstrip(":") in labels:
        tokens.pop(0)
    return " ".join(tokens)


def _digit_o_to_zero(text: str) -> str:
    """Read o/O as 0 where it touches a digit (or another such o), so 'FPWo8109' becomes
    'FPW08109' while a letter O inside a prefix such as 'QOG' stays."""
    chars = list(text)
    changed = True
    while changed:
        changed = False
        for index, char in enumerate(chars):
            if char not in "oO":
                continue
            neighbours = chars[max(0, index - 1) : index] + chars[index + 1 : index + 2]
            if any(n.isdigit() for n in neighbours):
                chars[index] = "0"
                changed = True
    return "".join(chars)


def normalize_vendor_name(read: str | None) -> str | None:
    """The name alone: whitespace collapsed, and anything after a dash or bar separator
    dropped, as letterheads print 'Name — street, city'."""
    if read is None:
        return None
    return re.split(r"\s[—–|]\s", " ".join(read.split()), maxsplit=1)[0]


def _name_key(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def is_name_line(name: str, text: str) -> bool:
    """Whether this printed line is exactly this vendor name, with or without the address a
    letterhead prints after it: "Ninefold IT Support Co" is not "Ninefold IT Support"."""
    return _name_key(normalize_vendor_name(text) or "") == _name_key(name)


def normalize_invoice_number(read: str | None) -> str | None:
    """Strip a leading label and read o/O beside a digit as 0. Known limit: a prefix that
    really ends in the letter O ("AO00000") is changed too, as it looks the same as a
    misread 0; no generated vendor uses one."""
    if read is None:
        return None
    number = _strip_labels(read, _NUMBER_LABELS)
    if all(token.lower().rstrip(":") in _NUMBER_LABELS for token in number.split()):
        return None  # only a label: the page prints no number after it
    return _digit_o_to_zero(number)


def normalize_tax_id(read: str | None) -> str | None:
    """Tax IDs are digits and a hyphen, so every o/O is a misread 0. A malformed ID is
    otherwise kept as printed: catching it is the checker's job."""
    if read is None:
        return None
    return re.sub("[oO]", "0", _strip_labels(read, _TAX_ID_LABELS))


def date_renderings(iso: str) -> list[str]:
    """Every way the templates print a YYYY-MM-DD date, impossible dates included."""
    try:
        year, month, day = (int(part) for part in iso.split("-"))
        name = _MONTHS[month - 1]
    except ValueError, IndexError:
        return [iso]
    return [
        iso,
        f"{month:02d}/{day:02d}/{year}",
        f"{name} {day:02d}, {year}",
        f"{day:02d} {name[:3]} {year}",
    ]


# Label words that name a field, matched in the text before a value. "Ref" names the PO in
# one layout and the invoice number in another, so it names neither; "Net" is left out
# because "Net 30" means payment terms. A bare "due" comes before a date ("Due 04/01/2026")
# or an amount ("Net due $500.00"), so it fits either: see ``_names``.
_LABELS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    # Longer alternatives first: at one position a regex takes the first that matches.
    (name, re.compile(pattern, re.IGNORECASE))
    for name, pattern in (
        ("subtotal", r"sub-?\s?total|\bmdse\b"),
        (
            "total",
            r"total\s+(?:credit|due)|amount\s+(?:now\s+)?due|balance\s+due|please\s+pay"
            r"|\bsum\s+of\b|\bthis\s+invoice\b(?!\s+was)|\btotal\b",
        ),
        ("line_amount", r"line\s+total|ext\.?\s+price"),
        ("tax_id", r"federal\s+tax\s+id|tax\s*id|\bf?ein\b|\btin\b"),
        ("tax", r"\btax\b(?!\s*id)"),
        ("shipping", r"shipping\s*&\s*handling|\bshipping\b|\bfreight\b|\bfrt\b|\bdelivery\b"),
        ("discount", r"discount\s+allowed|less\s+discount|discount|\ballow\b|\bcredit\b"),
        ("due_date", r"due\s+date|payable\s+(?:by|on)|\bpay\s+by\b|later\s+than"),
        ("due", r"\bdue\b"),
        (
            "issue_date",
            r"date\s+of\s+issue|invoice\s+date|bill\s+date|\bissued\s+on\b|\bdated\b|\bdate\b",
        ),
        ("ship_date", r"\bship(?:ped)?\s+date\b|dispatch(?:ed)?(?:\s+date)?|\bshipped\b|\bsent\b"),
        ("invoice_number", r"invoice\s*(?:number|no\.?|#)|\binv\.?\s*no\.?|\bdoc\b|\bno\.(?=\s)"),
        ("po", r"purchase\s+order|your\s+po|\bp\.?\s?o\.?\s*(?:number|#)?(?=[\s:]|$)"),
        ("terms", r"payment\s+terms|\bterms\b|\bnet\s+\d+"),
    )
)
_FIELD_LABEL = {
    "vendor_tax_id": "tax_id",
    "invoice_number": "invoice_number",
    "issue_date": "issue_date",
    "due_date": "due_date",
    "subtotal_cents": "subtotal",
    "total_cents": "total",
}
# A street address, a ZIP code, or a web or email address: printed near the name, not it.
_ADDRESS = re.compile(r"^\d+\s+[A-Za-z]|\b[A-Z]{2}\s+\d{5}(?:-\d{4})?\b|@|^\S+\.[A-Za-z]{2,}$")

Finder = Callable[[str], int | None]


def _names(label: str, field: str) -> bool:
    """Whether a label found before a value may be this key field's own."""
    return label == _FIELD_LABEL[field] or (label == "due" and field in ("due_date", "total_cents"))


def _label_before(text: str) -> str | None:
    """The label nearest the end of ``text``; on a tie, the longer one ("Amount due"
    over "due", "Due date" over "date")."""
    best: tuple[int, int, str] | None = None
    for name, pattern in _LABELS:
        for match in pattern.finditer(text):
            key = (match.end(), match.end() - match.start(), name)
            if best is None or key[:2] > best[:2]:
                best = key
    return best[2] if best else None


def _spaced(value: str) -> re.Pattern[str]:
    """Match ``value`` with any whitespace between its characters."""
    return re.compile(r"\s*".join(re.escape(c) for c in "".join(value.split())), re.IGNORECASE)


def _text_find(value: str) -> Finder:
    pattern = _spaced(value)
    return lambda text: m.start() if (m := pattern.search(text)) else None


def _identifier_find(value: str, ocr_normalize: Callable[[str], str]) -> Finder:
    # Both normalizations replace characters one for one, so positions carry over.
    pattern = _spaced(value)
    return lambda text: m.start() if (m := pattern.search(ocr_normalize(text))) else None


def _date_find(value: str) -> Finder:
    patterns = [_spaced(rendering) for rendering in date_renderings(value)]

    def find(text: str) -> int | None:
        starts = [m.start() for p in patterns if (m := p.search(text))]
        return min(starts) if starts else None

    return find


def _money_find(cents: int) -> Finder:
    return lambda text: next(
        (m.start() for m in _AMOUNT.finditer(text) if money_to_cents(m.group()) == cents), None
    )


def _wrapped_pairs(lines: Sequence[OcrLine]) -> list[OcrLine]:
    """Each line joined with the line it wraps onto: the nearest line just below it that
    overlaps it horizontally. OCR splits values that a narrow column wraps."""
    pairs: list[OcrLine] = []
    for line in lines:
        x0, y0, x1, y1 = line.bbox
        below = [
            other
            for other in lines
            if other.bbox[0] < x1
            and other.bbox[2] > x0
            and other is not line
            and -0.5 * (y1 - y0) <= other.bbox[1] - y1 <= 0.75 * (y1 - y0)
        ]
        if below:
            nxt = min(below, key=lambda other: other.bbox[1])
            pairs.append(
                OcrLine(
                    text=f"{line.text} {nxt.text}",
                    page=line.page,
                    bbox=(min(x0, nxt.bbox[0]), y0, max(x1, nxt.bbox[2]), nxt.bbox[3]),
                    confidence=min(line.confidence, nxt.confidence),
                )
            )
    return pairs


def _nearest_label(line: OcrLine, start: int, lines: Sequence[OcrLine]) -> str | None:
    """The label for a value: the text before it in its own line, when there is any (an
    unknown label such as "Ref." still counts, and stops the search); else the nearest
    line to its left in the same row, or just above it, if that line is a bare label
    (no digits), since a line with digits holds a value of its own."""
    prefix = line.text[:start]
    if any(c.isalnum() for c in prefix):
        return _label_before(prefix)
    x0, y0, x1, y1 = line.bbox
    height, center = y1 - y0, (y0 + y1) / 2
    left = [
        other
        for other in lines
        if x0 - 15 * height <= other.bbox[2] <= x0 + 5
        and abs((other.bbox[1] + other.bbox[3]) / 2 - center) < height / 2
    ]
    if left:
        nearest = max(left, key=lambda other: other.bbox[2])
        if not any(c.isdigit() for c in nearest.text):
            label = _label_before(nearest.text)
            if label:
                return label
    above = [
        other
        for other in lines
        if other is not line
        and -0.5 * height <= y0 - other.bbox[3] <= 1.5 * height  # boxes overlap a little
        and other.bbox[0] < x1
        and other.bbox[2] > x0
    ]
    if above:
        nearest = max(above, key=lambda other: other.bbox[3])
        if not any(c.isdigit() for c in nearest.text):
            return _label_before(nearest.text)
    return None


def _reading(
    field: str, value: str | int | None, find: Finder | None, lines: Sequence[OcrLine]
) -> FieldReading:
    if value is None or find is None:
        return FieldReading(field, None, "absent", None)
    ordered = sorted(lines, key=lambda line: (line.bbox[1], line.bbox[0]))
    inside_longer: Evidence | None = None
    for line in [*ordered, *_wrapped_pairs(ordered)]:
        start = find(line.text)
        if start is None:
            continue
        evidence = Evidence(
            quote=line.text, page=line.page, bbox=line.bbox, confidence=line.confidence
        )
        if field == "vendor_name" and isinstance(value, str) and _ADDRESS.search(value):
            return FieldReading(field, value, "unconfirmed", evidence, "looks like an address")
        if field == "vendor_name" and not is_name_line(str(value), line.text):
            inside_longer = inside_longer or evidence
            continue
        label = _nearest_label(line, start, ordered)
        if label is not None and field in _FIELD_LABEL and not _names(label, field):
            return FieldReading(field, value, "unconfirmed", evidence, f"labelled {label}")
        return FieldReading(field, value, "confirmed", evidence)
    if inside_longer is not None:
        return FieldReading(field, value, "unconfirmed", inside_longer, PART_OF_LINE)
    return FieldReading(field, value, "unconfirmed", None, "not read by OCR")


def _ocr_amount(field: str, lines: Sequence[OcrLine]) -> tuple[int, OcrLine] | None:
    """The first amount OCR reads next to this field's own label, and its line. A bare "due"
    does not count: with no value to match, a late fee after a due date would pass for it."""
    ordered = sorted(lines, key=lambda line: (line.bbox[1], line.bbox[0]))
    for line in ordered:
        for match in _AMOUNT.finditer(line.text):
            cents = money_to_cents(match.group())
            if (
                cents is not None
                and _nearest_label(line, match.start(), ordered) == (_FIELD_LABEL[field])
            ):
                return cents, line
    return None


def _disagreement(reading: FieldReading, lines: Sequence[OcrLine]) -> FieldReading:
    """An amount OCR could not find, where OCR reads another amount under the same label:
    the field is printed, and the two readers disagree on it."""
    if reading.reason != "not read by OCR" or reading.field not in _AMOUNT_FIELDS:
        return reading
    found = _ocr_amount(reading.field, lines)
    if found is None:
        return reading
    cents, line = found
    evidence = Evidence(quote=line.text, page=line.page, bbox=line.bbox, confidence=line.confidence)
    return FieldReading(
        reading.field, reading.value, "unconfirmed", evidence, "readers disagree", cents
    )


_AMOUNT_FIELDS = ("subtotal_cents", "total_cents")


def reconcile(read: VisionFields, lines: Sequence[OcrLine]) -> dict[str, FieldReading]:
    """One reading per key field: the vision model's value, checked against OCR."""
    vendor = normalize_vendor_name(read.vendor_name)
    tax_id = normalize_tax_id(read.vendor_tax_id)
    number = normalize_invoice_number(read.invoice_number)
    subtotal = dollars_to_cents(read.subtotal)
    total = dollars_to_cents(read.total)
    candidates: list[tuple[str, str | int | None, Finder | None]] = [
        ("vendor_name", vendor, _text_find(vendor) if vendor else None),
        (
            "vendor_tax_id",
            tax_id,
            _identifier_find(tax_id, lambda t: re.sub("[oO]", "0", t)) if tax_id else None,
        ),
        ("invoice_number", number, _identifier_find(number, _digit_o_to_zero) if number else None),
        ("issue_date", read.issue_date, _date_find(read.issue_date) if read.issue_date else None),
        ("due_date", read.due_date, _date_find(read.due_date) if read.due_date else None),
        ("subtotal_cents", subtotal, _money_find(subtotal) if subtotal is not None else None),
        ("total_cents", total, _money_find(total) if total is not None else None),
    ]
    return {
        field: _disagreement(_reading(field, value, find, lines), lines)
        for field, value, find in candidates
    }


def labelled_lines(field: str, lines: Sequence[OcrLine]) -> list[OcrLine]:
    """The lines that end in a label for this key field ("Total $263.00" for the total), in
    reading order. Empty for the vendor name, which has no label."""
    if field not in _FIELD_LABEL:
        return []
    labels = {_FIELD_LABEL[field]}
    if field == "due_date":
        labels.add("due")
    ordered = sorted(lines, key=lambda line: (line.bbox[1], line.bbox[0]))
    return [line for line in ordered if _label_before(line.text) in labels]


def _amounts_in(line: OcrLine) -> list[int]:
    """The amounts OCR reads in one line, in cents. Part of a longer number, such as a date
    printed 03.12.2026, is not an amount, and neither is a rate such as 4.75%."""
    amounts: list[int] = []
    for match in _AMOUNT.finditer(line.text):
        inside = re.search(r"\d\.?$", line.text[: match.start()]) or re.match(
            r"\.?\d|\s*%", line.text[match.end() :]
        )
        cents = money_to_cents(match.group())
        if not inside and cents is not None:
            amounts.append(cents)
    return amounts


def printed_amounts(lines: Sequence[OcrLine]) -> Counter[int]:
    """Every amount OCR reads in these lines, in cents, counted as often as it is printed."""
    return Counter(cents for line in lines for cents in _amounts_in(line))


@dataclass(frozen=True)
class PrintedAmount:
    cents: int
    text: str  # as OCR reads it, with the words on its row: "Deposit received -$626.69"
    bbox: tuple[int, int, int, int]


def _row_text(line: OcrLine, lines: Sequence[OcrLine]) -> str:
    """The line's text, with the nearest text to its left on the same row when the line
    holds no words of its own."""
    if any(c.isalpha() for c in line.text):
        return line.text
    height, center = line.bbox[3] - line.bbox[1], (line.bbox[1] + line.bbox[3]) / 2
    left = [
        other
        for other in lines
        if other.bbox[2] <= line.bbox[0] + 5
        and abs((other.bbox[1] + other.bbox[3]) / 2 - center) < height / 2
        and any(c.isalpha() for c in other.text)
    ]
    if not left:
        return line.text
    return f"{max(left, key=lambda other: other.bbox[2]).text} {line.text}"


def amounts_not_in(used: set[int], lines: Sequence[OcrLine]) -> list[PrintedAmount]:
    """Every amount OCR reads that is neither zero nor in ``used`` (cents, without a sign),
    each once, in reading order."""
    found: dict[int, PrintedAmount] = {}
    for line in sorted(lines, key=lambda line: (line.bbox[1], line.bbox[0])):
        for cents in _amounts_in(line):
            if cents and abs(cents) not in used:
                found.setdefault(
                    abs(cents), PrintedAmount(cents, _row_text(line, lines), line.bbox)
                )
    return list(found.values())


# "Net 30", "NET30" or "net 30 days", but not an amount such as "Net 250.00" or "Net 1,250".
_NET_DAYS = re.compile(r"\bnet\s*(\d{1,3})(?![\d%]|[.,]\d)", re.IGNORECASE)


def printed_terms_days(lines: Sequence[OcrLine]) -> int | None:
    """The days in the payment terms OCR reads ("Net 30" is 30), or None when the page
    prints none, or prints two that differ."""
    found = {int(match.group(1)) for line in lines for match in _NET_DAYS.finditer(line.text)}
    return found.pop() if len(found) == 1 else None
