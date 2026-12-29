"""History checks end to end (milestone 4): page image -> RapidOCR + vision reading ->
checks against a SQLite ledger -> verdict, over the history corpus in arrival order.

    uv run python spikes/history-eval/run.py <corpus_dir> <output_dir>

Every page is processed in sequence, because each one is checked against the ledger of
pages before it. A file whose SHA-256 is already in the ledger is skipped before reading.
The ledger holds what was *read*, so a misread earlier page can hide or cause a later
history flag; that is part of what this measures. Readings are cached under
``<output_dir>/pages`` (the same cache format as ``spikes/checks-eval``).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from invoice_processing.checks import REASON_BY_DETAIL, CheckContext
from invoice_processing.generator_v1 import KNOWN_VENDOR_NAMES, RECURRING_CADENCES
from invoice_processing.ledger import Ledger, LedgerEntry
from invoice_processing.verdict import decide, ledger_entry
from invoice_processing.vision import VisionFields

# The milestone 3 harness's page reader and cache, loaded by path (both files are run.py).
_spec = importlib.util.spec_from_file_location(
    "checks_eval_run", Path(__file__).resolve().parents[1] / "checks-eval" / "run.py"
)
assert _spec is not None and _spec.loader is not None
_checks_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_checks_eval)
_ocr_line, _ratio, _read_page = _checks_eval._ocr_line, _checks_eval._ratio, _checks_eval._read_page

HISTORY_DETAILS = (
    "duplicate_copy",
    "double_billing",
    "recurring_two_in_period",
    "recurring_amount_change",
    "recurring_extra_line",
)


def main(corpus_dir: str, output_dir: str) -> None:
    corpus, output = Path(corpus_dir), Path(output_dir)
    pages_dir = output / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = output / "ledger.sqlite"
    ledger_path.unlink(missing_ok=True)
    ledger = Ledger(ledger_path)
    truths = sorted(
        (json.loads(p.read_text(encoding="utf-8")) for p in corpus.glob("inv-*.json")),
        key=lambda t: t["sequence"]["position"],
    )
    records: list[dict[str, Any]] = []
    for truth in truths:
        digest = hashlib.sha256((corpus / f"{truth['id']}.png").read_bytes()).hexdigest()
        record: dict[str, Any] = {
            "id": truth["id"],
            "case_type": truth["case_type"],
            "split": truth["split"],
            "clarity": truth["clarity"],
            "scan": truth["scan"],
            "details": [e["detail"] for e in truth["injected_errors"]],
            "expected_verdict": truth["expected_verdict"],
            "related_truth": truth["sequence"]["related_invoice_id"],
        }
        if (earlier_id := ledger.seen(digest)) is not None:
            record |= {"verdict": "skip", "failures": [], "related": {"same_file": earlier_id}}
        else:
            page = _read_page(corpus, pages_dir, truth["id"])
            context = CheckContext(
                date.fromisoformat(truth["received_date"]),
                KNOWN_VENDOR_NAMES,
                earlier=ledger.entries(),
                cadences=RECURRING_CADENCES,
            )
            if page["read"] is None:
                entry = LedgerEntry(
                    truth["id"], None, None, None, None, (), "review", truth["received_date"]
                )
                record |= {"verdict": "review", "failures": [], "related": {}, "unreadable": True}
            else:
                read = VisionFields.model_validate(page["read"])
                decision = decide(read, [_ocr_line(line) for line in page["lines"]], context)
                entry = ledger_entry(truth["id"], read, decision, truth["received_date"])
                kept = asdict(decision)
                kept.pop("record")
                record |= kept
            record["seconds"] = page["seconds"]
            ledger.record(entry, digest)
        records.append(record)
        print(
            f"{truth['id']} {truth['case_type']:14} {record['verdict']:6} "
            f"{record['failures']} truth={record['details']}",
            flush=True,
        )
    summary = summarize(records)
    (output / "results.json").write_text(
        json.dumps({"summary": summary, "records": records}, indent=1), encoding="utf-8"
    )
    print(report(summary))


def _verdicts(rows: list[dict[str, Any]]) -> dict[str, int]:
    return dict(Counter(r["verdict"] for r in rows))


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    per_detail: dict[str, Counter[str]] = defaultdict(Counter)
    for r in records:
        for detail in r["details"]:
            per_detail[detail]["injected"] += 1
            per_detail[detail]["found"] += detail in r["failures"]
            per_detail[detail]["caught"] += r["verdict"] in ("flag", "review")
            per_detail[detail]["right_related"] += (
                r.get("related", {}).get(detail) == r["related_truth"]
            )
        for detail in r["failures"]:
            if detail in HISTORY_DETAILS:
                per_detail[detail]["reported"] += 1
                per_detail[detail]["reported_right"] += detail in r["details"]
    by_case = {
        case: _verdicts([r for r in records if r["case_type"] == case])
        for case in sorted({r["case_type"] for r in records})
    }
    history_errors = [r for r in records if r["details"]]
    no_history = [r for r in records if not r["details"] and r["case_type"] != "same_file"]

    def history_flags(rows: list[dict[str, Any]]) -> int:
        return sum(any(f in HISTORY_DETAILS for f in r["failures"]) for r in rows)

    false_alarm_groups = {
        "recurring": [r for r in records if r["case_type"] == "recurring"],
        "repeat_order": [r for r in records if r["case_type"] == "repeat_order"],
        "other_correct": [r for r in records if r["case_type"] in ("correct", "tricky_correct")],
    }
    by_split = {
        split: {
            "history_errors": len(rows_e := [r for r in rows if r["details"]]),
            "found": sum(all(d in r["failures"] for d in r["details"]) for r in rows_e),
            "caught": sum(r["verdict"] in ("flag", "review") for r in rows_e),
            "no_history": len(rows_n := [r for r in rows if not r["details"]]),
            "history_false_alarms": history_flags(
                [r for r in rows_n if r["case_type"] != "same_file"]
            ),
        }
        for split in ("dev", "test", "heldout_template")
        if (rows := [r for r in records if r["split"] == split])
    }
    same_file = [r for r in records if r["case_type"] == "same_file"]
    return {
        "pages": len(records),
        "read": sum(r["verdict"] != "skip" for r in records),
        "per_detail": {k: dict(v) for k, v in sorted(per_detail.items())},
        "verdicts_by_case": by_case,
        "same_file_skipped": sum(r["verdict"] == "skip" for r in same_file),
        "same_file": len(same_file),
        "false_skips": sum(r["verdict"] == "skip" for r in records if r not in same_file),
        "history_errors_accepted": sum(r["verdict"] == "accept" for r in history_errors),
        "history_false_alarms": {
            group: {"pages": len(rows), "history_flags": history_flags(rows)}
            for group, rows in false_alarm_groups.items()
        },
        "no_history_pages": len(no_history),
        "by_split": by_split,
        "other_failures_on_no_history_pages": dict(
            Counter(f for r in no_history for f in r["failures"] if f not in HISTORY_DETAILS)
        ),
        "median_seconds": sorted(r["seconds"] for r in records if "seconds" in r)[
            sum("seconds" in r for r in records) // 2
        ],
    }


def report(summary: dict[str, Any]) -> str:
    rows = [
        "| History detail | Reason | Injected | Named (recall) | Not accepted "
        "| Right earlier invoice | Precision when named |",
        "|---|---|---|---|---|---|---|",
    ]
    for detail, c in summary["per_detail"].items():
        if detail not in HISTORY_DETAILS:
            continue
        rows.append(
            f"| {detail} | {REASON_BY_DETAIL[detail]} | {c.get('injected', 0)} "
            f"| {_ratio(c.get('found', 0), c.get('injected', 0))} "
            f"| {_ratio(c.get('caught', 0), c.get('injected', 0))} "
            f"| {_ratio(c.get('right_related', 0), c.get('injected', 0))} "
            f"| {_ratio(c.get('reported_right', 0), c.get('reported', 0))} |"
        )
    rows += ["", "| Case | accept | flag | review | skip |", "|---|---|---|---|---|"]
    for case, counts in summary["verdicts_by_case"].items():
        rows.append(
            f"| {case} | {counts.get('accept', 0)} | {counts.get('flag', 0)} "
            f"| {counts.get('review', 0)} | {counts.get('skip', 0)} |"
        )
    rows += [
        "",
        "| Invoices with no history case | Pages | Flagged by a history check |",
        "|---|---|---|",
    ]
    for group, c in summary["history_false_alarms"].items():
        rows.append(f"| {group} | {c['pages']} | {_ratio(c['history_flags'], c['pages'])} |")
    rows += [
        "",
        "| Split | History errors named | Not accepted | History false alarms |",
        "|---|---|---|---|",
    ]
    for split, c in summary["by_split"].items():
        rows.append(
            f"| {split} | {_ratio(c['found'], c['history_errors'])} "
            f"| {_ratio(c['caught'], c['history_errors'])} "
            f"| {_ratio(c['history_false_alarms'], c['no_history'])} |"
        )
    rows += [
        "",
        f"Same file skipped: {summary['same_file_skipped']}/{summary['same_file']}; "
        f"false skips: {summary['false_skips']}. History errors accepted: "
        f"{summary['history_errors_accepted']}. Pages read: {summary['read']} of "
        f"{summary['pages']}; median {summary['median_seconds']} s/page. Non-history "
        f"failures on pages with no history case: "
        f"{summary['other_failures_on_no_history_pages']}.",
    ]
    return "\n".join(rows)


if __name__ == "__main__":
    main(*sys.argv[1:])
