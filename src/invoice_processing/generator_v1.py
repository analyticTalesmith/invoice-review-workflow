"""Seeded generator v1: a 24-template catalog crossed with clarity and scan conditions.

Each invoice is built in integer cents, then at most one arithmetic error is injected on
purpose. ``fields`` holds what a consistent invoice would say; ``printed_fields`` holds
what the page says. HTML and PDF are clean sources; scan damage is applied to the PNG
only, and field regions are mapped onto the transformed PNG.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import os
import random
import re
import shutil
import zlib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from faker import Faker
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

from invoice_processing.checks import REASON_BY_DETAIL, tax_cents, vendor_key

if TYPE_CHECKING:
    from playwright.sync_api import Browser

GENERATOR_VERSION = "invoice-generator-v1.3"
CLARITY_TIERS = ("clean", "typical", "muddled")
SCAN_CONDITIONS = ("none", "light", "heavy")
ERROR_DETAILS = ("line_amount_mismatch", "line_sum_mismatch", "tax_mismatch", "total_mismatch")
ERROR_FIELDS = {
    "line_amount_mismatch": "line_items",
    "line_sum_mismatch": "subtotal_cents",
    "tax_mismatch": "taxes",
    "total_mismatch": "total_cents",
}
TRICKY_KINDS = (
    "discount",
    "tax_exempt_line",
    "mixed_tax_rates",
    "rounding_half_cent",
    "credit_note",
    "zero_price_line",
    "shipping_and_discount",
)
LINE_COUNTS = {"clean": (1, 6), "typical": (2, 10), "muddled": (3, 16)}
FIRST_ISSUE_DATE = date(2026, 1, 5)
# Letter paper at 150 dpi: an 816 x 1056 CSS-pixel page rendered at 150/96 device scale.
PAGE_CSS = (816, 1056)
DEVICE_SCALE = 150 / 96
REGION_FIELDS_LISTED = ("line_items", "taxes")


@dataclass(frozen=True)
class TemplateSpec:
    """One stable template configuration: a base layout plus a style."""

    id: str
    clarity: str
    split: str
    layout: str
    accent: str
    font: str
    labels: str
    date_format: str
    money_format: str


def _templates(
    clarity: str, plan: Sequence[tuple[str, str, str, str, str, str, str]]
) -> list[TemplateSpec]:
    return [
        TemplateSpec(
            f"{clarity}-{number:02d}",
            clarity,
            split,
            layout,
            accent,
            font,
            labels,
            date_format,
            money_format,
        )
        for number, (split, layout, accent, font, labels, date_format, money_format) in enumerate(
            plan, start=1
        )
    ]


_ARIAL = "Arial, Helvetica, sans-serif"
_GEORGIA = "Georgia, 'Times New Roman', serif"
_VERDANA = "Verdana, Geneva, sans-serif"
_TREBUCHET = "'Trebuchet MS', Arial, sans-serif"
_TIMES = "'Times New Roman', Times, serif"
_COURIER = "'Courier New', Courier, monospace"
_CALIBRI = "Calibri, Carlito, Arial, sans-serif"

# Held-out templates use base layouts that no dev template uses, so they test unseen layouts.
TEMPLATE_CATALOG: tuple[TemplateSpec, ...] = tuple(
    _templates(
        "clean",
        [
            ("dev", "classic", "#1d4ed8", _ARIAL, "standard", "iso", "symbol"),
            ("dev", "classic", "#047857", _GEORGIA, "standard", "us", "symbol"),
            ("dev", "classic", "#334155", _VERDANA, "standard", "long", "plain"),
            ("dev", "banded", "#b45309", _ARIAL, "standard", "us", "symbol"),
            ("dev", "banded", "#7c3aed", _TREBUCHET, "standard", "iso", "code"),
            ("heldout_template", "ledger", "#0f766e", _TIMES, "standard", "long", "symbol"),
            ("heldout_template", "ledger", "#9f1239", _CALIBRI, "standard", "us", "plain"),
            ("heldout_template", "ledger", "#1e3a8a", _GEORGIA, "standard", "iso", "symbol"),
        ],
    )
    + _templates(
        "typical",
        [
            ("dev", "modern", "#2563eb", _ARIAL, "short", "us", "symbol"),
            ("dev", "modern", "#c2410c", _TREBUCHET, "formal", "short", "symbol"),
            ("dev", "modern", "#15803d", _VERDANA, "casual", "long", "plain"),
            ("dev", "letterhead", "#4338ca", _GEORGIA, "formal", "long", "symbol"),
            ("dev", "letterhead", "#be185d", _CALIBRI, "casual", "us", "code"),
            ("heldout_template", "sidebar", "#0e7490", _ARIAL, "short", "short", "symbol"),
            ("heldout_template", "sidebar", "#a16207", _TIMES, "formal", "us", "plain"),
            ("heldout_template", "sidebar", "#6d28d9", _TREBUCHET, "casual", "iso", "symbol"),
        ],
    )
    + _templates(
        "muddled",
        [
            ("dev", "dense", "#991b1b", _ARIAL, "short", "us", "plain"),
            ("dev", "dense", "#1f2937", _VERDANA, "formal", "short", "symbol"),
            ("dev", "dense", "#065f46", _TIMES, "casual", "long", "code"),
            ("dev", "statement", "#1e40af", _CALIBRI, "formal", "us", "symbol"),
            ("dev", "statement", "#78350f", _GEORGIA, "short", "short", "plain"),
            ("dev", "statement", "#4c1d95", _ARIAL, "casual", "long", "symbol"),
            ("heldout_template", "carbon", "#374151", _COURIER, "short", "us", "plain"),
            ("heldout_template", "carbon", "#7f1d1d", _COURIER, "formal", "short", "symbol"),
        ],
    )
)

LABEL_SETS: dict[str, dict[str, str]] = {
    "standard": {
        "tax_id": "Tax ID",
        "number": "Invoice number",
        "issue": "Invoice date",
        "due": "Due date",
        "ship_date": "Ship date",
        "bill_to": "Bill to",
        "ship_to": "Ship to",
        "description": "Description",
        "qty": "Qty",
        "price": "Unit price",
        "amount": "Amount",
        "subtotal": "Subtotal",
        "shipping": "Shipping",
        "discount": "Discount",
        "total": "Total",
        "po": "PO number",
        "terms": "Terms",
    },
    "short": {
        "tax_id": "EIN",
        "number": "Invoice #",
        "issue": "Date",
        "due": "Due",
        "ship_date": "Shipped",
        "bill_to": "Sold to",
        "ship_to": "Deliver to",
        "description": "Item",
        "qty": "Qty",
        "price": "Rate",
        "amount": "Line total",
        "subtotal": "Sub-total",
        "shipping": "Freight",
        "discount": "Less discount",
        "total": "Amount due",
        "po": "Your PO",
        "terms": "Terms",
    },
    "formal": {
        "tax_id": "Federal Tax ID",
        "number": "Inv No.",
        "issue": "Bill Date",
        "due": "Payment Due",
        "ship_date": "Dispatch date",
        "bill_to": "Invoice to",
        "ship_to": "Ship to",
        "description": "Particulars",
        "qty": "Quantity",
        "price": "Price",
        "amount": "Ext. price",
        "subtotal": "Net",
        "shipping": "Delivery",
        "discount": "Discount allowed",
        "total": "Balance due",
        "po": "Purchase order",
        "terms": "Payment terms",
    },
    "casual": {
        "tax_id": "Tax ID",
        "number": "Invoice No",
        "issue": "Date of issue",
        "due": "Pay by",
        "ship_date": "Sent",
        "bill_to": "Billed to",
        "ship_to": "Shipping to",
        "description": "Service / item",
        "qty": "Hrs/Qty",
        "price": "Rate",
        "amount": "Total",
        "subtotal": "Subtotal",
        "shipping": "Shipping & handling",
        "discount": "Credit",
        "total": "Please pay",
        "po": "Ref",
        "terms": "Terms",
    },
}


@dataclass(frozen=True)
class Vendor:
    """A fictional supplier in the fixed vendor list used by reference checks."""

    name: str
    prefix: str
    invoice_type: str
    address: str
    phone: str
    tax_rate_bp: int
    local_rate_bp: int
    terms_days: int
    items: tuple[tuple[str, int, int, str], ...]
    cadence: str | None = None  # "monthly" or "quarterly" for a recurring vendor

    @property
    def tax_id(self) -> str:
        """A well-formed but fictional EIN: the 00 prefix is never issued."""
        return f"00-{zlib.crc32(self.name.encode()) % 10_000_000:07d}"

    @property
    def domain(self) -> str:
        return re.sub(r"[^a-z]", "", self.name.lower().split()[0]) + ".example"


# Invented names; streets are fictional, phone numbers use the reserved 555-01xx range.
VENDORS: tuple[Vendor, ...] = (
    Vendor(
        "Bramblewick Paper & Supply Co.",
        "BW-",
        "physical_goods",
        "418 Tillery Lane\nSalem, OR 97301",
        "(503) 555-0114",
        625,
        125,
        30,
        (
            ("Copy paper, 10-ream case", 3899, 5299, "each"),
            ("Kraft mailers, pack of 50", 1450, 2299, "each"),
            ("Archival file boxes", 899, 1599, "each"),
            ("Gel pens, box of 12", 699, 1199, "each"),
        ),
    ),
    Vendor(
        "Quillmore Office Goods",
        "QOG",
        "physical_goods",
        "77 Fennimore Street, Suite 4\nDayton, OH 45402",
        "(937) 555-0162",
        725,
        150,
        30,
        (
            ("Ergonomic task chair", 18900, 32900, "each"),
            ("Desk organizer set", 1999, 3499, "each"),
            ("Whiteboard markers, 8 ct", 799, 1299, "each"),
            ("Monitor riser", 2950, 4900, "each"),
        ),
    ),
    Vendor(
        "Tinderbox Hardware Supply",
        "TBX-",
        "physical_goods",
        "2290 Quarry Road\nBoise, ID 83702",
        "(208) 555-0137",
        600,
        100,
        15,
        (
            ("Shelf brackets, pair", 450, 1250, "each"),
            ("Wood screws, 1 lb box", 899, 1499, "each"),
            ("LED shop light", 3499, 5999, "each"),
            ("Extension cord, 25 ft", 1899, 2999, "each"),
        ),
    ),
    Vendor(
        "Fernhollow Print Works",
        "FPW",
        "physical_goods",
        "15 Mill Pond Court\nBurlington, VT 05401",
        "(802) 555-0108",
        600,
        100,
        30,
        (
            ("Business cards, 500 ct", 3200, 5400, "each"),
            ("Tri-fold brochures, 250 ct", 11500, 18900, "each"),
            ("Vinyl banner, 3 x 6 ft", 6400, 9800, "each"),
            ("Letterhead, 1,000 sheets", 8900, 12900, "each"),
        ),
    ),
    Vendor(
        "Copperline Electronics Depot",
        "CED-",
        "physical_goods",
        "960 Signal Hill Drive\nTempe, AZ 85281",
        "(480) 555-0191",
        550,
        250,
        45,
        (
            ("USB-C docking station", 12900, 21900, "each"),
            ("Wireless keyboard", 3999, 6999, "each"),
            ("HDMI cable, 6 ft", 899, 1699, "each"),
            ("Surge protector, 8 outlet", 2499, 3999, "each"),
        ),
    ),
    Vendor(
        "Saltmarsh Packaging Co.",
        "SPC",
        "physical_goods",
        "3 Harborline Way\nSavannah, GA 31401",
        "(912) 555-0175",
        700,
        100,
        30,
        (
            ("Corrugated boxes, bundle of 25", 2899, 4599, "each"),
            ("Packing tape, 6 rolls", 1299, 1999, "each"),
            ("Bubble wrap roll, 175 ft", 2499, 3899, "each"),
            ("Shipping labels, 500 ct", 1599, 2799, "each"),
        ),
    ),
    Vendor(
        "Harrowgate Cleaning Services",
        "HCS-",
        "services",
        "512 Linden Row\nMadison, WI 53703",
        "(608) 555-0123",
        550,
        50,
        15,
        (
            ("Office cleaning visit", 9500, 16500, "flat"),
            ("Carpet spot treatment", 4500, 8500, "flat"),
            ("Window washing, interior", 6000, 12000, "flat"),
            ("Cleaning labor", 3800, 5200, "hour"),
        ),
    ),
    Vendor(
        "Ninefold IT Support",
        "NF",
        "services",
        "88 Relay Street, Floor 2\nRaleigh, NC 27601",
        "(919) 555-0156",
        475,
        225,
        30,
        (
            ("Remote support", 8500, 12500, "hour"),
            ("On-site support visit", 14000, 19500, "flat"),
            ("Workstation setup", 6500, 9500, "flat"),
            ("Network health check", 22500, 32500, "flat"),
        ),
    ),
    Vendor(
        "Larchmere Bookkeeping",
        "LB-",
        "services",
        "41 Ledger Court\nLawrence, KS 66044",
        "(785) 555-0102",
        650,
        100,
        15,
        (
            ("Monthly bookkeeping", 45000, 65000, "flat"),
            ("Payroll processing", 9000, 15000, "flat"),
            ("Advisory time", 9500, 14500, "hour"),
            ("Year-end close support", 35000, 55000, "flat"),
        ),
    ),
    Vendor(
        "Bluewren Courier Co.",
        "BWC",
        "services",
        "2204 Depot Avenue\nOmaha, NE 68102",
        "(402) 555-0188",
        550,
        125,
        15,
        (
            ("Same-day local delivery", 2400, 4800, "each"),
            ("Overnight document run", 3900, 6400, "each"),
            ("Pickup surcharge", 900, 1800, "each"),
            ("Courier wait time", 3000, 4500, "hour"),
        ),
    ),
    Vendor(
        "Oakhaven Facilities Maintenance",
        "OFM-",
        "services",
        "670 Groundswell Road\nChattanooga, TN 37402",
        "(423) 555-0149",
        700,
        225,
        30,
        (
            ("HVAC filter service", 12500, 18500, "flat"),
            ("Plumbing repair labor", 8500, 12500, "hour"),
            ("Light fixture replacement", 7500, 11500, "flat"),
            ("Door closer adjustment", 5500, 8500, "flat"),
        ),
    ),
    Vendor(
        "Cinderpath Web Studio",
        "CWS",
        "services",
        "19 Pixel Alley\nAsheville, NC 28801",
        "(828) 555-0131",
        475,
        225,
        30,
        (
            ("Website content update", 7500, 11000, "hour"),
            ("Landing page design", 65000, 95000, "flat"),
            ("Hosting and maintenance", 4900, 9900, "flat"),
            ("Accessibility review", 30000, 45000, "flat"),
        ),
    ),
)

# Vendors that are deliberately absent from the vendor list (reference errors).
UNLISTED_VENDORS: tuple[Vendor, ...] = (
    Vendor(
        "Marrowfield Supply Group",
        "MSG-",
        "physical_goods",
        "903 Tanager Road\nPueblo, CO 81003",
        "(719) 555-0177",
        600,
        100,
        30,
        (
            ("Toner cartridge, black", 6900, 9900, "each"),
            ("Copy paper, 10-ream case", 3999, 5499, "each"),
            ("Label maker tape", 1299, 1899, "each"),
            ("Storage bins, set of 4", 2499, 3999, "each"),
        ),
    ),
    Vendor(
        "Quarrybrook Consulting",
        "QBC",
        "services",
        "54 Fallow Street\nGreeley, CO 80631",
        "(970) 555-0119",
        475,
        225,
        15,
        (
            ("Process review", 12500, 17500, "hour"),
            ("Workshop facilitation", 60000, 90000, "flat"),
            ("Written recommendations", 35000, 50000, "flat"),
            ("Follow-up call", 9500, 12500, "hour"),
        ),
    ),
    Vendor(
        "Thistledown Office Systems",
        "TOS-",
        "physical_goods",
        "1188 Harrow Pike\nCheyenne, WY 82001",
        "(307) 555-0142",
        550,
        150,
        30,
        (
            ("Laminator pouches, 100 ct", 1899, 2999, "each"),
            ("Paper shredder", 14900, 22900, "each"),
            ("Desk lamp", 3499, 5499, "each"),
            ("Binder clips, box of 48", 599, 999, "each"),
        ),
    ),
)

# Vendors that bill the same charges on a regular cadence (history corpus, ADR 0010).
RECURRING_VENDORS: tuple[Vendor, ...] = (
    Vendor(
        "Cobaltline Cloud Services",
        "CCS",
        "services",
        "77 Relay Street, Floor 4\nBoulder, CO 80302",
        "(303) 555-0104",
        290,
        90,
        30,
        (
            ("Team workspace subscription, 25 seats", 22_500, 32_500, "flat"),
            ("Cloud backup, 2 TB", 2_900, 4_900, "flat"),
        ),
        cadence="monthly",
    ),
    Vendor(
        "Harrowgate Property Management",
        "HPM-",
        "services",
        "300 Canal Row\nFort Collins, CO 80524",
        "(970) 555-0128",
        290,
        90,
        15,
        (
            ("Office rent, Suite 300", 185_000, 240_000, "flat"),
            ("Common area maintenance", 12_000, 18_000, "flat"),
        ),
        cadence="monthly",
    ),
    Vendor(
        "Fennick & Lowe Bookkeeping",
        "FLB",
        "services",
        "12 Ledgerwood Court\nLoveland, CO 80537",
        "(970) 555-0145",
        290,
        90,
        30,
        (
            ("Monthly bookkeeping retainer", 65_000, 90_000, "flat"),
            ("Payroll processing", 9_500, 14_500, "flat"),
        ),
        cadence="monthly",
    ),
    Vendor(
        "Tidewell Water & Coffee Service",
        "TWC-",
        "services",
        "5 Spring Hollow Road\nLongmont, CO 80501",
        "(720) 555-0153",
        290,
        90,
        30,
        (
            ("Water cooler rental", 2_900, 3_900, "flat"),
            ("Coffee service plan", 8_900, 12_900, "flat"),
            ("Filter replacement", 1_500, 2_500, "flat"),
        ),
        cadence="monthly",
    ),
    Vendor(
        "Brightmoor Telecom",
        "BMT",
        "services",
        "940 Signal Avenue\nDenver, CO 80202",
        "(303) 555-0167",
        290,
        90,
        20,
        (
            ("Business fiber, 500 Mbps", 14_900, 19_900, "flat"),
            ("Hosted phone lines, 6", 8_400, 11_400, "flat"),
        ),
        cadence="monthly",
    ),
    Vendor(
        "Ashcombe Security Monitoring",
        "ASM-",
        "services",
        "61 Watchtower Lane\nGreeley, CO 80631",
        "(970) 555-0172",
        290,
        90,
        30,
        (("Alarm monitoring, quarterly", 29_700, 38_700, "flat"),),
        cadence="quarterly",
    ),
    Vendor(
        "Pellridge Pest Control",
        "PPC",
        "services",
        "2200 Orchard Mesa Drive\nWindsor, CO 80550",
        "(970) 555-0184",
        290,
        90,
        15,
        (("Quarterly pest control service", 18_500, 24_500, "flat"),),
        cadence="quarterly",
    ),
)

BUYER = {
    "name": "Larkspur & Pine Studio",
    "address": "1207 Juniper Street, Suite 300\nFort Collins, CO 80524",
}
BUYER_SHIP_TO = {
    "name": "Larkspur & Pine Studio — Workshop",
    "address": "45 Old Mill Road, Unit B\nLoveland, CO 80537",
}
FOOTER_COPY = (
    "Thank you for your business.",
    "Returns accepted within 30 days with the original packing slip.",
    "Late payments may incur a 1.5% monthly service charge.",
    "Questions about this invoice? Contact our billing desk.",
    "Goods remain the property of the seller until paid in full.",
    "Please include the invoice number with your payment.",
)
TAGLINES = {
    "physical_goods": (
        "Supplies delivered the next business day",
        "Family owned since 1987",
        "Bulk pricing for repeat customers",
        "Locally stocked, quickly shipped",
        "Quality goods for working studios",
    ),
    "services": (
        "Reliable service, on schedule",
        "Serving local businesses since 2004",
        "Licensed and insured",
        "Small team, fast response",
        "Plain pricing, no surprises",
    ),
}
HANDWRITTEN_NOTES = (
    "Rec'd — OK to pay?",
    "check qty w/ workshop",
    "entered",
    "see email",
    "approved — M.",
    "confirm PO",
    "pd? ask Sam",
    "coded 6100",
    "match to packing slip",
    "2nd notice?",
    "file w/ March",
    "OK — J.",
)
STAMPS = ("PAID", "RECEIVED", "COPY", "POSTED", "ENTERED", "FILE COPY")
ERROR_DELTAS = (100, 1000, 50, 900, 2500, -100, -1000, 1)
OPTIONAL_DETAIL_KEYS = (
    "payment_terms",
    "po_number",
    "remittance_contact",
    "footer_note",
    "slogan",
    "ship_date",
    "handwritten_note",
    "stamp",
)
ERROR_DETAILS_BY_TYPE = {
    "arithmetic": ERROR_DETAILS,
    "date_logic": ("due_before_issue", "issue_in_future", "impossible_date"),
    "reference": ("duplicate_invoice_number", "malformed_tax_id", "unknown_vendor"),
    "missing_field": ("missing_invoice_number", "missing_total", "missing_vendor"),
}
MISSING_FIELDS = {
    "missing_invoice_number": "invoice_number",
    "missing_total": "total_cents",
    "missing_vendor": "vendor_name",
}
IMPOSSIBLE_DATES = (
    "2026-02-29",
    "2026-02-30",
    "2026-04-31",
    "2026-06-31",
    "2026-09-31",
    "2026-11-31",
    "2027-02-29",
)
REDUCED_RATE_BP = 200
# Per clarity x scan cell: (correct, tricky-but-correct, errors per error type).
COMPOSITIONS = {
    "demo": (3, 3, {"arithmetic": 4}),
    "full": (33, 33, dict.fromkeys(ERROR_DETAILS_BY_TYPE, 11)),
}
KNOWN_VENDOR_NAMES = frozenset(vendor.name for vendor in VENDORS + RECURRING_VENDORS)
RECURRING_CADENCES = {
    vendor_key(vendor.name): vendor.cadence
    for vendor in RECURRING_VENDORS
    if vendor.cadence is not None
}

Slot = tuple[str, str, str, str | None, str | None]


def _round_half_cent_price(lines: list[dict[str, Any]], rate_bp: int) -> None:
    """Adjust the last standard-rate line's price so tax lands exactly on a half cent."""
    line = next(line for line in reversed(lines) if line["tax_category"] == "standard")
    line["qty"] = 1
    other = sum(
        item["amount_cents"]
        for item in lines
        if item["tax_category"] == "standard" and item is not line
    )
    for price in range(line["unit_price_cents"], line["unit_price_cents"] + 10_000):
        if ((other + price) * rate_bp) % 10_000 == 5_000:
            line["unit_price_cents"] = line["amount_cents"] = price
            return
    raise ValueError(f"No half-cent tax base for rate {rate_bp} bp")


