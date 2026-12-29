"""Typed records shared by the invoice pilot modules."""

from pydantic import BaseModel, ConfigDict


class InvoiceTax(BaseModel):
    label: str
    rate_percent: int
    amount_cents: int


class InvoiceFields(BaseModel):
    vendor_name: str
    invoice_number: str
    issue_date: str
    due_date: str
    currency: str = "USD"
    subtotal_cents: int
    quantity: int
    unit_price_cents: int
    line_item_amount_cents: int
    taxes: list[InvoiceTax]
    shipping_cents: int
    discount_cents: int
    total_cents: int


class Evidence(BaseModel):
    quote: str
    page: int
    bbox: tuple[int, int, int, int]
    confidence: float


class Extraction(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    fields: InvoiceFields
    evidence: dict[str, Evidence]


class Classification(BaseModel):
    verdict: str
    reasons: list[str]
    failed_checks: list[str]
