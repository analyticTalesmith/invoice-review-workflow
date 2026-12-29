"""Read an invoice page with a local vision model through Instructor.

The model copies text fields as printed and returns amounts as numbers, which this module
turns into integer cents. Asked to copy amounts as text, the 4B model returns none at all
on pages that print them without a currency sign; as numbers it reads them exactly. No
money arithmetic depends on the model: the checks recompute every sum in integer cents.
Ollama serves the model through its OpenAI-compatible endpoint, and Instructor validates
the reply against ``VisionFields``.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field

# Loopback, plus the name Docker Desktop gives this same machine inside a container
# (ADR 0013). Page images never leave the machine.
# host.docker.internal (Docker) and host.k3d.internal (k3d) both name this machine.
_OLLAMA_HOSTS = frozenset(
    {"localhost", "127.0.0.1", "::1", "host.docker.internal", "host.k3d.internal"}
)

PROMPT = """Read this invoice image and return the fields below.
- Copy text exactly as printed. Do not correct spelling, digits or dates.
- Dates: convert to YYYY-MM-DD from the printed day, month and year, even if the date
  cannot exist (for example February 30 becomes 2026-02-30).
- These are US invoices: a numeric date such as 01/09/2026 is month/day/year
  (January 9, 2026).
- Amounts: numbers in dollars (1,234.56 becomes 1234.56), negative when printed with a
  minus sign or in parentheses.
- line_items: every row of the item table, in order, with quantity, unit price and line
  amount as printed.
- A line's tax_category is "exempt" or "reduced" only when the page marks that line so
  (a symbol, note or tax column that the page explains); otherwise "standard". A tax
  column mark such as Y or T means the line is taxed: "standard".
- taxes: only the tax lines that print a rate, each separately, with its label, its rate
  in percent and its amount.
- shipping: a shipping, freight or delivery charge. discount: a discount, credit or
  allowance taken off before the total, as a positive number.
- Use null for any field that is not printed on the page. Never guess or compute one."""


class VisionLine(BaseModel):
    description: str | None = None
    # An integer, not text: asked for text, the model leaves a printed 1 empty.
    qty: int | None = Field(default=None, description="Quantity, from the quantity column")
    unit_price: float | None = Field(default=None, description="Unit price in dollars")
    amount: float | None = Field(default=None, description="Line amount in dollars")
    tax_category: Literal["standard", "reduced", "exempt"] = "standard"


class VisionTax(BaseModel):
    label: str | None = Field(default=None, description="The tax line's label")
    rate_percent: float | None = Field(default=None, description="Rate in percent, e.g. 6.5")
    amount: float | None = Field(default=None, description="Tax amount in dollars")


class VisionFields(BaseModel):
    vendor_name: str | None = Field(default=None, description="The seller's business name")
    vendor_tax_id: str | None = Field(default=None, description="The seller's tax ID or EIN")
    invoice_number: str | None = Field(default=None, description="Invoice or document number")
    issue_date: str | None = Field(default=None, description="Issue date as YYYY-MM-DD")
    due_date: str | None = Field(default=None, description="Due date as YYYY-MM-DD")
    line_items: list[VisionLine] = Field(default_factory=list[VisionLine])
    subtotal: float | None = Field(default=None, description="Subtotal before tax, in dollars")
    taxes: list[VisionTax] = Field(default_factory=list[VisionTax])
    shipping: float | None = Field(default=None, description="Shipping or freight, in dollars")
    discount: float | None = Field(default=None, description="Discount or credit, in dollars")
    total: float | None = Field(default=None, description="Total amount due, in dollars")


def money_to_cents(printed: str | None) -> int | None:
    """Integer cents from a printed amount: $, USD, commas, a leading or trailing minus,
    or parentheses for a negative. None when the text holds no amount."""
    if not printed:
        return None
    text = printed.strip()
    negative = text.startswith(("-", "(")) or text.endswith("-") or "-$" in text
    match = re.search(r"\d[\d,]*(?:\.\d{1,2})?", text)
    if match is None:
        return None
    try:
        cents = int(Decimal(match.group().replace(",", "")) * 100)
    except InvalidOperation:
        return None
    return -cents if negative else cents


def dollars_to_cents(dollars: float | None) -> int | None:
    """Integer cents from a dollar amount, through its shortest decimal form so that
    binary floating point cannot shift a cent (0.1 is 10 cents, not 9.99...)."""
    if dollars is None:
        return None
    return int((Decimal(repr(dollars)) * 100).to_integral_value())


def _same_text(read: str | None, printed: str | None) -> bool:
    if read is None or printed is None:
        return read is None and printed is None
    return " ".join(read.split()) == " ".join(printed.split())


def score_fields(read: VisionFields, printed: Mapping[str, Any]) -> dict[str, bool]:
    """Whether each key field matches what the page printed (null when not printed)."""
    scores = {
        field: _same_text(getattr(read, field), printed[field])
        for field in ("vendor_name", "vendor_tax_id", "invoice_number", "issue_date", "due_date")
    }
    scores["subtotal_cents"] = dollars_to_cents(read.subtotal) == printed["subtotal_cents"]
    scores["total_cents"] = dollars_to_cents(read.total) == printed["total_cents"]
    return scores


class VisionReader:
    """Send one page image to a vision model and get validated ``VisionFields`` back."""

    def __init__(self, client: Any, model: str) -> None:
        self._client = client
        self._model = model

    def read(self, image_path: Path) -> VisionFields:
        encoded = base64.b64encode(image_path.read_bytes()).decode()
        return self._client.chat.completions.create(
            model=self._model,
            response_model=VisionFields,
            temperature=0,
            reasoning_effort="none",  # Qwen3-VL otherwise thinks until the token cap
            max_tokens=3000,
            max_retries=1,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": PROMPT},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{encoded}"},
                        },
                    ],
                }
            ],
        )


def ollama_base_url(environment: Mapping[str, str]) -> str:
    """The Ollama server's address from ``OLLAMA_BASE_URL``, refused unless it is on this
    machine, plain HTTP, without credentials or a path."""
    url = environment.get("OLLAMA_BASE_URL", "http://localhost:11434")
    parsed = urlparse(url)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in _OLLAMA_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
    ):
        raise ValueError("OLLAMA_BASE_URL must be a plain HTTP address on this machine")
    return url.rstrip("/")


def ollama_client() -> Any:
    """An Instructor client for the local Ollama server (structured output via JSON schema)."""
    import os

    import instructor
    from openai import OpenAI

    base_url = f"{ollama_base_url(os.environ)}/v1"
    return instructor.from_openai(
        OpenAI(base_url=base_url, api_key="ollama"), mode=instructor.Mode.JSON_SCHEMA
    )