def _tax_rates(vendor: Vendor, clarity: str) -> list[tuple[str, str, int]]:
    if clarity == "muddled":
        state_bp = vendor.tax_rate_bp - vendor.local_rate_bp
        return [
            ("State sales tax", "standard", state_bp),
            ("Local sales tax", "standard", vendor.local_rate_bp),
        ]
    return [("Sales tax", "standard", vendor.tax_rate_bp)]


def _taxes(lines: list[dict[str, Any]], vendor: Vendor, clarity: str) -> list[dict[str, Any]]:
    rates = _tax_rates(vendor, clarity)
    if any(line["tax_category"] == "reduced" for line in lines):
        rates.append(("Reduced-rate tax", "reduced", REDUCED_RATE_BP))
    taxes: list[dict[str, Any]] = []
    for label, category, bp in rates:
        base = sum(line["amount_cents"] for line in lines if line["tax_category"] == category)
        taxes.append(
            {
                "label": label,
                "category": category,
                "rate": bp / 10_000,
                "amount_cents": tax_cents(base, bp / 10_000),
            }
        )
    return taxes


def _consistent_fields(
    lines: list[dict[str, Any]], vendor: Vendor, clarity: str, shipping: int, discount: int
) -> dict[str, Any]:
    for line in lines:
        line["amount_cents"] = line["qty"] * line["unit_price_cents"]
    subtotal = sum(line["amount_cents"] for line in lines)
    taxes = _taxes(lines, vendor, clarity)
    total = subtotal + sum(tax["amount_cents"] for tax in taxes) + shipping - discount
    return {
        "line_items": lines,
        "subtotal_cents": subtotal,
        "taxes": taxes,
        "shipping_cents": shipping,
        "discount_cents": discount,
        "total_cents": total,
    }


