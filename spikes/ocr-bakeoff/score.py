"""Score engine outputs from run_engine.py against generator ground truth.

    uv run python spikes/ocr-bakeoff/score.py <runs_dir> <corpus_dir>

Prints Markdown tables and writes ``<runs_dir>/results.json``.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path
from typing import Any

from invoice_processing.extraction import OcrLine
from invoice_processing.ocr_eval import FieldScore, score_page, summarize

KEY_FIELDS = (
    "vendor_name",
    "vendor_tax_id",
    "invoice_number",
    "issue_date",
    "due_date",
    "subtotal_cents",
    "taxes",
    "total_cents",
)
CLARITY = ("clean", "typical", "muddled")
SCANS = ("none", "light", "heavy")


def _lines(path: Path) -> tuple[list[OcrLine], float]:
    data = json.loads(path.read_text(encoding="utf-8"))
    lines = [
        OcrLine(text=line["text"], page=1, bbox=tuple(line["bbox"]), confidence=line["confidence"])
        for line in data["lines"]
    ]
    return lines, data["seconds"]


def score_engine(engine_dir: Path, corpus: Path) -> dict[str, Any]:
    by_cell: dict[str, list[FieldScore]] = {}
    by_field: dict[str, list[FieldScore]] = {}
    seconds: list[float] = []
    worst: list[tuple[float, str, FieldScore]] = []
    for page in sorted(engine_dir.glob("inv-*.json")):
        truth = json.loads((corpus / page.name).read_text(encoding="utf-8"))
        html = (corpus / f"{page.stem}.html").read_text(encoding="utf-8")
        lines, page_seconds = _lines(page)
        seconds.append(page_seconds)
        for score in score_page(html, truth["field_regions"], lines):
            group = score.field if score.field in (*KEY_FIELDS, "line_items") else "other"
            by_field.setdefault(group, []).append(score)
            if score.field in KEY_FIELDS:
                by_cell.setdefault(f"{truth['clarity']}/{truth['scan']}", []).append(score)
                worst.append((score.cer, page.stem, score))
    run = json.loads((engine_dir / "_run.json").read_text(encoding="utf-8"))
    all_key = [s for f in KEY_FIELDS for s in by_field.get(f, [])]
    worst.sort(key=lambda item: -item[0])
    return {
        "versions": run["versions"],
        "load_seconds": run["load_seconds"],
        "pages": len(seconds),
        "median_seconds": statistics.median(seconds),
        "p95_seconds": sorted(seconds)[int(0.95 * (len(seconds) - 1))],
        "key_fields": summarize(all_key),
        "line_items": summarize(by_field.get("line_items", [])),
        "by_cell": {cell: summarize(scores) for cell, scores in sorted(by_cell.items())},
        "by_field": {field: summarize(scores) for field, scores in sorted(by_field.items())},
        "worst": [
            {
                "page": page,
                "field": s.field,
                "cer": cer,
                "reference": s.reference,
                "ocr": s.ocr_text,
            }
            for cer, page, s in worst[:15]
        ],
    }


def main(runs_dir: str, corpus_dir: str) -> None:
    runs, corpus = Path(runs_dir), Path(corpus_dir)
    results = {
        engine.name: score_engine(engine, corpus)
        for engine in sorted(runs.iterdir())
        if engine.is_dir() and (engine / "_run.json").exists()
    }
    (runs / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    print(
        "| Engine | Pages | Key-field exact | Key-field CER | Line-item exact"
        " | s/page (median, p95) |"
    )
    print("|---|---|---|---|---|---|")
    for name, r in results.items():
        k, li = r["key_fields"], r["line_items"]
        print(
            f"| {name} | {r['pages']} | {k['exact']:.1%} | {k['mean_cer']:.2%} | "
            f"{li['exact']:.1%} | {r['median_seconds']:.2f}, {r['p95_seconds']:.2f} |"
        )
    print("\nKey-field exact-read rate by clarity / scan:\n")
    print("| Cell | " + " | ".join(results) + " |")
    print("|---|" + "---|" * len(results))
    for clarity in CLARITY:
        for scan in SCANS:
            cell = f"{clarity}/{scan}"
            row = [f"{r['by_cell'].get(cell, {}).get('exact', 0):.1%}" for r in results.values()]
            print(f"| {cell} | " + " | ".join(row) + " |")
    print("\nExact-read rate by field:\n")
    print("| Field | " + " | ".join(results) + " |")
    print("|---|" + "---|" * len(results))
    for field in (*KEY_FIELDS, "line_items", "other"):
        row = [f"{r['by_field'].get(field, {}).get('exact', 0):.1%}" for r in results.values()]
        print(f"| {field} | " + " | ".join(row) + " |")


if __name__ == "__main__":
    main(*sys.argv[1:3])
