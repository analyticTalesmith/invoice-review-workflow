"""Outside check: our vision reader on FATURA, invoices our generator did not make.

FATURA (Limam, Dhiaf and Kessentini, 2023; CC BY 4.0; Zenodo 10.5281/zenodo.8261508):
10,000 invoice images from 50 templates. Its amounts are random (a total can be below its
subtotal), so only extraction is measured here, never the checks (series ADR 0005).

Two pages per template (100), drawn with a fixed seed. Each annotated key field is scored
as milestone 2 scored ours: vendor name without case; invoice number without its label;
dates as YYYY-MM-DD; amounts in integer cents. A field the template does not annotate is
not scored. Usage:

    uv run python spikes/fatura-check/run.py .cache/fatura-download/FATURA.zip .cache/fatura
"""

from __future__ import annotations

import io
import json
import random
import re
import sys
import time
import zipfile
from collections import defaultdict
from datetime import datetime
from math import sqrt
from pathlib import Path
from typing import Any

from PIL import Image

from invoice_processing.vision import (
    VisionFields,
    VisionReader,
    dollars_to_cents,
    money_to_cents,
    ollama_client,
)

SEED = 8
PER_TEMPLATE = 2
FIELDS = ("vendor_name", "invoice_number", "issue_date", "due_date", "subtotal", "total")
SOURCE = {
    "vendor_name": "SELLER_NAME",
    "invoice_number": "NUMBER",
    "issue_date": "DATE",
    "due_date": "DUE_DATE",
    "subtotal": "SUB_TOTAL",
    "total": "TOTAL",
}
_NUMBER_LABEL = re.compile(r"^\s*invoice\s*(?:number|no\.?|id|#)?\s*[:#]?\s*", re.IGNORECASE)
_DATE = re.compile(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})")


def truth_value(field: str, text: str) -> Any:
    """The annotated value with its printed label removed, in the form we score."""
    if field == "vendor_name":
        return " ".join(text.split()).casefold()
    if field == "invoice_number":
        return re.sub(r"\s+", "", _NUMBER_LABEL.sub("", text)).casefold()
    if field in ("issue_date", "due_date"):
        match = _DATE.search(text)
        if match is None:
            return None
        day, month, year = match.groups()
        return datetime.strptime(f"{day} {month} {year}", "%d %b %Y").date().isoformat()
    amount = text.split(":", 1)[-1]
    return money_to_cents(amount)


def read_value(field: str, read: VisionFields) -> Any:
    value = getattr(read, field)
    if value is None:
        return None
    if field == "vendor_name":
        return " ".join(str(value).split()).casefold()
    if field == "invoice_number":
        return re.sub(r"\s+", "", _NUMBER_LABEL.sub("", str(value))).casefold()
    if field in ("subtotal", "total"):
        return dollars_to_cents(value)
    return str(value)


def wilson(hits: int, n: int, z: float = 1.96) -> list[float]:
    if n == 0:
        return [0.0, 0.0]
    p = hits / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(centre - half, 4), round(centre + half, 4)]


def main() -> None:
    archive, out = zipfile.ZipFile(sys.argv[1]), Path(sys.argv[2])
    pages_dir = out / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    names = [n for n in archive.namelist() if "/Original_Format/" in n and n.endswith(".json")]
    by_template: dict[int, list[str]] = defaultdict(list)
    for name in names:
        match = re.search(r"Template(\d+)_Instance(\d+)", name)
        if match:
            by_template[int(match.group(1))].append(name)
    rng = random.Random(SEED)
    chosen = [
        n for t in sorted(by_template) for n in rng.sample(sorted(by_template[t]), PER_TEMPLATE)
    ]
    images = {Path(n).stem: n for n in archive.namelist() if n.endswith(".jpg")}
    reader = VisionReader(ollama_client(), "qwen3-vl:4b-instruct")
    records: list[dict[str, Any]] = []
    for name in chosen:
        stem = Path(name).stem
        annotation = json.loads(archive.read(name))
        page = pages_dir / f"{stem}.png"
        if not page.exists():
            Image.open(io.BytesIO(archive.read(images[stem]))).convert("RGB").save(page)
        started = time.monotonic()
        try:
            read = reader.read(page)
            failed = None
        except Exception as error:  # a failed reply is a result, not a crash
            read, failed = VisionFields(), type(error).__name__
        seconds = round(time.monotonic() - started, 2)
        scores: dict[str, dict[str, Any]] = {}
        for field in FIELDS:
            source = annotation.get(SOURCE[field])
            if not isinstance(source, dict) or "text" not in source:
                continue
            truth = truth_value(field, source["text"])
            got = read_value(field, read)
            scores[field] = {"truth": truth, "read": got, "correct": truth == got}
        template = int(re.search(r"Template(\d+)", stem).group(1))  # type: ignore[union-attr]
        records.append({"page": stem, "template": template, "seconds": seconds,
                        "failed": failed, "scores": scores})  # fmt: skip
        print(stem, seconds, sum(s["correct"] for s in scores.values()), "/", len(scores))
    per_field: dict[str, dict[str, Any]] = {}
    for field in FIELDS:
        hits = [r["scores"][field]["correct"] for r in records if field in r["scores"]]
        per_field[field] = {
            "correct": sum(hits), "scored": len(hits),
            "accuracy": round(sum(hits) / len(hits), 4) if hits else None,
            "interval": wilson(sum(hits), len(hits)),
        }  # fmt: skip
    all_hits = [s["correct"] for r in records for s in r["scores"].values()]
    seconds = sorted(r["seconds"] for r in records)
    summary = {
        "pages": len(records),
        "templates": len({r["template"] for r in records}),
        "fields_scored": len(all_hits),
        "fields_correct": sum(all_hits),
        "accuracy": round(sum(all_hits) / len(all_hits), 4),
        "interval": wilson(sum(all_hits), len(all_hits)),
        "failed_replies": sum(r["failed"] is not None for r in records),
        "median_seconds": seconds[len(seconds) // 2],
        "per_field": per_field,
    }
    (out / "results.json").write_text(
        json.dumps({"summary": summary, "records": records}, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