def _error_target_cents(fields: Mapping[str, Any], detail: str) -> int:
    """The printed amount an arithmetic error of this kind changes."""
    if detail == "line_amount_mismatch":
        return max(line["amount_cents"] for line in fields["line_items"])
    if detail == "tax_mismatch":
        return fields["taxes"][0]["amount_cents"]
    return fields[ERROR_FIELDS[detail]]


def _inject_arithmetic(
    fields: dict[str, Any], detail: str, delta: int, vendor: Vendor, clarity: str
) -> dict[str, Any]:
    """Return printed fields with exactly one broken arithmetic relation.

    Everything downstream of the mistake stays consistent with it, as when a vendor
    miscalculates one figure and carries it forward.
    """
    printed = json.loads(json.dumps(fields))
    if detail == "line_amount_mismatch":
        line = max(printed["line_items"], key=lambda item: item["amount_cents"])
        line["amount_cents"] += delta
        printed["subtotal_cents"] = sum(item["amount_cents"] for item in printed["line_items"])
        printed["taxes"] = _taxes(printed["line_items"], vendor, clarity)
    elif detail == "line_sum_mismatch":
        printed["subtotal_cents"] += delta
    elif detail == "tax_mismatch":
        printed["taxes"][0]["amount_cents"] += delta
    if detail != "total_mismatch":
        printed["total_cents"] = (
            printed["subtotal_cents"]
            + sum(tax["amount_cents"] for tax in printed["taxes"])
            + printed["shipping_cents"]
            - printed["discount_cents"]
        )
    else:
        printed["total_cents"] += delta
    return printed


