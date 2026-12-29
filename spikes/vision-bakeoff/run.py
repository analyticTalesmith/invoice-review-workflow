"""Compare local vision models on key-field reading (milestone 2).

    uv run python spikes/vision-bakeoff/run.py <corpus_dir> <output_dir> <model> [<model> ...]

Pages: the first two of each clarity x scan cell in evidence/ocr-bakeoff/sample.txt
(18 dev-split pages). Writes raw replies and ``results.json``; prints Markdown tables.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from invoice_processing.vision import VisionReader, ollama_client, score_fields

SAMPLE = Path(__file__).resolve().parents[2] / "evidence" / "ocr-bakeoff" / "sample.txt"
FIELDS = (
    "vendor_name",
    "vendor_tax_id",
    "invoice_number",
    "issue_date",
    "due_date",
    "subtotal_cents",
    "total_cents",
)


def pages() -> list[str]:
    ids = SAMPLE.read_text(encoding="utf-8").split()
    return [ids[cell * 10 + offset] for cell in range(9) for offset in (0, 1)]


def run_model(model: str, corpus: Path, output: Path) -> dict[str, Any]:
    reader = VisionReader(ollama_client(), model)
    out = output / model.replace(":", "_")
    out.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    reader.read(corpus / f"{pages()[0]}.png")  # load the model; not timed per page
    load_seconds = time.perf_counter() - started
    placement = subprocess.run(["ollama", "ps"], capture_output=True, text=True).stdout
    records: list[dict[str, Any]] = []
    for page in pages():
        truth = json.loads((corpus / f"{page}.json").read_text(encoding="utf-8"))
        started = time.perf_counter()
        try:
            read = reader.read(corpus / f"{page}.png")
            error = None
        except Exception as exc:  # a failed or invalid reply counts against the model
            read, error = None, f"{type(exc).__name__}: {exc}"[:300]
        seconds = time.perf_counter() - started
        scores = (
            score_fields(read, truth["printed_fields"]) if read else dict.fromkeys(FIELDS, False)
        )
        record = {
            "page": page,
            "clarity": truth["clarity"],
            "scan": truth["scan"],
            "seconds": seconds,
            "error": error,
            "read": read.model_dump() if read else None,
            "scores": scores,
        }
        records.append(record)
        (out / f"{page}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    seconds = sorted(r["seconds"] for r in records)
    return {
        "model": model,
        "load_seconds": load_seconds,
        "ollama_ps": placement,
        "pages": len(records),
        "errors": sum(r["error"] is not None for r in records),
        "median_seconds": seconds[len(seconds) // 2],
        "max_seconds": seconds[-1],
        "exact": sum(sum(r["scores"].values()) for r in records) / (len(records) * len(FIELDS)),
        "by_field": {f: sum(r["scores"][f] for r in records) / len(records) for f in FIELDS},
        "by_clarity": {
            c: sum(sum(r["scores"].values()) for r in records if r["clarity"] == c)
            / (sum(r["clarity"] == c for r in records) * len(FIELDS))
            for c in ("clean", "typical", "muddled")
        },
        "records": records,
    }


def main(corpus_dir: str, output_dir: str, *models: str) -> None:
    corpus, output = Path(corpus_dir), Path(output_dir)
    results = [run_model(model, corpus, output) for model in models]
    (output / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(
        "| Model | Key fields exact | clean | typical | muddled | s/page (median, max) | Errors |"
    )
    print("|---|---|---|---|---|---|---|")
    for r in results:
        c = r["by_clarity"]
        print(
            f"| {r['model']} | {r['exact']:.1%} | {c['clean']:.0%} | {c['typical']:.0%} | "
            f"{c['muddled']:.0%} | {r['median_seconds']:.1f}, {r['max_seconds']:.1f} | "
            f"{r['errors']} |"
        )
    print("\n| Field | " + " | ".join(r["model"] for r in results) + " |")
    print("|---|" + "---|" * len(results))
    for field in FIELDS:
        print(f"| {field} | " + " | ".join(f"{r['by_field'][field]:.0%}" for r in results) + " |")
    for r in results:
        print(f"\n{r['model']} placement:\n{r['ollama_ps']}")


if __name__ == "__main__":
    main(*sys.argv[1:])
