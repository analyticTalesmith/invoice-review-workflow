import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from typing import Any, cast

from PIL import Image

from invoice_processing.generator_v1 import TEMPLATE_CATALOG, build_v1_batch, generate_v1


def test_catalog_and_batch_cover_the_documented_factorial_design() -> None:
    assert len(TEMPLATE_CATALOG) == 24
    assert Counter(template.clarity for template in TEMPLATE_CATALOG) == {
        "clean": 8,
        "typical": 8,
        "muddled": 8,
    }
    assert Counter(
        template.clarity for template in TEMPLATE_CATALOG if template.split == "heldout_template"
    ) == {
        "clean": 3,
        "typical": 3,
        "muddled": 2,
    }

    invoices = build_v1_batch(seed=304)

    assert len(invoices) == 90
    assert len({invoice["template_id"] for invoice in invoices}) == 24
    assert all(invoice["supplier"]["address"] for invoice in invoices)
    assert all(invoice["bill_to"]["address"] for invoice in invoices)
    assert all(
        (invoice["ship_to"] is not None) == (invoice["invoice_type"] == "physical_goods")
        for invoice in invoices
    )
    assert any(invoice["optional_details"] for invoice in invoices)
    assert all(
        invoice["expected_verdict"] == ("flag" if invoice["injected_errors"] else "accept")
        for invoice in invoices
    )

    counts = Counter(
        (invoice["clarity"], invoice["scan"], invoice["expected_verdict"]) for invoice in invoices
    )
    for clarity in ("clean", "typical", "muddled"):
        for scan in ("none", "light", "heavy"):
            assert counts[(clarity, scan, "accept")] == 6
            assert counts[(clarity, scan, "flag")] == 4


def test_rendered_batch_is_reproducible_and_regions_fit_scanned_pages(tmp_path: Path) -> None:
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    generate_v1(first_dir, seed=304)
    generate_v1(second_dir, seed=304)

    first_files = {path.name: path.read_bytes() for path in first_dir.iterdir() if path.is_file()}
    second_files = {path.name: path.read_bytes() for path in second_dir.iterdir() if path.is_file()}
    assert first_files == second_files

    manifest = cast(dict[str, Any], json.loads(first_files["manifest.json"]))
    assert manifest["count"] == 90
    assert set(manifest["template_ids"]) == {template.id for template in TEMPLATE_CATALOG}
    assert set(manifest["artifact_sha256"]) == set(first_files) - {"manifest.json"}
    for name, content in first_files.items():
        if name != "manifest.json":
            assert sha256(content).hexdigest() == manifest["artifact_sha256"][name]

    truths = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(first_dir.glob("inv-*.json"))
    ]
    assert len(truths) == 90
    for truth in truths:
        image_path = first_dir / f"{truth['id']}.png"
        with Image.open(image_path) as image:
            width, height = image.size
            for region in truth["field_regions"].values():
                boxes = cast(list[dict[str, Any]], region if isinstance(region, list) else [region])
                for box in boxes:
                    x0, y0, x1, y1 = box["bbox"]
                    assert 0 <= x0 < x1 <= width
                    assert 0 <= y0 < y1 <= height
                    assert len(box["quad"]) == 4
                    assert all(0 <= x <= width and 0 <= y <= height for x, y in box["quad"])

    scan_examples = {
        truth["scan"]: (first_dir / f"{truth['id']}.png").read_bytes()
        for truth in truths
        if truth["clarity"] == "clean"
    }
    assert len(scan_examples) == 3
