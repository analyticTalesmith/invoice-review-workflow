"""Field accuracy of the combined readers (RapidOCR + vision model) on clean pages.

    uv run python spikes/extraction-eval/run.py <corpus_dir> <output_dir> [model]

Pages: every clean-tier page in the ``test`` split and on held-out templates. Neither set
was used to choose the readers. Writes per-page records and ``results.json``; prints
Markdown tables.
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from invoice_processing.ocr import RapidOcrReader
from invoice_processing.reconcile import FieldReading, reconcile
from invoice_processing.vision import VisionReader, ollama_client

FIELDS = (
    "vendor_name",
    "vendor_tax_id",
    "invoice_number",
    "issue_date",
    "due_date",
    "subtotal_cents",
    "total_cents",
)
SETS = ("test", "heldout_template")


def _correct(field: str, reading: FieldReading, printed: Any) -> bool:
    if isinstance(printed, str) and isinstance(reading.value, str):
        read, truth = " ".join(reading.value.split()), " ".join(printed.split())
        if field == "vendor_name":
            # Some layouts uppercase the name in CSS; the truth holds the HTML text, and
            # vendor identity is matched without case anyway.
            return read.casefold() == truth.casefold()
        return read == truth
    return reading.value == printed


def _on_target(reading: FieldReading, region: Any) -> bool | None:
    """Whether the evidence box overlaps the field's printed region."""
    if reading.evidence is None or region is None:
        return None
    region = region[0] if isinstance(region, list) else region
    x0, y0, x1, y1 = reading.evidence.bbox
    rx0, ry0, rx1, ry1 = region["bbox"]
    return x0 < rx1 and x1 > rx0 and y0 < ry1 and y1 > ry0


def main(corpus_dir: str, output_dir: str, model: str = "qwen3-vl:4b-instruct") -> None:
    corpus, output = Path(corpus_dir), Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    truths = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(corpus.glob("inv-*.json"))]
    pages = [t for t in truths if t["clarity"] == "clean" and t["split"] in SETS]
    ocr, vision = RapidOcrReader(), VisionReader(ollama_client(), model)
    records: list[dict[str, Any]] = []
    for truth in pages:
        image = corpus / f"{truth['id']}.png"
        started = time.perf_counter()
        lines = ocr.read(image)
        try:
            read = vision.read(image)
            error = None
        except Exception as exc:  # a failed reply leaves every field unread
            read, error = None, f"{type(exc).__name__}: {exc}"[:300]
        seconds = time.perf_counter() - started
        fields: dict[str, Any] = {}
        for field in FIELDS:
            printed = truth["printed_fields"][field]
            if read is None:
                fields[field] = {"status": "error", "correct": printed is None}
                continue
            reading = reconcile(read, lines)[field]
            fields[field] = {
                "value": reading.value,
                "printed": printed,
                "status": reading.status,
                "reason": reading.reason,
                "correct": _correct(field, reading, printed),
                "evidence_on_target": _on_target(reading, truth["field_regions"].get(field)),
            }
        record = {
            "page": truth["id"],
            "split": truth["split"],
            "scan": truth["scan"],
            "template_id": truth["template_id"],
            "seconds": seconds,
            "error": error,
            "fields": fields,
        }
        records.append(record)
        (output / f"{truth['id']}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")

    def summary(group: list[dict[str, Any]]) -> dict[str, Any]:
        cells = [f for r in group for f in r["fields"].values()]
        confirmed = [f for f in cells if f["status"] == "confirmed"]
        wrong = [f for f in cells if not f["correct"]]
        missing = [f for f in cells if f.get("printed", "") is None]
        on_target = [
            f["evidence_on_target"] for f in confirmed if f["evidence_on_target"] is not None
        ]
        return {
            "pages": len(group),
            "fields": len(cells),
            "accuracy": sum(f["correct"] for f in cells) / len(cells),
            "confirmed_share": len(confirmed) / len(cells),
            "confirmed_accuracy": sum(f["correct"] for f in confirmed) / max(1, len(confirmed)),
            "wrong": len(wrong),
            "wrong_flagged": sum(f["status"] != "confirmed" for f in wrong) / max(1, len(wrong)),
            "evidence_on_target": sum(on_target) / max(1, len(on_target)),
            "not_printed": len(missing),
            "not_printed_read_as_missing": sum(f["correct"] for f in missing)
            / max(1, len(missing)),
        }

    by_set = {s: summary([r for r in records if r["split"] == s]) for s in SETS}
    by_scan: dict[str, dict[str, Any]] = {}
    for scan in ("none", "light", "heavy"):
        by_scan[scan] = summary([r for r in records if r["scan"] == scan])
    field_acc: dict[str, dict[str, float]] = defaultdict(dict)
    for s in SETS:
        group = [r for r in records if r["split"] == s]
        for field in FIELDS:
            field_acc[field][s] = sum(r["fields"][field]["correct"] for r in group) / len(group)
    seconds = sorted(r["seconds"] for r in records)
    results = {
        "model": model,
        "by_set": by_set,
        "by_scan": by_scan,
        "by_field": field_acc,
        "median_seconds": seconds[len(seconds) // 2],
        "errors": sum(r["error"] is not None for r in records),
        "records": records,
    }
    (output / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    header = (
        "| Set | Pages | Field accuracy | Confirmed | Confirmed accuracy"
        " | Wrong values flagged | Evidence on target | Not-printed read as missing |"
    )
    print(header)
    print("|---|---|---|---|---|---|---|---|")
    for name, s in [*by_set.items(), *[(f"scan {k}", v) for k, v in by_scan.items()]]:
        print(
            f"| {name} | {s['pages']} | {s['accuracy']:.1%} | {s['confirmed_share']:.1%} | "
            f"{s['confirmed_accuracy']:.1%} | {s['wrong_flagged']:.0%} of {s['wrong']} | "
            f"{s['evidence_on_target']:.1%} | "
            f"{s['not_printed_read_as_missing']:.0%} of {s['not_printed']} |"
        )
    print("\n| Field | test | held-out templates |\n|---|---|---|")
    for field in FIELDS:
        print(
            f"| {field} | {field_acc[field]['test']:.1%}"
            f" | {field_acc[field]['heldout_template']:.1%} |"
        )
    print(
        f"\nmedian {results['median_seconds']:.1f} s/page,"
        f" {results['errors']} failed vision replies"
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
