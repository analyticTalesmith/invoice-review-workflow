"""Bounded recovery on the milestone 3–5 report set (ADR 0014).

    uv run python spikes/recovery-eval/run.py <corpus_dir> <checks_dir> <output_dir>

Reads come from the checks evaluation's cache (``<checks_dir>/pages``); only the region
re-reads are new, and each is cached under ``<output_dir>/regions`` so a rerun reads
nothing twice. The ledger holds every earlier invoice as printed, as in the checks
evaluation. For each page recovery may touch, it records whether recovery resolved it,
the steps, and the added time. The headline numbers: correct invoices recovered, and
erroneous invoices cleared (the target is zero).
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from invoice_processing.checks import CheckContext
from invoice_processing.extraction import OcrLine
from invoice_processing.generator_v1 import KNOWN_VENDOR_NAMES
from invoice_processing.ledger import LedgerEntry
from invoice_processing.recovery import Box, eligible, recover
from invoice_processing.verdict import decide
from invoice_processing.vision import VisionFields


class CachedRegions:
    """The local region reader, with every answer cached per page and box."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._reader: Any = None
        self.seconds = 0.0

    def _local(self) -> Any:
        if self._reader is None:
            from invoice_processing.ocr import RapidOcrReader
            from invoice_processing.regions import LocalRegionReader
            from invoice_processing.vision import VisionReader, ollama_client

            self._reader = LocalRegionReader(
                RapidOcrReader(), VisionReader(ollama_client(), "qwen3-vl:4b-instruct")
            )
        return self._reader

    def _cached(self, page: Path, kind: str, box: Box | None, read: Any) -> Any:
        key = f"{page.stem}-{kind}-{'page' if box is None else '-'.join(map(str, box))}"
        path = self._folder / f"{key}.json"
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
        else:
            started = time.perf_counter()
            try:
                saved = {"answer": read(), "error": None}
            except Exception as exc:  # a failed reply counts as nothing read
                saved = {"answer": None, "error": f"{type(exc).__name__}: {exc}"[:300]}
            saved["seconds"] = round(time.perf_counter() - started, 2)
            path.write_text(json.dumps(saved), encoding="utf-8")
        self.seconds += saved["seconds"]
        return saved["answer"]

    def ocr(self, page: Path, box: Box | None) -> list[OcrLine]:
        answer = self._cached(
            page, "ocr", box,
            lambda: [line.__dict__ for line in self._local().ocr(page, box)],
        )  # fmt: skip
        return [_line(line) for line in answer or []]

    def vision(self, page: Path, box: Box | None) -> VisionFields:
        answer = self._cached(
            page, "vision", box, lambda: self._local().vision(page, box).model_dump()
        )
        return VisionFields.model_validate(answer or {})


def _line(line: dict[str, Any]) -> OcrLine:
    x0, y0, x1, y1 = line["bbox"]
    return OcrLine(line["text"], line["page"], (x0, y0, x1, y1), line["confidence"])


def main(corpus_dir: str, checks_dir: str, output_dir: str) -> None:
    corpus, cache, output = Path(corpus_dir), Path(checks_dir) / "pages", Path(output_dir)
    (output / "regions").mkdir(parents=True, exist_ok=True)
    regions = CachedRegions(output / "regions")
    truths = sorted(
        (json.loads(p.read_text(encoding="utf-8")) for p in corpus.glob("inv-*.json")),
        key=lambda t: t["sequence"]["position"],
    )
    earlier: list[LedgerEntry] = []
    records: list[dict[str, Any]] = []
    for truth in truths:
        page_file = cache / f"{truth['id']}.json"
        if truth["split"] in {"test", "heldout_template"} and page_file.exists():
            page = json.loads(page_file.read_text(encoding="utf-8"))
            context = CheckContext(
                date.fromisoformat(truth["received_date"]), KNOWN_VENDOR_NAMES, tuple(earlier)
            )
            if page["read"] is not None:
                read = VisionFields.model_validate(page["read"])
                lines = [_line(line) for line in page["lines"]]
                before = decide(read, lines, context)
                if eligible(before.verdict, before.failures):
                    regions.seconds = 0.0
                    result = recover(
                        read, lines, context, page=corpus / f"{truth['id']}.png", regions=regions
                    )
                    record = {
                        "id": truth["id"],
                        "erroneous": bool(truth["injected_errors"]),
                        "details": [e["detail"] for e in truth["injected_errors"]],
                        "clarity": truth["clarity"],
                        "scan": truth["scan"],
                        "before": before.verdict,
                        "before_failures": before.failures,
                        "after": result.decision.verdict,
                        "resolved": result.resolved,
                        "printed_error": result.printed_error,
                        "steps": [[s.tool, s.field, s.outcome] for s in result.steps],
                        "added_seconds": round(regions.seconds, 2),
                    }
                    records.append(record)
                    print(
                        f"{truth['id']} {before.verdict:6} -> {result.decision.verdict:6}"
                        f" err={record['erroneous']} steps={[s.tool for s in result.steps]}"
                        f" {record['added_seconds']}s",
                        flush=True,
                    )
        earlier.append(
            LedgerEntry.from_record(
                truth["id"], truth["printed_fields"], truth["expected_verdict"],
                truth["received_date"],
            )
        )  # fmt: skip
    summary = summarize(records)
    (output / "results.json").write_text(
        json.dumps({"summary": summary, "records": records}, indent=1), encoding="utf-8"
    )
    print(json.dumps(summary, indent=1))


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    correct = [r for r in records if not r["erroneous"]]
    erroneous = [r for r in records if r["erroneous"]]
    seconds = sorted(r["added_seconds"] for r in records)
    return {
        "eligible": len(records),
        "correct_recovered": f"{sum(r['resolved'] for r in correct)}/{len(correct)}",
        "correct_recovered_by_before": dict(Counter(r["before"] for r in correct if r["resolved"])),
        "erroneous_cleared": f"{sum(r['resolved'] for r in erroneous)}/{len(erroneous)}",
        # The screen says "the invoice itself looks wrong": right on erroneous pages only.
        "called_wrong_erroneous": f"{sum(r['printed_error'] for r in erroneous)}/{len(erroneous)}",
        "called_wrong_correct": f"{sum(r['printed_error'] for r in correct)}/{len(correct)}",
        "steps_used": dict(Counter(len(r["steps"]) for r in records)),
        "resolving_tool": dict(Counter(r["steps"][-1][0] for r in records if r["resolved"])),
        "median_added_seconds": seconds[len(seconds) // 2] if seconds else None,
    }


if __name__ == "__main__":
    main(*sys.argv[1:])
