"""Parse the pilot's clean OCR lines and retain source regions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from invoice_processing.schemas import Evidence, Extraction, InvoiceFields, InvoiceTax


@dataclass(frozen=True)
class OcrLine:
    text: str
    page: int
    bbox: tuple[int, int, int, int]
    confidence: float


_MONEY = r"(?:\$\s*)?([0-9,O,o]+\.\d{2})"


def _money_cents(value: str) -> int:
    normalized = value.replace(",", "").replace("O", "0").replace("o", "0")
    return int(Decimal(normalized) * 100)


def _record_evidence(evidence: dict[str, Evidence], key: str, line: OcrLine) -> None:
    evidence[key] = Evidence(
        quote=line.text, page=line.page, bbox=line.bbox, confidence=line.confidence
    )


def extract_line_item(lines: list[OcrLine], evidence: dict[str, Evidence]) -> tuple[int, int, int]:
    """Read quantity, unit price, and amount from joined or column-split OCR lines."""
    combined_pattern = r"Synthetic office supplies\s+(\d+)\s+" + _MONEY + r"\s+" + _MONEY
    for line in lines:
        match = re.search(combined_pattern, line.text, re.IGNORECASE)
        if match:
            for key in ("quantity", "unit_price_cents", "line_item_amount_cents"):
                _record_evidence(evidence, key, line)
            return int(match.group(1)), _money_cents(match.group(2)), _money_cents(match.group(3))

    description = next(
        (
            line
            for line in lines
            if re.search(r"Synthetic office supplies", line.text, re.IGNORECASE)
        ),
        None,
    )
    if description is None:
        raise ValueError("Required invoice field not found: line_item_amount_cents")

    description_center_y = (description.bbox[1] + description.bbox[3]) / 2
    row_tolerance = max(32, (description.bbox[3] - description.bbox[1]) * 1.5)
    row_lines = sorted(
        (
            line
            for line in lines
            if line is not description
            and abs((line.bbox[1] + line.bbox[3]) / 2 - description_center_y) <= row_tolerance
        ),
        key=lambda line: line.bbox[0],
    )
    quantity_line = next((line for line in row_lines if re.fullmatch(r"\d+", line.text)), None)
    price_lines = [line for line in row_lines if re.fullmatch(_MONEY, line.text)]
    if quantity_line is None or len(price_lines) < 2:
        raise ValueError("Required invoice field not found: line_item_amount_cents")

    unit_price_line, amount_line = price_lines[:2]
    quantity = int(quantity_line.text)
    unit_price_match = re.fullmatch(_MONEY, unit_price_line.text)
    amount_match = re.fullmatch(_MONEY, amount_line.text)
    if unit_price_match is None or amount_match is None:
        raise ValueError("Required invoice field not found: line_item_amount_cents")
    unit_price = _money_cents(unit_price_match.group(1))
    amount = _money_cents(amount_match.group(1))
    _record_evidence(evidence, "quantity", quantity_line)
    _record_evidence(evidence, "unit_price_cents", unit_price_line)
    _record_evidence(evidence, "line_item_amount_cents", amount_line)
    return quantity, unit_price, amount


def extract_invoice(lines: list[OcrLine]) -> Extraction:
    """Extract supported fields from the clean pilot's printed labels."""
    evidence: dict[str, Evidence] = {}

    def find(pattern: str, key: str) -> re.Match[str]:
        for line in lines:
            match = re.search(pattern, line.text, re.IGNORECASE)
            if match:
                _record_evidence(evidence, key, line)
                return match
        raise ValueError(f"Required invoice field not found: {key}")

    vendor_line = next((line for line in lines if "(SYNTHETIC)" in line.text), None)
    if vendor_line is None:
        raise ValueError("Required invoice field not found: vendor_name")
    evidence["vendor_name"] = Evidence(
        quote=vendor_line.text,
        page=vendor_line.page,
        bbox=vendor_line.bbox,
        confidence=vendor_line.confidence,
    )
    vendor_name = vendor_line.text
    invoice_number = find(r"Invoice\s*#:\s*([A-Z0-9-]+)", "invoice_number").group(1)
    issue_date = find(r"Issue date:\s*(\d{4}-\d{2}-\d{2})", "issue_date").group(1)
    due_date = find(r"Due date:\s*(\d{4}-\d{2}-\d{2})", "due_date").group(1)
    subtotal = _money_cents(find(r"Subtotal\s+" + _MONEY, "subtotal_cents").group(1))
    quantity, unit_price, line_amount = extract_line_item(lines, evidence)
    tax_match = find(r"Sales tax\s*\((\d+)%\)\s*" + _MONEY, "taxes")
    tax = InvoiceTax(
        label="Sales tax",
        rate_percent=int(tax_match.group(1)),
        amount_cents=_money_cents(tax_match.group(2)),
    )
    shipping = _money_cents(find(r"Shipping\s+" + _MONEY, "shipping_cents").group(1))
    discount = _money_cents(find(r"Discount\s+" + _MONEY, "discount_cents").group(1))
    total = _money_cents(find(r"Total\s*\(USD\)\s*" + _MONEY, "total_cents").group(1))
    return Extraction(
        fields=InvoiceFields(
            vendor_name=vendor_name,
            invoice_number=invoice_number,
            issue_date=issue_date,
            due_date=due_date,
            subtotal_cents=subtotal,
            quantity=quantity,
            unit_price_cents=unit_price,
            line_item_amount_cents=line_amount,
            taxes=[tax],
            shipping_cents=shipping,
            discount_cents=discount,
            total_cents=total,
        ),
        evidence=evidence,
    )
