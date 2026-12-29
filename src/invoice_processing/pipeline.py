"""Composition for the synthetic image-to-verdict pilot."""

import json
from pathlib import Path
from typing import Any

from invoice_processing.checks import classify
from invoice_processing.extraction import extract_invoice
from invoice_processing.ocr import RapidOcrReader
from invoice_processing.schemas import Classification, Extraction


def classify_image(
    image_path: Path, reader: RapidOcrReader | None = None
) -> tuple[Extraction, Classification]:
    """Read one local image and return extracted fields with arithmetic verdict."""
    extraction = extract_invoice((reader or RapidOcrReader()).read(image_path))
    return extraction, classify(extraction)


def evaluate_pilot(batch_dir: Path, reader: RapidOcrReader | None = None) -> dict[str, Any]:
    """Compare local OCR and verdicts against every synthetic truth record."""
    outcomes: list[dict[str, Any]] = []
    field_matches: dict[str, list[bool]] = {}
    active_reader = reader or RapidOcrReader()
    for truth_path in sorted(Path(batch_dir).glob("inv-*.json")):
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        extraction, result = classify_image(truth_path.with_suffix(".png"), reader=active_reader)
        expected = truth["printed_fields"]
        actual = extraction.fields.model_dump()
        actual["tax_cents"] = sum(tax.amount_cents for tax in extraction.fields.taxes)
        fields_to_compare = (
            "vendor_name",
            "invoice_number",
            "issue_date",
            "due_date",
            "quantity",
            "unit_price_cents",
            "line_item_amount_cents",
            "subtotal_cents",
            "tax_cents",
            "shipping_cents",
            "discount_cents",
            "total_cents",
        )
        for name in fields_to_compare:
            field_matches.setdefault(name, []).append(actual.get(name) == expected.get(name))
        verdict_matches = result.verdict == truth["expected_verdict"]
        outcomes.append(
            {
                "invoice_id": truth["id"],
                "expected_verdict": truth["expected_verdict"],
                "actual_verdict": result.verdict,
                "verdict_match": verdict_matches,
                "reasons": result.reasons,
            }
        )
    if not outcomes:
        raise ValueError(f"No invoice truth files found in {batch_dir}")
    total_field_matches = sum(sum(matches) for matches in field_matches.values())
    total_field_values = sum(len(matches) for matches in field_matches.values())
    return {
        "count": len(outcomes),
        "verdict_matches": sum(outcome["verdict_match"] for outcome in outcomes),
        "verdict_accuracy": sum(outcome["verdict_match"] for outcome in outcomes) / len(outcomes),
        "field_accuracy": {
            name: {
                "matches": sum(matches),
                "count": len(matches),
                "accuracy": sum(matches) / len(matches),
            }
            for name, matches in field_matches.items()
        },
        "overall_field_accuracy": total_field_matches / total_field_values,
        "ocr_versions": RapidOcrReader.versions(),
        "outcomes": outcomes,
        "scope": "synthetic pilot measurement only; accept is not payment approval",
    }
