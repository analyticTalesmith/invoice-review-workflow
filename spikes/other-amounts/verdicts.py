"""Verdicts of the installed code on saved readings, to compare two versions of it.

    python spikes/other-amounts/verdicts.py <drawn_dir> <reads_dir> <corpus_dir> <saved_pages_dir>

Drawn pages use today's reading from ``run.py``; ordinary pages are the dev split of the
checks evaluation's cache, with every earlier invoice as printed in the ledger (ADR 0010).
Prints one JSON object: page id -> [kind, verdict, failures].
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from invoice_processing.checks import CheckContext
from invoice_processing.extraction import OcrLine
from invoice_processing.generator_v1 import KNOWN_VENDOR_NAMES
from invoice_processing.ledger import LedgerEntry
from invoice_processing.verdict import decide
from invoice_processing.vision import VisionFields


def _lines(saved: list[dict[str, Any]]) -> list[OcrLine]:
    return [OcrLine(**{**line, "bbox": tuple(line["bbox"])}) for line in saved]


def main(drawn_dir: str, reads_dir: str, corpus_dir: str, saved_dir: str) -> None:
    found: dict[str, list[Any]] = {}
    for path in sorted(Path(drawn_dir).glob("*.json")):
        truth = json.loads(path.read_text(encoding="utf-8"))
        page = json.loads((Path(reads_dir) / path.name).read_text(encoding="utf-8"))
        context = CheckContext(date(2026, 3, 3), frozenset({truth["vendor_name"]}), ())
        decision = decide(VisionFields.model_validate(page["today"]), _lines(page["ocr"]), context)
        found[path.stem] = [truth["kind"], decision.verdict, decision.failures]
    truths = [
        json.loads(p.read_text(encoding="utf-8")) for p in Path(corpus_dir).glob("inv-*.json")
    ]
    earlier: list[LedgerEntry] = []
    for truth in sorted(truths, key=lambda t: t["sequence"]["position"]):
        saved = Path(saved_dir) / f"{truth['id']}.json"
        if truth["split"] == "dev" and saved.exists():
            page = json.loads(saved.read_text(encoding="utf-8"))
            if page["read"] is not None:
                context = CheckContext(
                    date.fromisoformat(truth["received_date"]), KNOWN_VENDOR_NAMES, tuple(earlier)
                )
                decision = decide(
                    VisionFields.model_validate(page["read"]), _lines(page["lines"]), context
                )
                kind = "ordinary, error" if truth["case_type"] == "error" else "ordinary, correct"
                found[truth["id"]] = [kind, decision.verdict, decision.failures]
        earlier.append(
            LedgerEntry.from_record(
                truth["id"],
                truth["printed_fields"],
                truth["expected_verdict"],
                truth["received_date"],
            )
        )
    print(json.dumps(found))


if __name__ == "__main__":
    main(*sys.argv[1:])
