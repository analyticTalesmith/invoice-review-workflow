"""Flag precision and recall per error type, end to end: page image -> RapidOCR + vision
reading -> checks -> verdict (milestone 3).

    uv run python spikes/checks-eval/run.py <corpus_dir> <output_dir> <dev|report> [every]

``dev`` is for iteration; ``report`` is the test split plus held-out templates, run once
the method is settled (ADR 0007). ``every`` takes every n-th page of the set, balanced by
sequence order. Each page's OCR lines and vision reply are cached under
``<output_dir>/pages``, so changing the checks only needs a rescore.

The ledger holds every earlier invoice as printed (ADR 0010 rows built from the truth),
as an accounts-payable ledger holds what was recorded before.
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from invoice_processing.checks import REASON_BY_DETAIL, CheckContext
from invoice_processing.extraction import OcrLine
from invoice_processing.generator_v1 import KNOWN_VENDOR_NAMES
from invoice_processing.ledger import LedgerEntry
from invoice_processing.verdict import check_record, decide
from invoice_processing.vision import VisionFields

REALISTIC_ERROR_RATE = 0.05


def _read_page(corpus: Path, pages: Path, page_id: str) -> dict[str, Any]:
    cached = pages / f"{page_id}.json"
    if cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))
    from invoice_processing.ocr import RapidOcrReader
    from invoice_processing.vision import VisionReader, ollama_client

    if not _readers:
        _readers.extend((RapidOcrReader(), VisionReader(ollama_client(), "qwen3-vl:4b-instruct")))
    ocr, vision = _readers
    image = corpus / f"{page_id}.png"
    started = time.perf_counter()
    lines = ocr.read(image)
    try:
        read, error = vision.read(image).model_dump(), None
    except Exception as exc:  # a failed reply leaves the page unread
        read, error = None, f"{type(exc).__name__}: {exc}"[:300]
    page = {
        "lines": [asdict(line) for line in lines],
        "read": read,
        "error": error,
        "seconds": round(time.perf_counter() - started, 2),
    }
    cached.write_text(json.dumps(page, indent=1), encoding="utf-8")
    return page


_readers: list[Any] = []


def _ocr_line(line: dict[str, Any]) -> OcrLine:
    x0, y0, x1, y1 = line["bbox"]
    return OcrLine(
        text=line["text"], page=line["page"], bbox=(x0, y0, x1, y1), confidence=line["confidence"]
    )


def _ratio(numerator: int, denominator: int) -> str:
    return f"{numerator / denominator:.1%} ({numerator}/{denominator})" if denominator else "n/a"


def _line_items_exact(read: VisionFields, printed: dict[str, Any]) -> bool:
    record = check_record(read)
    if record is None:
        return False
    keys = ("qty", "unit_price_cents", "amount_cents", "tax_category")
    return [{k: line[k] for k in keys} for line in record["line_items"]] == [
        {k: line[k] for k in keys} for line in printed["line_items"]
    ]


def main(corpus_dir: str, output_dir: str, which: str, every: str = "1") -> None:
    corpus, output = Path(corpus_dir), Path(output_dir)
    pages_dir = output / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    truths = sorted(
        (json.loads(p.read_text(encoding="utf-8")) for p in corpus.glob("inv-*.json")),
        key=lambda t: t["sequence"]["position"],
    )
    splits = {"dev"} if which == "dev" else {"test", "heldout_template"}
    chosen = [t for t in truths if t["split"] in splits][:: int(every)]
    chosen_ids = {t["id"] for t in chosen}

    earlier: list[LedgerEntry] = []
    records: list[dict[str, Any]] = []
    for truth in truths:
        printed = truth["printed_fields"]
        if truth["id"] in chosen_ids:
            page = _read_page(corpus, pages_dir, truth["id"])
            context = CheckContext(
                date.fromisoformat(truth["received_date"]), KNOWN_VENDOR_NAMES, tuple(earlier)
            )
            details = [e["detail"] for e in truth["injected_errors"]]
            record: dict[str, Any] = {
                "id": truth["id"],
                "split": truth["split"],
                "clarity": truth["clarity"],
                "scan": truth["scan"],
                "template_id": truth["template_id"],
                "tricky_kind": truth["tricky_kind"],
                "details": details,
                "seconds": page["seconds"],
            }
            if page["read"] is None:
                record |= {
                    "verdict": "review",
                    "failures": [],
                    "unconfirmed": [],
                    "unreadable": True,
                    "error": page["error"],
                }
            else:
                read = VisionFields.model_validate(page["read"])
                lines = [_ocr_line(line) for line in page["lines"]]
                decision = decide(read, lines, context)
                kept = asdict(decision)
                kept.pop("record")
                record |= kept | {"line_items_exact": _line_items_exact(read, printed)}
            records.append(record)
            print(
                f"{truth['id']} {record['verdict']:6} {record['failures']} truth={details}",
                flush=True,
            )
        earlier.append(
            LedgerEntry.from_record(
                truth["id"], printed, truth["expected_verdict"], truth["received_date"]
            )
        )

    summary = summarize(records)
    (output / f"results-{which}.json").write_text(
        json.dumps({"summary": summary, "records": records}, indent=1), encoding="utf-8"
    )
    print(report(summary))


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    erroneous = [r for r in records if r["details"]]
    correct = [r for r in records if not r["details"]]
    per_detail: dict[str, dict[str, int]] = defaultdict(Counter)
    for r in records:
        for detail in r["details"]:
            per_detail[detail]["injected"] += 1
            per_detail[detail]["found"] += detail in r["failures"]
            per_detail[detail]["caught"] += r["verdict"] != "accept"
        for detail in r["failures"]:
            per_detail[detail]["reported"] += 1
            per_detail[detail]["reported_right"] += detail in r["details"]
    verdicts = {
        group: dict(Counter(r["verdict"] for r in rows))
        for group, rows in (
            ("erroneous", erroneous),
            ("correct_plain", [r for r in correct if r["tricky_kind"] is None]),
            ("correct_tricky", [r for r in correct if r["tricky_kind"] is not None]),
        )
    }
    flag_tpr = sum(r["verdict"] == "flag" for r in erroneous) / max(1, len(erroneous))
    flag_fpr = sum(r["verdict"] == "flag" for r in correct) / max(1, len(correct))
    rate = REALISTIC_ERROR_RATE
    reweighted = (flag_tpr * rate) / (flag_tpr * rate + flag_fpr * (1 - rate) or 1)
    by_clarity = {
        clarity: {
            "pages": len(rows),
            "errors_flagged": sum(r["verdict"] == "flag" for r in rows if r["details"]),
            "errors": sum(bool(r["details"]) for r in rows),
            "correct_accepted": sum(r["verdict"] == "accept" for r in rows if not r["details"]),
            "correct": sum(not r["details"] for r in rows),
            "line_items_exact": sum(bool(r.get("line_items_exact")) for r in rows),
        }
        for clarity in ("clean", "typical", "muddled")
        if (rows := [r for r in records if r["clarity"] == clarity])
    }
    return {
        "pages": len(records),
        "per_detail": {k: dict(v) for k, v in sorted(per_detail.items())},
        "verdicts": verdicts,
        "flag_precision_at_5pct": round(reweighted, 4),
        "flag_tpr": round(flag_tpr, 4),
        "flag_fpr": round(flag_fpr, 4),
        "by_clarity": by_clarity,
        "unconfirmed_fields": dict(Counter(f for r in records for f in r["unconfirmed"])),
        "unreadable_pages": sum(r["unreadable"] for r in records),
        "median_seconds": sorted(r["seconds"] for r in records)[len(records) // 2],
    }


def report(summary: dict[str, Any]) -> str:
    rows = [
        "| Error detail | Reason | Injected | Recall (check names it) | Caught (not accepted) "
        "| Precision (when the check names it) |",
        "|---|---|---|---|---|---|",
    ]
    for detail, c in summary["per_detail"].items():
        rows.append(
            f"| {detail} | {REASON_BY_DETAIL[detail]} | {c.get('injected', 0)} "
            f"| {_ratio(c.get('found', 0), c.get('injected', 0))} "
            f"| {_ratio(c.get('caught', 0), c.get('injected', 0))} "
            f"| {_ratio(c.get('reported_right', 0), c.get('reported', 0))} |"
        )
    rows.append("")
    rows.append("| Invoices | accept | flag | review |")
    rows.append("|---|---|---|---|")
    for group, counts in summary["verdicts"].items():
        rows.append(
            f"| {group} | {counts.get('accept', 0)} | {counts.get('flag', 0)} "
            f"| {counts.get('review', 0)} |"
        )
    rows.append("")
    rows.append("| Clarity | Pages | Errors flagged | Correct accepted | Line items exact |")
    rows.append("|---|---|---|---|---|")
    for clarity, c in summary["by_clarity"].items():
        rows.append(
            f"| {clarity} | {c['pages']} | {_ratio(c['errors_flagged'], c['errors'])} "
            f"| {_ratio(c['correct_accepted'], c['correct'])} "
            f"| {_ratio(c['line_items_exact'], c['pages'])} |"
        )
    rows.append("")
    rows.append(
        f"Flag precision at a {REALISTIC_ERROR_RATE:.0%} error rate: "
        f"{summary['flag_precision_at_5pct']:.1%} (flag rate {summary['flag_tpr']:.1%} on "
        f"erroneous, {summary['flag_fpr']:.1%} on correct). Unconfirmed fields: "
        f"{summary['unconfirmed_fields']}. Unreadable pages: {summary['unreadable_pages']}. "
        f"Median {summary['median_seconds']} s/page."
    )
    return "\n".join(rows)


if __name__ == "__main__":
    main(*sys.argv[1:])