def _malformed_tax_id(tax_id: str, rng: random.Random) -> str:
    digits = tax_id.replace("-", "")
    return rng.choice(
        (
            f"{digits[:2]}-{digits[2:8]}",  # one digit short
            f"{digits[:2]}-{digits[2:]}1",  # one digit long
            digits,  # hyphen dropped
            f"{digits[:3]}-{digits[3:]}",  # hyphen in the wrong place
        )
    )


def _inject_error(
    fields: dict[str, Any],
    detail: str,
    vendor: Vendor,
    clarity: str,
    received: date,
    earlier: Sequence[Mapping[str, Any]],
    rng: random.Random,
) -> tuple[dict[str, Any], dict[str, Any], str | None]:
    """Printed fields with one injected error, the error record, and any related invoice id."""
    error_type = next(t for t, details in ERROR_DETAILS_BY_TYPE.items() if detail in details)
    record: dict[str, Any] = {"type": error_type, "detail": detail}
    related: str | None = None
    if error_type == "arithmetic":
        delta = rng.choice(ERROR_DELTAS)
        if _error_target_cents(fields, detail) + delta <= 0:
            delta = abs(delta)
        record |= {"field": ERROR_FIELDS[detail], "delta_cents": delta}
        return _inject_arithmetic(fields, detail, delta, vendor, clarity), record, None
    printed = json.loads(json.dumps(fields))
    if detail == "due_before_issue":
        issue = date.fromisoformat(fields["issue_date"])
        printed["due_date"] = (issue - timedelta(days=rng.randint(1, 20))).isoformat()
        record["field"] = "due_date"
    elif detail == "issue_in_future":
        issue = received + timedelta(days=rng.randint(5, 60))
        printed["issue_date"] = issue.isoformat()
        printed["due_date"] = (issue + timedelta(days=vendor.terms_days)).isoformat()
        record["field"] = "issue_date"
    elif detail == "impossible_date":
        printed["issue_date"] = rng.choice(IMPOSSIBLE_DATES)
        record["field"] = "issue_date"
    elif detail == "duplicate_invoice_number":
        original = rng.choice(earlier)
        printed["vendor_name"] = original["printed_fields"]["vendor_name"]
        printed["invoice_number"] = original["printed_fields"]["invoice_number"]
        related = original["id"]
        record["field"] = "invoice_number"
    elif detail == "malformed_tax_id":
        printed["vendor_tax_id"] = _malformed_tax_id(fields["vendor_tax_id"], rng)
        record["field"] = "vendor_tax_id"
    elif detail == "unknown_vendor":
        record["field"] = "vendor_name"  # the vendor itself is drawn from the unlisted set
    else:
        printed[MISSING_FIELDS[detail]] = None
        record["field"] = MISSING_FIELDS[detail]
    return printed, record, related


def _optional_details(
    clarity: str, vendor: Vendor, issue: date, rng: random.Random, fake: Faker
) -> dict[str, str]:
    chance = {"clean": 0.35, "typical": 0.6, "muddled": 0.9}[clarity]
    details: dict[str, str] = {}
    if rng.random() < chance + 0.3:
        details["payment_terms"] = f"Net {vendor.terms_days}"
    if rng.random() < chance:
        details["po_number"] = f"PO-{rng.randint(10_000, 99_999)}"
    if rng.random() < chance:
        details["remittance_contact"] = (
            f"{fake.first_name()} {fake.last_name()}, billing@{vendor.domain}"
        )
    if rng.random() < chance:
        details["footer_note"] = rng.choice(FOOTER_COPY)
    if clarity != "clean" and rng.random() < chance:
        details["slogan"] = rng.choice(TAGLINES[vendor.invoice_type])
    if clarity != "clean" and vendor.invoice_type == "physical_goods":
        details["ship_date"] = (issue - timedelta(days=rng.randint(1, 3))).isoformat()
    if clarity == "muddled":
        details["handwritten_note"] = rng.choice(HANDWRITTEN_NOTES)
        details["stamp"] = rng.choice(STAMPS)
    return details


GOODS_VARIANTS = ("black", "blue", "large", "small", "refill", "assorted")


def _variant(description: str, unit: str, repeat: int) -> str:
    """Distinguish a repeated catalog item: a product variant, or a later service visit."""
    if repeat == 0:
        return description
    if unit == "each":
        return f"{description} ({GOODS_VARIANTS[(repeat - 1) % len(GOODS_VARIANTS)]})"
    return f"{description}, visit {repeat + 1}"


def _quantity(unit: str, unit_price_cents: int, rng: random.Random) -> int:
    """A plausible quantity: expensive items come in ones and twos, consumables by the dozen."""
    if unit == "flat":
        return 1
    if unit == "hour":
        return rng.randint(1, 16)
    if unit_price_cents >= 20_000:
        return rng.randint(1, 4)
    if unit_price_cents >= 3_000:
        return rng.randint(1, 10)
    return rng.randint(1, 24)


def _line_items(
    vendor: Vendor, clarity: str, tricky_kind: str | None, rng: random.Random
) -> list[dict[str, Any]]:
    low, high = LINE_COUNTS[clarity]
    count = rng.randint(max(low, 2 if tricky_kind else low), high)
    # Each catalog item has one price per invoice; items repeat only after all have appeared.
    order = rng.sample(vendor.items, len(vendor.items))
    prices = {item[0]: rng.randint(item[1], item[2]) for item in order}
    lines: list[dict[str, Any]] = []
    for index in range(count):
        description, _, _, unit = order[index % len(order)]
        repeat = index // len(order)
        lines.append(
            {
                "description": _variant(description, unit, repeat),
                "qty": _quantity(unit, prices[description], rng),
                "unit_price_cents": prices[description],  # one price per catalog item
                "amount_cents": 0,
                "tax_category": "standard",
            }
        )
    return lines


