import json
from hashlib import sha256
from pathlib import Path
from typing import Any, cast

from PIL import Image

from invoice_processing.checks import classify
from invoice_processing.extraction import OcrLine, extract_invoice
from invoice_processing.generator import generate_pilot
from invoice_processing.ocr import RapidOcrReader
from invoice_processing.pipeline import evaluate_pilot


def make_ocr_lines(total: str) -> list[OcrLine]:
    texts = [
        "INVOICE",
        "Example Works (SYNTHETIC)",
        "Invoice #: SYN-0001",
        "Issue date: 2026-03-14",
        "Due date: 2026-04-13",
        "Description Qty Unit price Amount",
        "Synthetic office supplies 2 25.00 50.00",
        "Subtotal 50.00",
        "Sales tax (6%) 3.00",
        "Shipping 0.00",
        "Discount 0.00",
        f"Total (USD) {total}",
    ]
    return [
        OcrLine(text=text, page=1, bbox=(10, index * 30, 400, index * 30 + 20), confidence=99.0)
        for index, text in enumerate(texts)
    ]


def test_extracts_fields_with_page_evidence_and_accepts_consistent_invoice() -> None:
    extraction = extract_invoice(make_ocr_lines("53.00"))

    assert extraction.fields.invoice_number == "SYN-0001"
    assert extraction.fields.subtotal_cents == 5_000
    assert extraction.fields.taxes[0].amount_cents == 300
    assert extraction.evidence["total_cents"].quote == "Total (USD) 53.00"
    assert extraction.evidence["total_cents"].page == 1
    assert extraction.evidence["total_cents"].bbox == (10, 330, 400, 350)
    assert classify(extraction).verdict == "accept"
    assert classify(extraction).reasons == []


def test_flags_total_arithmetic_error() -> None:
    extraction = extract_invoice(make_ocr_lines("54.00"))

    result = classify(extraction)

    assert result.verdict == "flag"
    assert result.reasons == ["arithmetic"]
    assert result.failed_checks == ["invoice_total"]


def test_extracts_split_line_item_values_using_the_shared_row_region() -> None:
    lines = make_ocr_lines("53.00")
    lines[6:7] = [
        OcrLine("Synthetic office supplies", 1, (20, 180, 240, 200), 99.0),
        OcrLine("2", 1, (450, 180, 465, 200), 99.0),
        OcrLine("$25.00", 1, (550, 180, 625, 200), 99.0),
        OcrLine("$50.00", 1, (700, 180, 775, 200), 99.0),
    ]

    extraction = extract_invoice(lines)

    assert extraction.fields.quantity == 2
    assert extraction.fields.unit_price_cents == 2_500
    assert extraction.fields.line_item_amount_cents == 5_000
    assert extraction.evidence["line_item_amount_cents"].quote == "$50.00"


def test_normalizes_ocr_letter_o_in_money_and_keeps_the_raw_quote() -> None:
    lines = make_ocr_lines("53.00")
    lines[10] = OcrLine("Discount $o.00", 1, (10, 300, 400, 320), 98.0)

    extraction = extract_invoice(lines)

    assert extraction.fields.discount_cents == 0
    assert extraction.evidence["discount_cents"].quote == "Discount $o.00"


def test_rapidocr_reader_maps_text_confidence_and_in_bounds_regions(tmp_path: Path) -> None:
    image_path = tmp_path / "synthetic.png"
    Image.new("RGB", (200, 100), "white").save(image_path)

    class FakeEngine:
        def __call__(self, image_path: str) -> object:
            assert image_path == str(tmp_path / "synthetic.png")
            return type(
                "Result",
                (),
                {
                    "boxes": [[(10.2, 20.1), (110.8, 20.1), (110.8, 45.7), (10.2, 45.7)]],
                    "txts": ("Invoice #: SYN-0001",),
                    "scores": (0.98,),
                },
            )()

    reader = RapidOcrReader()
    cast(Any, reader)._engine = FakeEngine()

    lines = reader.read(image_path)

    assert lines == [
        OcrLine(text="Invoice #: SYN-0001", page=1, bbox=(10, 20, 111, 46), confidence=0.98)
    ]


def test_pilot_batch_is_balanced_and_byte_reproducible(tmp_path: Path) -> None:
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    generate_pilot(first_dir, seed=304)
    generate_pilot(second_dir, seed=304)

    first_files: dict[str, bytes] = {
        path.name: path.read_bytes() for path in first_dir.iterdir() if path.is_file()
    }
    second_files: dict[str, bytes] = {
        path.name: path.read_bytes() for path in second_dir.iterdir() if path.is_file()
    }
    assert first_files == second_files

    manifest = cast(dict[str, Any], json.loads(first_files["manifest.json"]))
    assert manifest["seed"] == 304
    assert manifest["count"] == 20
    assert manifest["counts"] == {"accept": 12, "arithmetic": 8, "rounding_cases": 6}
    assert manifest["split"] == "pilot"
    assert set(manifest["artifact_sha256"]) == set(first_files) - {"manifest.json"}
    for name, content in first_files.items():
        if name != "manifest.json":
            assert sha256(content).hexdigest() == manifest["artifact_sha256"][name]

    invoices: list[dict[str, Any]] = [
        json.loads(first_files[name])
        for name in sorted(first_files)
        if name.startswith("inv-") and name.endswith(".json")
    ]
    assert len(invoices) == 20
    assert sum(invoice["expected_verdict"] == "accept" for invoice in invoices) == 12
    assert sum(invoice["expected_verdict"] == "flag" for invoice in invoices) == 8
    assert sum(invoice["case_type"] == "tricky_rounding" for invoice in invoices) == 6
    assert all(invoice["split"] == "pilot" for invoice in invoices)


def test_rapidocr_classifies_the_full_synthetic_pilot_against_truth(tmp_path: Path) -> None:
    batch_dir = tmp_path / "batch"
    generate_pilot(batch_dir, seed=304)

    report = evaluate_pilot(batch_dir)

    assert report["count"] == 20
    assert report["verdict_matches"] == 20
    assert report["verdict_accuracy"] == 1.0
    assert report["overall_field_accuracy"] == 1.0
    assert all(result["accuracy"] == 1.0 for result in report["field_accuracy"].values())
    assert report["ocr_versions"] == {
        "engine": "RapidOCR 3.10.1",
        "runtime": "ONNX Runtime 1.32.0",
    }
