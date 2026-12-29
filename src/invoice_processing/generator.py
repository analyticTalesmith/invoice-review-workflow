"""Seeded clean-image invoice generator for the 20-item pilot."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import random
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from faker import Faker
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

if TYPE_CHECKING:
    from playwright.sync_api import Browser

GENERATOR_VERSION = "invoice-pilot-0.1"
TEMPLATE_IDS = ("clean-blue", "clean-green", "clean-slate", "clean-amber")
ROUNDING_CASES = {
    1: (1, 50, 1),
    3: (1, 150, 1),
    5: (1, 250, 1),
    7: (1, 350, 1),
    9: (1, 450, 1),
    11: (1, 550, 1),
}


def _build_invoice(index: int, rng: random.Random, fake: Faker) -> dict[str, Any]:
    invoice_id = f"inv-{index:06d}"
    if index in ROUNDING_CASES:
        quantity, unit_price_cents, tax_rate = ROUNDING_CASES[index]
    else:
        quantity, unit_price_cents, tax_rate = rng.randint(1, 5), rng.randint(900, 4900), 6
    subtotal = quantity * unit_price_cents
    numerator = subtotal * tax_rate
    tax = (numerator + 50) // 100
    total = subtotal + tax
    injected = index >= 13
    fields = {
        "vendor_name": fake.company() + " (SYNTHETIC)",
        "invoice_number": f"SYN-{index:04d}",
        "issue_date": "2026-03-14",
        "due_date": "2026-04-13",
        "currency": "USD",
        "description": "Synthetic office supplies",
        "quantity": quantity,
        "unit_price_cents": unit_price_cents,
        "line_item_amount_cents": subtotal,
        "subtotal_cents": subtotal,
        "tax_rate_percent": tax_rate,
        "tax_cents": tax,
        "shipping_cents": 0,
        "discount_cents": 0,
        "total_cents": total,
    }
    printed = {**fields, "total_cents": total + (100 if injected else 0)}
    return {
        "id": invoice_id,
        "template_id": TEMPLATE_IDS[(index - 1) % len(TEMPLATE_IDS)],
        "split": "pilot",
        "clarity": "clean",
        "scan": "none",
        "fields": fields,
        "printed_fields": printed,
        "case_type": "arithmetic_error"
        if injected
        else ("tricky_rounding" if index in ROUNDING_CASES else "correct"),
        "injected_errors": (
            [{"type": "arithmetic", "field": "total_cents", "delta_cents": 100}] if injected else []
        ),
        "expected_verdict": "flag" if injected else "accept",
        "expected_reasons": ["arithmetic"] if injected else [],
    }


def _canonicalize_pdf(path: Path) -> None:
    content = path.read_bytes()
    for key in (b"CreationDate", b"ModDate"):
        pattern = rb"/" + key + rb" \(D:\d{14}\+00'00'\)"
        content, count = re.subn(pattern, b"/" + key + b" (D:20000101000000+00'00')", content)
        if count != 1:
            raise RuntimeError(f"Unexpected Chromium PDF {key.decode()} metadata: {count}")
    path.write_bytes(content)


def _render(
    invoice: dict[str, Any], browser: Browser, output: Path, environment: Environment
) -> None:
    html = environment.get_template(f"{invoice['template_id']}.html.jinja").render(
        invoice=invoice["printed_fields"]
    )
    page = browser.new_page(viewport={"width": 1200, "height": 1600}, device_scale_factor=1)
    page.set_content(html, wait_until="load")
    regions = {}
    for field in (
        "vendor_name",
        "invoice_number",
        "issue_date",
        "due_date",
        "line_item_amount_cents",
        "subtotal_cents",
        "tax_cents",
        "shipping_cents",
        "discount_cents",
        "total_cents",
    ):
        box = page.locator(f'[data-field="{field}"]').first.bounding_box()
        if box is None:
            raise RuntimeError(f"Missing field region: {field}")
        regions[field] = {
            "page": 1,
            "bbox": [
                round(box["x"], 2),
                round(box["y"], 2),
                round(box["x"] + box["width"], 2),
                round(box["y"] + box["height"], 2),
            ],
        }
    invoice["field_regions"] = regions
    page.screenshot(path=str(output / f"{invoice['id']}.png"), full_page=True)
    pdf_path = output / f"{invoice['id']}.pdf"
    page.pdf(path=str(pdf_path), format="Letter", print_background=True)
    page.close()
    _canonicalize_pdf(pdf_path)
    (output / f"{invoice['id']}.html").write_text(html, encoding="utf-8", newline="\n")
    (output / f"{invoice['id']}.json").write_text(
        json.dumps(invoice, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def generate_pilot(output_dir: Path, seed: int = 304) -> None:
    """Write twenty seeded HTML, PDF, PNG, truth, and manifest artifacts."""
    browser_cache = Path(__file__).resolve().parents[2] / ".cache" / "playwright-browsers"
    if browser_cache.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browser_cache))
    from playwright.sync_api import sync_playwright

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        autoescape=select_autoescape(["html", "xml"]),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
    )
    invoices = [_build_invoice(index, rng, fake) for index in range(1, 21)]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        browser_version = browser.version
        try:
            for invoice in invoices:
                _render(invoice, browser, output_dir, env)
        finally:
            browser.close()
    hashes = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(output_dir.iterdir())
        if path.is_file()
    }
    manifest = {
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "count": 20,
        "template_ids": list(TEMPLATE_IDS),
        "counts": {"accept": 12, "arithmetic": 8, "rounding_cases": 6},
        "split": "pilot",
        "scope": "small clean synthetic pilot; not final dataset contract",
        "tool_versions": {
            "Faker": importlib.metadata.version("Faker"),
            "Jinja2": importlib.metadata.version("Jinja2"),
            "Playwright": importlib.metadata.version("playwright"),
            "Chromium": browser_version,
        },
        "artifact_sha256": hashes,
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
