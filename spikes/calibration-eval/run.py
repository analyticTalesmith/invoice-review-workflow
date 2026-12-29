"""Calibration and the clarity x scan heatmap (milestone 5), from cached page readings.

    uv run python spikes/calibration-eval/run.py <corpus_dir> <checks_dir> <output_dir>

``checks_dir`` is a ``spikes/checks-eval`` output: its ``pages/`` cache and its
``results-report.json`` verdicts. No page is read again. Field confidence is fitted on the
dev pages (``confidence.fit_rates``) and measured on the test split plus held-out
templates (ADR 0011).
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from invoice_processing.checks import vendor_key
from invoice_processing.confidence import (
    FIELD_RATES,
    expected_calibration_error,
    fit_rates,
    invoice_confidence,
    reliability,
)
from invoice_processing.extraction import OcrLine
from invoice_processing.reconcile import reconcile
from invoice_processing.vision import VisionFields

CLARITIES = ("clean", "typical", "muddled")
SCANS = ("none", "light", "heavy")


def _lines(page: dict[str, Any]) -> list[OcrLine]:
    return [
        OcrLine(
            text=line["text"],
            page=line["page"],
            bbox=(line["bbox"][0], line["bbox"][1], line["bbox"][2], line["bbox"][3]),
            confidence=line["confidence"],
        )
        for line in page["lines"]
    ]


def _correct(field: str, value: Any, printed: Any) -> bool:
    if field == "vendor_name" and value is not None and printed is not None:
        return vendor_key(value) == vendor_key(printed)
    return value == printed


def field_observations(corpus: Path, pages: Path, report: bool) -> list[dict[str, Any]]:
    """One row per key field of each cached page in the chosen set."""
    rows: list[dict[str, Any]] = []
    for path in sorted(pages.glob("inv-*.json")):
        truth = json.loads((corpus / path.name).read_text(encoding="utf-8"))
        if (truth["split"] != "dev") != report:
            continue
        page = json.loads(path.read_text(encoding="utf-8"))
        cell = {"id": truth["id"], "clarity": truth["clarity"], "scan": truth["scan"]}
        if page["read"] is None:
            rows.append(cell | {"field": None, "status": None, "correct": False})
            continue
        readings = reconcile(VisionFields.model_validate(page["read"]), _lines(page))
        for field, reading in readings.items():
            printed = truth["printed_fields"][field]
            rows.append(
                cell
                | {
                    "field": field,
                    "status": reading.status,
                    "reason": reading.reason,
                    "correct": _correct(field, reading.value, printed),
                }
            )
    return rows


def main(corpus_dir: str, checks_dir: str, output_dir: str) -> None:
    corpus, checks, output = Path(corpus_dir), Path(checks_dir), Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    dev = field_observations(corpus, checks / "pages", report=False)
    rates = fit_rates((r["status"], r["correct"]) for r in dev if r["field"])
    dev_counts = Counter((r["status"], r["correct"]) for r in dev if r["field"])

    test = field_observations(corpus, checks / "pages", report=True)
    fields = [r for r in test if r["field"]]
    field_pairs = [(FIELD_RATES[r["status"]], r["correct"]) for r in fields]
    by_page: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in fields:
        by_page[r["id"]].append(r)
    page_pairs = [
        (invoice_confidence(r["status"] for r in rows), all(r["correct"] for r in rows))
        for rows in by_page.values()
    ]
    field_bins = reliability(field_pairs)
    page_bins = reliability(page_pairs)

    verdicts = json.loads((checks / "results-report.json").read_text(encoding="utf-8"))
    heatmap: dict[str, dict[str, dict[str, int]]] = {}
    for clarity in CLARITIES:
        heatmap[clarity] = {}
        for scan in SCANS:
            rows = [r for r in test if (r["clarity"], r["scan"]) == (clarity, scan)]
            pages = [v for v in verdicts["records"] if (v["clarity"], v["scan"]) == (clarity, scan)]
            heatmap[clarity][scan] = {
                "fields": sum(7 if r["field"] is None else 1 for r in rows),
                "fields_correct": sum(r["correct"] for r in rows if r["field"]),
                "pages": len(pages),
                "handled_right": sum(
                    (v["verdict"] != "accept") if v["details"] else (v["verdict"] == "accept")
                    for v in pages
                ),
                "errors": sum(bool(v["details"]) for v in pages),
                "errors_accepted": sum(
                    bool(v["details"]) and v["verdict"] == "accept" for v in pages
                ),
            }
    summary = {
        "dev_field_counts": {f"{s}/{ok}": n for (s, ok), n in sorted(dev_counts.items())},
        "fitted_rates": {k: round(v, 4) for k, v in rates.items()},
        "shipped_rates": FIELD_RATES,
        "report_fields": len(fields),
        "report_status_accuracy": {
            status: {
                "count": len(group := [r for r in fields if r["status"] == status]),
                "correct": sum(r["correct"] for r in group),
            }
            for status in ("confirmed", "unconfirmed", "absent")
        },
        "report_unconfirmed_reasons": dict(
            Counter(r["reason"] for r in fields if r["status"] == "unconfirmed")
        ),
        "field_reliability": field_bins,
        "field_ece": round(expected_calibration_error(field_bins), 4),
        "page_reliability": page_bins,
        "page_ece": round(expected_calibration_error(page_bins), 4),
        "unread_pages": sum(r["field"] is None for r in test),
        "heatmap": heatmap,
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "heatmap"}, indent=1))
    for clarity in CLARITIES:
        print(clarity, {s: heatmap[clarity][s] for s in SCANS})


if __name__ == "__main__":
    main(*sys.argv[1:])
