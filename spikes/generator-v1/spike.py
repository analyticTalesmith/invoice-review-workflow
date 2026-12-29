"""Disposable proof of seeded invoice data, Jinja rendering, and truth output."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import random
import re
from pathlib import Path

from faker import Faker
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from playwright.sync_api import Browser, sync_playwright

GENERATOR_VERSION = "generator-v1-spike-0.1"
TEMPLATE_ID = "clean-spike-01"


def build_invoice(invoice_id: str, rng: random.Random, fake: Faker, *, inject_error: bool) -> dict:
    """Build one internally consistent invoice, optionally misprinting its total."""
    qty = rng.randint(1, 5)
    unit_price_cents = rng.randint(900, 4_900)
    amount_cents = qty * unit_price_cents
    tax_cents = amount_cents * 6 // 100
    total_cents = amount_cents + tax_cents

    fields = {
        "vendor_name": f"{fake.company()} (SYNTHETIC)",
        "invoice_number": f"SYN-{invoice_id[-4:]}",
        "issue_date": "2026-03-14",
        "due_date": "2026-04-13",
        "currency": "USD",
        "line_items": [
            {
                "description": "Synthetic office supplies",
                "qty": qty,
                "unit_price_cents": unit_price_cents,
                "amount_cents": amount_cents,
            }
        ],
        "subtotal_cents": amount_cents,
        "taxes": [{"label": "Sales tax", "rate": 0.06, "amount_cents": tax_cents}],
        "shipping_cents": 0,
        "discount_cents": 0,
        "total_cents": total_cents,
    }
    printed_fields = {
        **fields,
        "line_items": [dict(fields["line_items"][0])],
        "taxes": [dict(fields["taxes"][0])],
    }
    injected_errors = []
    if inject_error:
        printed_fields["total_cents"] += 100
        injected_errors.append(
            {
                "type": "arithmetic",
                "detail": "total_off_by",
                "field": "total_cents",
                "delta_cents": 100,
            }
        )

    return {
        "id": invoice_id,
        "template_id": TEMPLATE_ID,
        "split": "spike",
        "clarity": "clean",
        "scan": "none",
        "fields": fields,
        "printed_fields": printed_fields,
        "injected_errors": injected_errors,
        "sequence": {
            "position": int(invoice_id[-1]),
            "related_invoice_id": None,
            "recurring_series_id": None,
        },
        "expected_verdict": "flag" if inject_error else "accept",
        "expected_reasons": ["arithmetic"] if inject_error else [],
    }


def render_invoice(invoice: dict, template_dir: Path) -> str:
    """Render printed invoice values into deterministic HTML."""
    environment = Environment(
        loader=FileSystemLoader(template_dir),
        autoescape=select_autoescape(["html", "xml"]),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
    )
    template = environment.get_template("invoice.html.jinja")
    return template.render(invoice=invoice["printed_fields"])


def render_page(invoice: dict, html: str, browser: Browser, output: Path) -> dict:
    """Render an invoice to PDF/PNG and capture field boxes in screenshot CSS pixels."""
    page = browser.new_page(viewport={"width": 1200, "height": 1600}, device_scale_factor=1)
    page.set_content(html, wait_until="load")

    field_regions = {}
    fields = (
        "vendor_name",
        "invoice_number",
        "issue_date",
        "due_date",
        "line_item_amount",
        "subtotal_cents",
        "tax_amount_cents",
        "shipping_cents",
        "discount_cents",
        "total_cents",
    )
    for field in fields:
        box = page.locator(f'[data-field="{field}"]').first.bounding_box()
        if box is None:
            raise RuntimeError(f"No rendered box for invoice field: {field}")
        field_regions[field] = {
            "page": 1,
            "bbox": [
                round(box["x"], 2),
                round(box["y"], 2),
                round(box["x"] + box["width"], 2),
                round(box["y"] + box["height"], 2),
            ],
        }

    page.screenshot(path=str(output / f"{invoice['id']}.png"), full_page=True)
    pdf_path = output / f"{invoice['id']}.pdf"
    page.pdf(path=str(pdf_path), format="Letter", print_background=True)
    page.close()
    canonicalize_pdf_timestamps(pdf_path)
    return field_regions


def canonicalize_pdf_timestamps(pdf_path: Path) -> None:
    """Remove renderer-clock variance from this synthetic PDF's metadata."""
    content = pdf_path.read_bytes()
    for key in (b"CreationDate", b"ModDate"):
        pattern = rb"/" + key + rb" \(D:\d{14}\+00'00'\)"
        content, replacements = re.subn(
            pattern,
            b"/" + key + b" (D:20000101000000+00'00')",
            content,
        )
        if replacements != 1:
            raise RuntimeError(f"Expected one PDF {key.decode()} field; found {replacements}")
    pdf_path.write_bytes(content)


def write_batch(seed: int, output: Path, template_dir: Path) -> None:
    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)
    invoices = [
        build_invoice("inv-000001", rng, fake, inject_error=False),
        build_invoice("inv-000002", rng, fake, inject_error=True),
    ]
    output.mkdir(parents=True, exist_ok=True)
    artifact_hashes = {}

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for invoice in invoices:
                html_bytes = render_invoice(invoice, template_dir).encode()
                invoice["field_regions"] = render_page(
                    invoice, html_bytes.decode(), browser, output
                )
                truth_bytes = (
                    json.dumps(invoice, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
                ).encode()
                truth_path = output / f"{invoice['id']}.json"
                html_path = output / f"{invoice['id']}.html"
                truth_path.write_bytes(truth_bytes)
                html_path.write_bytes(html_bytes)
                artifact_hashes[truth_path.name] = hashlib.sha256(truth_bytes).hexdigest()
                artifact_hashes[html_path.name] = hashlib.sha256(html_bytes).hexdigest()
                for extension in ("pdf", "png"):
                    artifact_path = output / f"{invoice['id']}.{extension}"
                    artifact_hashes[artifact_path.name] = hashlib.sha256(
                        artifact_path.read_bytes()
                    ).hexdigest()
        finally:
            browser.close()

    manifest = {
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "template_ids": [TEMPLATE_ID],
        "counts": {"correct": 1, "arithmetic": 1},
        "scope": "disposable spike; not a Project 06 training or test split",
        "tool_versions": {
            "Faker": importlib.metadata.version("Faker"),
            "Jinja2": importlib.metadata.version("Jinja2"),
            "Playwright": importlib.metadata.version("playwright"),
            "Chromium": browser.version,
        },
        "artifact_sha256": artifact_hashes,
    }
    manifest_bytes = (
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode()
    (output / "manifest.json").write_bytes(manifest_bytes)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    write_batch(args.seed, args.output, Path(__file__).parent / "templates")


if __name__ == "__main__":
    main()