def _build_invoice(
    position: int,
    total_positions: int,
    slot: Slot,
    template: TemplateSpec,
    earlier: Sequence[Mapping[str, Any]],
    rng: random.Random,
    fake: Faker,
    invoice_numbers: dict[str, int],
    *,
    vendor: Vendor | None = None,
    lines: list[dict[str, Any]] | None = None,
    issue: date | None = None,
) -> dict[str, Any]:
    """One invoice for a slot. A recurring charge passes its vendor and lines; the history
    corpus passes its issue date instead of spreading positions over the year."""
    clarity, scan, case, tricky_kind, error_detail = slot
    if vendor is None:
        vendor = rng.choice(UNLISTED_VENDORS if error_detail == "unknown_vendor" else VENDORS)
    if lines is None:
        lines = _line_items(vendor, clarity, tricky_kind, rng)
    shipping = discount = 0
    if vendor.invoice_type == "physical_goods" and clarity != "clean" and rng.random() < 0.5:
        shipping = rng.randint(800, 4_500)
    if tricky_kind == "tax_exempt_line":
        lines[0]["tax_category"] = "exempt"
    elif tricky_kind == "mixed_tax_rates":
        for line in lines[: len(lines) // 2]:
            line["tax_category"] = "reduced"
    elif tricky_kind == "zero_price_line":
        lines.append(
            {
                "description": "Complimentary sample",
                "qty": 1,
                "unit_price_cents": 0,
                "amount_cents": 0,
                "tax_category": "standard",
            }
        )
    elif tricky_kind == "credit_note":
        shipping = 0
        for line in lines:
            line["description"] = f"Return: {line['description']}"
            line["unit_price_cents"] = -line["unit_price_cents"]
    elif tricky_kind == "rounding_half_cent":
        for line in lines:
            line["amount_cents"] = line["qty"] * line["unit_price_cents"]
        _round_half_cent_price(lines, _tax_rates(vendor, clarity)[0][2])
    if tricky_kind in ("discount", "shipping_and_discount"):
        subtotal = sum(line["qty"] * line["unit_price_cents"] for line in lines)
        discount = (subtotal * rng.choice((5, 10, 15)) + 50) // 100
    if tricky_kind == "shipping_and_discount":
        shipping = shipping or rng.randint(800, 4_500)

    invoice_numbers[vendor.prefix] += rng.randint(1, 7)
    if issue is None:
        issue = FIRST_ISSUE_DATE + timedelta(days=position * 360 // total_positions)
    received = issue + timedelta(days=rng.randint(1, 6))
    fields: dict[str, Any] = {
        "vendor_name": vendor.name,
        "vendor_tax_id": vendor.tax_id,
        "invoice_number": f"{vendor.prefix}{invoice_numbers[vendor.prefix]:05d}",
        "issue_date": issue.isoformat(),
        "due_date": (issue + timedelta(days=vendor.terms_days)).isoformat(),
        "currency": "USD",
        **_consistent_fields(lines, vendor, clarity, shipping, discount),
    }
    injected: list[dict[str, Any]] = []
    printed, related = fields, None
    if error_detail is not None:
        printed, record, related = _inject_error(
            fields, error_detail, vendor, clarity, received, earlier, rng
        )
        injected = [record]
    return {
        "id": f"inv-{position:06d}",
        "template_id": template.id,
        "split": template.split,
        "clarity": clarity,
        "scan": scan,
        "document_type": "credit_note" if tricky_kind == "credit_note" else "invoice",
        "invoice_type": vendor.invoice_type,
        "received_date": received.isoformat(),
        "supplier": {
            "name": vendor.name,
            "address": vendor.address,
            "phone": vendor.phone,
            "email": f"billing@{vendor.domain}",
        },
        "bill_to": dict(BUYER),
        "ship_to": dict(BUYER_SHIP_TO) if vendor.invoice_type == "physical_goods" else None,
        "optional_details": _optional_details(clarity, vendor, issue, rng, fake),
        "decor": {"note_indent": rng.randint(0, 380), "stamp_slot": rng.randint(0, 1)},
        "fields": fields,
        "printed_fields": printed,
        "case_type": case,
        "tricky_kind": tricky_kind,
        "injected_errors": injected,
        "sequence": {
            "position": position,
            "related_invoice_id": related,
            "recurring_series_id": None,
        },
        "expected_verdict": "flag" if injected else "accept",
        "expected_reasons": [REASON_BY_DETAIL[e["detail"]] for e in injected],
    }


def _slots(composition: str, rng: random.Random) -> list[Slot]:
    correct, tricky, errors = COMPOSITIONS[composition]
    slots: list[Slot] = []
    tricky_use = dict.fromkeys(CLARITY_TIERS, 0)
    detail_use = dict.fromkeys(ERROR_DETAILS_BY_TYPE, 0)
    for clarity in CLARITY_TIERS:
        for scan in SCAN_CONDITIONS:
            slots += [(clarity, scan, "correct", None, None)] * correct
            for _ in range(tricky):
                kind = TRICKY_KINDS[tricky_use[clarity] % len(TRICKY_KINDS)]
                tricky_use[clarity] += 1
                slots.append((clarity, scan, "tricky_correct", kind, None))
            for error_type, count in errors.items():
                # Continue each type's rotation across cells so every kind gets an equal share.
                details = ERROR_DETAILS_BY_TYPE[error_type]
                for _ in range(count):
                    detail = details[detail_use[error_type] % len(details)]
                    detail_use[error_type] += 1
                    slots.append((clarity, scan, "error", None, detail))
    rng.shuffle(slots)
    # A reused invoice number needs an earlier invoice to copy from.
    for index in range(min(20, len(slots))):
        if slots[index][4] == "duplicate_invoice_number":
            swap = next(
                later
                for later in range(20, len(slots))
                if slots[later][4] != "duplicate_invoice_number"
            )
            slots[index], slots[swap] = slots[swap], slots[index]
    return slots


def _assign_test_split(invoices: list[dict[str, Any]]) -> None:
    """Every fifth dev-template invoice of each clarity x scan cell is held back as test."""
    seen: dict[tuple[str, str], int] = {}
    for invoice in invoices:
        if invoice["split"] != "dev":
            continue
        cell = (invoice["clarity"], invoice["scan"])
        seen[cell] = seen.get(cell, 0) + 1
        if seen[cell] % 5 == 0:
            invoice["split"] = "test"


def build_v1_batch(seed: int = 304, composition: str = "demo") -> list[dict[str, Any]]:
    """Build truth records without rendering.

    ``demo`` is the 90-invoice batch from ADR 0005 (arithmetic errors only); ``full`` is
    the spec-scale corpus of 990 invoices with every non-history error type.
    """
    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)
    slots = _slots(composition, rng)
    template_use: dict[str, int] = dict.fromkeys(CLARITY_TIERS, 0)
    invoice_numbers = {
        vendor.prefix: rng.randint(1_000, 9_000) for vendor in VENDORS + UNLISTED_VENDORS
    }
    invoices: list[dict[str, Any]] = []
    for position, slot in enumerate(slots, start=1):
        clarity = slot[0]
        tier_templates = [t for t in TEMPLATE_CATALOG if t.clarity == clarity]
        template = tier_templates[template_use[clarity] % len(tier_templates)]
        template_use[clarity] += 1
        earlier = [
            invoice
            for invoice in invoices
            if invoice["printed_fields"]["vendor_name"] in KNOWN_VENDOR_NAMES
            and invoice["printed_fields"]["invoice_number"] is not None
        ]
        invoices.append(
            _build_invoice(
                position, len(slots), slot, template, earlier, rng, fake, invoice_numbers
            )
        )
    for invoice in invoices:
        position = invoice["sequence"]["position"]
        invoice["scan_rotation_deg"] = round(
            scan_rotation(invoice["scan"], seed * 100_000 + position), 4
        )
    _assign_test_split(invoices)
    return invoices


# ---------------------------------------------------------------- history corpus

HISTORY_START = date(2026, 1, 5)
HISTORY_SPAN_DAYS = 330
# A recurring vendor keeps one layout all year: dev and held-out templates in every tier.
RECURRING_TEMPLATES = {
    "Cobaltline Cloud Services": "clean-02",
    "Harrowgate Property Management": "typical-04",
    "Fennick & Lowe Bookkeeping": "muddled-04",
    "Tidewell Water & Coffee Service": "clean-07",
    "Brightmoor Telecom": "typical-07",
    "Ashcombe Security Monitoring": "muddled-02",
    "Pellridge Pest Control": "muddled-08",
}
EXTRA_CHARGES = (
    ("Additional user seat", 900, 1_500),
    ("One-time setup fee", 5_000, 9_500),
    ("After-hours service call", 12_500, 18_500),
)
# Counts in the history corpus (ADR 0010).
HISTORY_COUNTS = {
    "background": 150,
    "repeat_order": 24,
    "double_billing": 30,
    "duplicate_copy_background": 24,
    "duplicate_copy_recurring": 6,
    "same_file": 15,
    "recurring_two_in_period": 6,
    "recurring_amount_change": 6,
    "recurring_extra_line": 6,
}


def _history_error(invoice: dict[str, Any], detail: str, field: str, related: Any) -> None:
    """Mark an invoice as a history error relative to an earlier invoice (resolved later)."""
    invoice["case_type"] = "error"
    invoice["injected_errors"] = [{"type": "history", "detail": detail, "field": field}]
    invoice["expected_verdict"] = "flag"
    invoice["expected_reasons"] = [REASON_BY_DETAIL[detail]]
    invoice["_related"] = related


def _reissue(
    original: Mapping[str, Any],
    issue: date,
    vendor: Vendor,
    invoice_numbers: dict[str, int],
    rng: random.Random,
) -> dict[str, Any]:
    """The original's invoice under a new number and date, arriving after the original."""
    invoice = json.loads(json.dumps(original))
    invoice_numbers[vendor.prefix] += rng.randint(1, 7)
    number = f"{vendor.prefix}{invoice_numbers[vendor.prefix]:05d}"
    due = (issue + timedelta(days=vendor.terms_days)).isoformat()
    for record in (invoice["fields"], invoice["printed_fields"]):
        record |= {"invoice_number": number, "issue_date": issue.isoformat(), "due_date": due}
    if "ship_date" in invoice["optional_details"]:
        shipped = issue - timedelta(days=rng.randint(1, 3))
        invoice["optional_details"]["ship_date"] = shipped.isoformat()
    received = max(
        issue + timedelta(days=rng.randint(1, 6)),
        date.fromisoformat(original["received_date"]) + timedelta(days=1),
    )
    invoice["received_date"] = received.isoformat()
    invoice["_related"] = original
    return invoice


def _recurring_series(
    vendor: Vendor,
    rng: random.Random,
    fake: Faker,
    invoice_numbers: dict[str, int],
) -> list[dict[str, Any]]:
    """A year of one vendor's regular charges: the same lines and prices every period."""
    template = next(t for t in TEMPLATE_CATALOG if t.id == RECURRING_TEMPLATES[vendor.name])
    prices = {description: rng.randint(low, high) for description, low, high, _ in vendor.items}
    day = rng.randint(1, 20)
    months = range(1, 13) if vendor.cadence == "monthly" else (1, 4, 7, 10)
    series: list[dict[str, Any]] = []
    for index, month in enumerate(months):
        lines: list[dict[str, Any]] = [
            {
                "description": description,
                "qty": 1,
                "unit_price_cents": prices[description],
                "amount_cents": 0,
                "tax_category": "standard",
            }
            for description, *_ in vendor.items
        ]
        slot: Slot = (
            template.clarity,
            SCAN_CONDITIONS[index % len(SCAN_CONDITIONS)],
            "recurring",
            None,
            None,
        )
        issue = date(2026, month, day)
        invoice = _build_invoice(
            0,
            0,
            slot,
            template,
            [],
            rng,
            fake,
            invoice_numbers,
            vendor=vendor,
            lines=lines,
            issue=issue,
        )
        period = (
            issue.strftime("%B %Y")
            if vendor.cadence == "monthly"
            else (f"Q{(month - 1) // 3 + 1} {issue.year}")
        )
        invoice["optional_details"]["footer_note"] = (
            f"Recurring {vendor.cadence} charge for {period}."
        )
        invoice["sequence"]["recurring_series_id"] = f"series-{vendor.prefix.rstrip('-')}"
        series.append(invoice)
    return series


def _recurring_anomalies(
    all_series: list[list[dict[str, Any]]],
    rng: random.Random,
    invoice_numbers: dict[str, int],
) -> list[dict[str, Any]]:
    """Change some regular charges in place (amount, extra line) and add second charges in
    a period. Returns the added invoices."""
    vendors = {vendor.name: vendor for vendor in RECURRING_VENDORS}
    candidates = [(s, k) for s, series in enumerate(all_series) for k in range(1, len(series))]
    picks = rng.sample(candidates, 18)
    changed = {pick: "recurring_amount_change" for pick in picks[:6]} | {
        pick: "recurring_extra_line" for pick in picks[6:12]
    }
    for (s, k), detail in sorted(changed.items()):
        series = all_series[s]
        invoice = series[k]
        vendor = vendors[invoice["fields"]["vendor_name"]]
        clarity = invoice["clarity"]
        lines = invoice["fields"]["line_items"]
        if detail == "recurring_amount_change":
            lines[0]["unit_price_cents"] += (
                lines[0]["unit_price_cents"] * rng.choice((5, 8, 10, 12, 15, 20)) // 100
            )
            field = "total_cents"
        else:
            description, low, high = rng.choice(EXTRA_CHARGES)
            price = rng.randint(low, high)
            lines.append(
                {
                    "description": description,
                    "qty": 1,
                    "unit_price_cents": price,
                    "amount_cents": 0,
                    "tax_category": "standard",
                }
            )
            field = "line_items"
        invoice["fields"] |= _consistent_fields(lines, vendor, clarity, 0, 0)
        invoice["printed_fields"] = json.loads(json.dumps(invoice["fields"]))
        baseline = next(series[j] for j in range(k - 1, -1, -1) if (s, j) not in changed)
        _history_error(invoice, detail, field, baseline)
    added: list[dict[str, Any]] = []
    for s, k in picks[12:]:
        regular = all_series[s][k] if (s, k) not in changed else all_series[s][k - 1]
        vendor = vendors[regular["fields"]["vendor_name"]]
        issue = date.fromisoformat(regular["fields"]["issue_date"])
        if vendor.cadence == "monthly":
            second = issue + timedelta(days=rng.randint(3, 28 - issue.day))
        else:
            second = issue + timedelta(days=rng.randint(15, 40))
        extra = _reissue(regular, second, vendor, invoice_numbers, rng)
        _history_error(extra, "recurring_two_in_period", "invoice_number", regular)
        added.append(extra)
    return added


def _new_quantities(
    invoice: Mapping[str, Any], vendor: Vendor, rng: random.Random
) -> dict[str, Any]:
    """A repeat order: the same items and prices in other quantities."""
    lines = json.loads(json.dumps(invoice["fields"]["line_items"]))
    for line in lines:
        if line["qty"] > 1 or line["unit_price_cents"] < 20_000:
            line["qty"] += rng.randint(1, 3)
    fields = invoice["fields"]
    return _consistent_fields(
        lines, vendor, invoice["clarity"], fields["shipping_cents"], fields["discount_cents"]
    )


def build_history_batch(seed: int = 410) -> list[dict[str, Any]]:
    """The history corpus (ADR 0010): a year of invoices in arrival order.

    Ordinary invoices from the v1 vendors, repeat orders of some of them (the same items in
    other quantities, which are not double billing), double bills, copies and the same
    file again; and a year of charges from seven recurring vendors, some changed or charged
    twice in one period. ``sequence.related_invoice_id`` names the earlier invoice a case
    relates to.
    """
    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)
    invoice_numbers = {
        vendor.prefix: rng.randint(1_000, 9_000) for vendor in VENDORS + RECURRING_VENDORS
    }
    vendors = {vendor.name: vendor for vendor in VENDORS}

    issues = sorted(
        HISTORY_START + timedelta(days=rng.randint(0, HISTORY_SPAN_DAYS))
        for _ in range(HISTORY_COUNTS["background"])
    )
    template_use = dict.fromkeys(CLARITY_TIERS, 0)
    background: list[dict[str, Any]] = []
    for n, issue in enumerate(issues):
        clarity = CLARITY_TIERS[n % 3]
        scan = SCAN_CONDITIONS[(n // 3) % 3]
        tricky = TRICKY_KINDS[(n // 2) % len(TRICKY_KINDS)] if n % 2 else None
        tier_templates = [t for t in TEMPLATE_CATALOG if t.clarity == clarity]
        template = tier_templates[template_use[clarity] % len(tier_templates)]
        template_use[clarity] += 1
        slot: Slot = (clarity, scan, "tricky_correct" if tricky else "correct", tricky, None)
        background.append(
            _build_invoice(0, 0, slot, template, [], rng, fake, invoice_numbers, issue=issue)
        )

    all_series = [
        _recurring_series(vendor, rng, fake, invoice_numbers) for vendor in RECURRING_VENDORS
    ]
    derived = _recurring_anomalies(all_series, rng, invoice_numbers)

    # Originals for each derived case, drawn without overlap.
    plain = [i for i in background if i["document_type"] == "invoice"]
    repeatable = [
        i
        for i in plain
        if i["case_type"] == "correct"
        and any(line["unit_price_cents"] < 20_000 for line in i["fields"]["line_items"])
    ]
    repeat_originals = rng.sample(repeatable, HISTORY_COUNTS["repeat_order"])
    rest = [i for i in plain if i not in repeat_originals]
    double_originals = rng.sample(rest, HISTORY_COUNTS["double_billing"])
    rest = [i for i in background if i not in repeat_originals and i not in double_originals]
    copy_originals = rng.sample(rest, HISTORY_COUNTS["duplicate_copy_background"])
    regular = [i for series in all_series for i in series if i["case_type"] == "recurring"]
    copy_originals += rng.sample(regular, HISTORY_COUNTS["duplicate_copy_recurring"])
    rest = [i for i in rest + regular if i not in copy_originals]
    same_file_originals = rng.sample(rest, HISTORY_COUNTS["same_file"])

    for original in repeat_originals:
        vendor = vendors[original["fields"]["vendor_name"]]
        issue = date.fromisoformat(original["fields"]["issue_date"])
        repeat = _reissue(
            original, issue + timedelta(days=rng.randint(1, 45)), vendor, invoice_numbers, rng
        )
        repeat["fields"] |= _new_quantities(original, vendor, rng)
        repeat["printed_fields"] = json.loads(json.dumps(repeat["fields"]))
        repeat["case_type"] = "repeat_order"
        derived.append(repeat)
    for original in double_originals:
        vendor = vendors[original["fields"]["vendor_name"]]
        issue = date.fromisoformat(original["fields"]["issue_date"])
        again = _reissue(
            original, issue + timedelta(days=rng.randint(1, 45)), vendor, invoice_numbers, rng
        )
        _history_error(again, "double_billing", "invoice_number", original)
        derived.append(again)
    for original in copy_originals:
        copy = json.loads(json.dumps(original))
        copy["scan"] = rng.choice([s for s in SCAN_CONDITIONS if s != original["scan"]])
        received = date.fromisoformat(original["received_date"])
        copy["received_date"] = (received + timedelta(days=rng.randint(1, 30))).isoformat()
        _history_error(copy, "duplicate_copy", "invoice_number", original)
        derived.append(copy)
    for original in same_file_originals:
        again = json.loads(json.dumps(original))
        received = date.fromisoformat(original["received_date"])
        again["received_date"] = (received + timedelta(days=rng.randint(1, 20))).isoformat()
        again["case_type"] = "same_file"
        again["expected_verdict"] = "skip"
        again["_related"] = original
        derived.append(again)

    created = background + [i for series in all_series for i in series] + derived
    order = sorted(range(len(created)), key=lambda n: (created[n]["received_date"], n))
    invoices = [created[n] for n in order]
    for position, invoice in enumerate(invoices, start=1):
        invoice["id"] = f"inv-{position:06d}"
        invoice["sequence"]["position"] = position
    ids = {id(invoice): invoice["id"] for invoice in invoices}
    for invoice in invoices:
        related = invoice.pop("_related", None)
        invoice["sequence"]["related_invoice_id"] = None if related is None else ids[id(related)]
    by_id = {invoice["id"]: invoice for invoice in invoices}
    for invoice in invoices:
        if invoice["case_type"] == "same_file":
            original = by_id[invoice["sequence"]["related_invoice_id"]]
            invoice["scan_rotation_deg"] = original["scan_rotation_deg"]
        else:
            invoice["scan_rotation_deg"] = round(
                scan_rotation(invoice["scan"], seed * 100_000 + invoice["sequence"]["position"]),
                4,
            )
    _assign_test_split(invoices)
    return invoices


# ---------------------------------------------------------------- scan transforms

Box = tuple[float, float, float, float]
Quad = list[tuple[float, float]]
_SCAN_PARAMS: dict[str, dict[str, float]] = {
    "light": {
        "angle_min": 0.3,
        "angle_max": 1.0,
        "noise": 18,
        "blur": 0.4,
        "contrast": 0.95,
        "stains": 0,
        "fold": 0.0,
    },
    "heavy": {
        "angle_min": 1.0,
        "angle_max": 2.5,
        "noise": 30,
        "blur": 0.9,
        "contrast": 0.85,
        "stains": 3,
        "fold": 0.22,
    },
}


def _scan_angle(rng: random.Random, scan: str) -> float:
    params = _SCAN_PARAMS[scan]
    return rng.uniform(params["angle_min"], params["angle_max"]) * rng.choice((-1, 1))


def scan_rotation(scan: str, seed: int) -> float:
    """The rotation in degrees that ``apply_scan`` gives a page with this scan and seed."""
    return 0.0 if scan == "none" else _scan_angle(random.Random(seed), scan)


def quad_bbox(quad: Quad) -> Box:
    """Axis-aligned bounding box of a quad."""
    xs = [x for x, _ in quad]
    ys = [y for _, y in quad]
    return (min(xs), min(ys), max(xs), max(ys))


def _rotate_quads(
    boxes: Sequence[Box], angle: float, size: tuple[int, int], new_size: tuple[int, int]
) -> list[Quad]:
    """Map boxes through ``Image.rotate(angle, expand=True)``; corners stay in
    top-left, top-right, bottom-right, bottom-left order."""
    radians = math.radians(angle)
    cos, sin = math.cos(radians), math.sin(radians)
    cx, cy = size[0] / 2, size[1] / 2
    ncx, ncy = new_size[0] / 2, new_size[1] / 2
    quads: list[Quad] = []
    for x0, y0, x1, y1 in boxes:
        corners: Quad = []
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            dx, dy = x - cx, y - cy
            corners.append(
                (
                    round(min(float(new_size[0]), max(0.0, ncx + dx * cos + dy * sin)), 2),
                    round(min(float(new_size[1]), max(0.0, ncy - dx * sin + dy * cos)), 2),
                )
            )
        quads.append(corners)
    return quads


def apply_scan(
    image: Image.Image, boxes: list[Box], scan: str, seed: int
) -> tuple[Image.Image, list[Quad], float]:
    """Degrade a rendered page like a scan; return it, each box as a quad on the result,
    and the rotation in degrees."""
    if scan == "none":
        return image, [[(x0, y0), (x1, y0), (x1, y1), (x0, y1)] for x0, y0, x1, y1 in boxes], 0.0
    params = _SCAN_PARAMS[scan]
    rng = random.Random(seed)
    angle = _scan_angle(rng, scan)
    page = image.convert("L")
    rotated = page.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=246)
    mapped = _rotate_quads(boxes, angle, page.size, rotated.size)
    width, height = rotated.size
    if params["fold"]:
        band = Image.linear_gradient("L").resize((width, height // 6))
        shade = Image.new("L", (width, height), 255)
        dark = band.point(
            [255 - int(params["fold"] * 255 * (1 - abs(v - 128) / 128)) for v in range(256)]
        )
        shade.paste(dark, (0, rng.randint(height // 4, height // 2)))
        rotated = ImageChops.multiply(rotated, shade)
    if params["stains"]:
        stain_layer = Image.new("L", (width, height), 255)
        draw = ImageDraw.Draw(stain_layer)
        for _ in range(int(params["stains"])):
            x, y = rng.randint(0, width), rng.randint(0, height)
            radius = rng.randint(40, 140)
            draw.ellipse(
                (x - radius, y - radius * 0.7, x + radius, y + radius * 0.7),
                fill=rng.randint(205, 225),
            )
        rotated = ImageChops.multiply(rotated, stain_layer.filter(ImageFilter.GaussianBlur(12)))
    rotated = ImageEnhance.Contrast(rotated).enhance(params["contrast"])
    rotated = rotated.filter(ImageFilter.GaussianBlur(params["blur"]))
    amplitude = int(params["noise"])
    noise = Image.frombytes("L", (width, height), rng.randbytes(width * height))
    noise = noise.point([v * amplitude // 255 for v in range(256)])
    rotated = ImageChops.add(rotated, noise, scale=1.0, offset=-(amplitude // 2))
    return rotated, mapped, angle


# ---------------------------------------------------------------- rendering


def format_money(cents: int | None, style: str = "symbol") -> str:
    if cents is None:
        return ""
    sign = "-" if cents < 0 else ""
    text = f"{abs(cents) // 100:,}.{abs(cents) % 100:02d}"
    return {"symbol": f"{sign}${text}", "plain": f"{sign}{text}", "code": f"{sign}USD {text}"}[
        style
    ]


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


def format_date(iso: str, style: str) -> str:
    """Format a YYYY-MM-DD string, including impossible dates such as 2026-02-30."""
    year, month, day = (int(part) for part in iso.split("-"))
    name = _MONTHS[month - 1]
    return {
        "iso": iso,
        "us": f"{month:02d}/{day:02d}/{year}",
        "long": f"{name} {day:02d}, {year}",
        "short": f"{day:02d} {name[:3]} {year}",
    }[style]


def _rate(rate: float) -> str:
    return f"{rate * 100:.2f}".rstrip("0").rstrip(".") + "%"


def _environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates" / "v1"),
        autoescape=select_autoescape(["html", "xml", "jinja"]),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
    )
    env.filters["money"] = format_money
    # Jinja's filter table type rejects plain callables.
    env.filters["datefmt"] = cast(Any, format_date)
    env.filters["rate"] = _rate
    return env


_SETTLE_SCRIPT = """() => document.fonts.ready.then(() => new Promise(
  resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))"""

_REGION_SCRIPT = """() => {
  const regions = {};
  for (const element of document.querySelectorAll('[data-field]')) {
    if (!element.textContent.trim()) continue;
    const box = element.getBoundingClientRect();
    const field = element.dataset.field;
    (regions[field] ||= []).push([box.left + window.scrollX, box.top + window.scrollY,
                                  box.right + window.scrollX, box.bottom + window.scrollY]);
  }
  return regions;
}"""


def _canonicalize_pdf(path: Path) -> None:
    content = path.read_bytes()
    for key in (b"CreationDate", b"ModDate"):
        pattern = rb"/" + key + rb" \(D:\d{14}\+00'00'\)"
        content, count = re.subn(pattern, b"/" + key + b" (D:20000101000000+00'00')", content)
        if count != 1:
            raise RuntimeError(f"Unexpected Chromium PDF {key.decode()} metadata: {count}")
    path.write_bytes(content)


def _render(
    invoice: dict[str, Any], seed: int, browser: Browser, output: Path, env: Environment
) -> None:
    template = next(t for t in TEMPLATE_CATALOG if t.id == invoice["template_id"])
    printed = invoice["printed_fields"]
    html = env.get_template(f"{template.layout}.html.jinja").render(
        inv=printed | {key: printed[key] or "" for key in ("vendor_name", "invoice_number")},
        doc="CREDIT NOTE" if invoice["document_type"] == "credit_note" else "INVOICE",
        decor=invoice["decor"],
        supplier=invoice["supplier"],
        bill_to=invoice["bill_to"],
        ship_to=invoice["ship_to"],
        opt=dict.fromkeys(OPTIONAL_DETAIL_KEYS, "") | invoice["optional_details"],
        t=template,
        L=LABEL_SETS[template.labels]
        | ({"total": "Total credit"} if invoice["document_type"] == "credit_note" else {}),
    )
    page = browser.new_page(
        viewport={"width": PAGE_CSS[0], "height": PAGE_CSS[1]}, device_scale_factor=DEVICE_SCALE
    )
    page.set_content(html, wait_until="load")
    # Screenshots were not byte-stable until fonts finished loading and two frames painted.
    # The viewport is sized to the whole page first, so no resize happens during capture.
    page.evaluate(_SETTLE_SCRIPT)
    height = int(page.evaluate("document.documentElement.scrollHeight"))
    page.set_viewport_size({"width": PAGE_CSS[0], "height": max(height, PAGE_CSS[1])})
    page.evaluate(_SETTLE_SCRIPT)
    css_regions: dict[str, list[list[float]]] = page.evaluate(_REGION_SCRIPT)
    screenshot = page.screenshot()
    pdf_path = output / f"{invoice['id']}.pdf"
    page.pdf(path=str(pdf_path), format="Letter", print_background=True)
    page.close()
    _canonicalize_pdf(pdf_path)

    names: list[tuple[str, int]] = []
    boxes: list[Box] = []
    for field in sorted(css_regions):
        for index, (x0, y0, x1, y1) in enumerate(css_regions[field]):
            names.append((field, index))
            boxes.append(
                (x0 * DEVICE_SCALE, y0 * DEVICE_SCALE, x1 * DEVICE_SCALE, y1 * DEVICE_SCALE)
            )
    with Image.open(BytesIO(screenshot)) as rendered:
        scanned, quads, _ = apply_scan(
            rendered.convert("RGB"),
            boxes,
            invoice["scan"],
            seed * 100_000 + invoice["sequence"]["position"],
        )
        width, height = scanned.size
        clipped: list[Quad] = [
            [
                (
                    round(min(float(width), max(0.0, x)), 2),
                    round(min(float(height), max(0.0, y)), 2),
                )
                for x, y in quad
            ]
            for quad in quads
        ]
        scanned.save(output / f"{invoice['id']}.png", format="PNG")
    regions: dict[str, Any] = {}
    for (field, _), quad in zip(names, clipped, strict=True):
        region = {
            "page": 1,
            "bbox": list(quad_bbox(quad)),
            "quad": [list(corner) for corner in quad],
        }
        if field in REGION_FIELDS_LISTED:
            regions.setdefault(field, []).append(region)
        else:
            regions.setdefault(field, region)
    invoice["field_regions"] = regions
    (output / f"{invoice['id']}.html").write_text(html, encoding="utf-8", newline="\n")
    _write_truth(invoice, output)


def _write_truth(invoice: Mapping[str, Any], output: Path) -> None:
    (output / f"{invoice['id']}.json").write_text(
        json.dumps(invoice, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _copy_rendering(invoice: dict[str, Any], original: Mapping[str, Any], output: Path) -> None:
    """The same file again: the original's page, byte for byte, under the new id."""
    for suffix in (".html", ".pdf", ".png"):
        shutil.copyfile(output / f"{original['id']}{suffix}", output / f"{invoice['id']}{suffix}")
    invoice["field_regions"] = original["field_regions"]
    _write_truth(invoice, output)


def _cell_counts(invoices: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    for invoice in invoices:
        cell = counts.setdefault(f"{invoice['clarity']}/{invoice['scan']}", {})
        cell[invoice["case_type"]] = cell.get(invoice["case_type"], 0) + 1
    return dict(sorted(counts.items()))


def render_invoices(invoices: Sequence[dict[str, Any]], output_dir: Path, seed: int) -> str:
    """Render HTML, PDF, scanned PNG and truth JSON per invoice; return the Chromium version."""
    browser_cache = Path(__file__).resolve().parents[2] / ".cache" / "playwright-browsers"
    if browser_cache.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browser_cache))
    from playwright.sync_api import sync_playwright

    output_dir.mkdir(parents=True, exist_ok=True)
    env = _environment()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            rendered: dict[str, dict[str, Any]] = {}
            for invoice in invoices:
                if invoice["case_type"] == "same_file":
                    original = rendered[invoice["sequence"]["related_invoice_id"]]
                    _copy_rendering(invoice, original, output_dir)
                else:
                    _render(invoice, seed, browser, output_dir, env)
                rendered[invoice["id"]] = invoice
            return browser.version
        finally:
            browser.close()


def generate_v1(output_dir: Path, seed: int = 304, composition: str = "demo") -> None:
    """Render a batch (``demo``: 90 invoices, ``full``: 990, ``history``: the ordered
    history corpus) and write its manifest."""
    output_dir = Path(output_dir)
    if composition == "history":
        invoices = build_history_batch(seed)
    else:
        invoices = build_v1_batch(seed, composition)
    browser_version = render_invoices(invoices, output_dir, seed)
    hashes = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(output_dir.iterdir())
        if path.is_file() and path.name != "manifest.json"
    }
    manifest = {
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "composition": composition,
        "count": len(invoices),
        "template_ids": [t.id for t in TEMPLATE_CATALOG],
        "templates": [
            {"id": t.id, "clarity": t.clarity, "split": t.split, "layout": t.layout}
            for t in TEMPLATE_CATALOG
        ],
        "split_counts": dict(sorted(Counter(i["split"] for i in invoices).items())),
        "cell_counts": _cell_counts(invoices),
        "scope": {
            "demo": "90-invoice demonstration batch (ADR 0005), arithmetic errors only",
            "full": "spec-scale v1 corpus: every non-history error type; no recurring series",
            "history": "history corpus (ADR 0010): copies, double billing, recurring series",
        }[composition],
        "tool_versions": {
            "Faker": importlib.metadata.version("Faker"),
            "Jinja2": importlib.metadata.version("Jinja2"),
            "Pillow": importlib.metadata.version("Pillow"),
            "Playwright": importlib.metadata.version("playwright"),
            "Chromium": browser_version,
        },
        "artifact_sha256": hashes,
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
