"""Score the readings saved by ``run.py``. Needs no model, so it can be rerun freely.

    python spikes/other-amounts/score.py <drawn_dir> <plain_corpus_dir> <reads_dir> <results.json>

Drawn pages: what today's checks decide, which amount is taken as the total, and whether
the amounts with no field of their own are noticed, in two ways:

- ``wider``: the model was asked for them;
- ``leftover``: no new question. Any amount OCR read on the page that is not zero and that
  today's reading does not account for.

Plain pages: whether asking for more changes the ordinary fields, and how often each way
raises an amount on a page that has nothing extra.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from invoice_processing.checks import CheckContext
from invoice_processing.extraction import OcrLine
from invoice_processing.generator_v1 import KNOWN_VENDOR_NAMES
from invoice_processing.reconcile import printed_amounts, reconcile
from invoice_processing.verdict import check_record, decide
from invoice_processing.vision import VisionFields, dollars_to_cents

ARMS = ("today", "wider")
KEY_FIELDS = ("vendor_name", "vendor_tax_id", "invoice_number", "issue_date", "due_date",
              "subtotal_cents", "total_cents")  # fmt: skip
LINE_KEYS = ("qty", "unit_price_cents", "amount_cents")


def _lines(record: dict[str, Any]) -> list[OcrLine]:
    return [OcrLine(**{**line, "bbox": tuple(line["bbox"])}) for line in record["ocr"]]


def _fields(record: dict[str, Any], arm: str) -> VisionFields:
    read = record[arm] or {}
    return VisionFields.model_validate({k: v for k, v in read.items() if k != "other_amounts"})


def _others(record: dict[str, Any]) -> list[tuple[str, int]]:
    """The amounts the wider prompt returned, zeros left out."""
    found = (record["wider"] or {}).get("other_amounts", [])
    amounts = [(a["label"], abs(dollars_to_cents(a["amount"]) or 0)) for a in found]
    return [(label, cents) for label, cents in amounts if cents]


def _used(read: VisionFields) -> set[int]:
    """Every amount the reading holds, in cents without a sign."""
    dollars = [read.subtotal, read.total, read.shipping, read.discount]
    dollars += [tax.amount for tax in read.taxes]
    dollars += [value for line in read.line_items for value in (line.unit_price, line.amount)]
    return {abs(cents) for value in dollars if (cents := dollars_to_cents(value)) is not None}


def _leftover(read: VisionFields, lines: list[OcrLine]) -> set[int]:
    return {abs(cents) for cents in printed_amounts(lines)} - _used(read) - {0}


def _key(label: str) -> str:
    return "".join(c for c in label.casefold() if c.isalnum())


def drawn_page(truth: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    lines = _lines(record)
    context = CheckContext(date(2026, 3, 3), frozenset({truth["vendor_name"]}), ())
    row: dict[str, Any] = {"id": truth["id"], "kind": truth["kind"]}
    for arm in ARMS:
        read = _fields(record, arm)
        decision = decide(read, lines, context)
        total = dollars_to_cents(read.total)
        meaning = {truth["charges_cents"]: "this invoice", truth["due_cents"]: "amount due"}
        row[arm] = {
            "verdict": decision.verdict, "failures": decision.failures,
            "unconfirmed": decision.unconfirmed, "total": meaning.get(total, "neither"),
        }  # fmt: skip
        if truth["charges_cents"] == truth["due_cents"] == total:
            row[arm]["total"] = "both are the same"
    other = [
        (label, abs(cents)) for label, cents, part in truth["block"] if part == "other" and cents
    ]
    printed = {(_key(label), abs(cents)) for label, cents, _ in truth["block"] + truth["sums"]}
    found = _others(record)
    row["other_printed"] = len(other)
    row["wider_found"] = sum(any(c == cents for _, c in found) for _, cents in other)
    row["wider_found_with_label"] = sum(
        (_key(label), cents) in {(_key(name), c) for name, c in found} for label, cents in other
    )
    row["wider_not_printed"] = sum((_key(label), cents) not in printed for label, cents in found)
    leftover = _leftover(_fields(record, "today"), lines)
    row["leftover_found"] = sum(cents in leftover for _, cents in other)
    row["leftover_any"] = bool(leftover)
    return row


def plain_page(truth: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    lines, printed = _lines(record), truth["printed_fields"]
    context = CheckContext(date.fromisoformat(truth["received_date"]), KNOWN_VENDOR_NAMES, ())
    row: dict[str, Any] = {"id": truth["id"], "case_type": truth["case_type"]}
    for arm in ARMS:
        read = _fields(record, arm)
        readings, checked = reconcile(read, lines), check_record(read)
        wrong = [
            name
            for name in KEY_FIELDS
            if " ".join(str(readings[name].value).split()).casefold()
            != " ".join(str(printed[name]).split()).casefold()
        ]
        items = [[line[k] for k in LINE_KEYS] for line in (checked or {}).get("line_items", [])]
        row[arm] = {
            "wrong_fields": wrong,
            "lines_right": items
            == [[line[k] for k in LINE_KEYS] for line in printed["line_items"]],
            "verdict": decide(read, lines, context).verdict,
        }
    row["wider_extra"] = _others(record)
    row["leftover_any"] = bool(_leftover(_fields(record, "today"), lines))
    return row


def main(drawn_dir: str, plain_dir: str, reads_dir: str, results: str) -> None:
    drawn: list[dict[str, Any]] = []
    plain: list[dict[str, Any]] = []
    seconds: dict[str, list[float]] = {arm: [] for arm in ARMS}
    errors: Counter[str] = Counter()
    for path in sorted(Path(reads_dir).glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        for arm in ARMS:
            seconds[arm].append(record[f"{arm}_seconds"])
            errors[arm] += record[arm] is None
        if path.stem.startswith("inv-"):
            truth = json.loads((Path(plain_dir) / path.name).read_text(encoding="utf-8"))
            plain.append(plain_page(truth, record))
        else:
            truth = json.loads((Path(drawn_dir) / path.name).read_text(encoding="utf-8"))
            drawn.append(drawn_page(truth, record))

    print(f"drawn {len(drawn)}, plain {len(plain)}, failed replies {dict(errors)}")
    for kind in sorted({row["kind"] for row in drawn}):
        rows = [row for row in drawn if row["kind"] == kind]
        print(f"\n{kind} ({len(rows)})")
        for arm in ARMS:
            print(" ", arm, dict(Counter(r[arm]["verdict"] for r in rows)),
                  dict(Counter(r[arm]["total"] for r in rows)),
                  dict(Counter(f for r in rows for f in r[arm]["failures"])),
                  "unconfirmed",
                  dict(Counter(f for r in rows for f in r[arm]["unconfirmed"])))  # fmt: skip
        print("  other amounts:", {k: sum(r[k] for r in rows) for k in
              ("other_printed", "wider_found", "wider_found_with_label", "wider_not_printed",
               "leftover_found", "leftover_any")})  # fmt: skip
    accepted = [row for row in drawn if row["today"]["verdict"] == "accept"]
    print("\naccepted by today's checks:", len(accepted), "| noticed by wider",
          sum(r["wider_found"] > 0 for r in accepted), "| by leftover",
          sum(r["leftover_any"] for r in accepted))  # fmt: skip
    if plain:
        print(f"\nplain pages ({len(plain)}, {len(plain) * len(KEY_FIELDS)} key fields)")
        for arm in ARMS:
            print(" ", arm, "wrong fields", sum(len(r[arm]["wrong_fields"]) for r in plain),
                  "line items right", sum(r[arm]["lines_right"] for r in plain))  # fmt: skip
        better = sum(
            len(set(r["today"]["wrong_fields"]) - set(r["wider"]["wrong_fields"])) for r in plain
        )
        worse = sum(
            len(set(r["wider"]["wrong_fields"]) - set(r["today"]["wrong_fields"])) for r in plain
        )
        print("  fields fixed / broken by asking for more:", better, "/", worse)
        print(
            "  verdict changed:", sum(r["today"]["verdict"] != r["wider"]["verdict"] for r in plain)
        )
        print("  extra amount raised: wider", sum(bool(r["wider_extra"]) for r in plain),
              "| leftover", sum(r["leftover_any"] for r in plain))  # fmt: skip
        print(
            "  wider's labels:",
            Counter(label for r in plain for label, _ in r["wider_extra"]).most_common(12),
        )
    print("\nmedian seconds:", {a: sorted(s)[len(s) // 2] for a, s in seconds.items()})
    summary = {"drawn": drawn, "plain": plain, "failed_replies": dict(errors)}
    Path(results).write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
