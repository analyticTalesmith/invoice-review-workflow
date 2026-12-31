"""How often an amount goes unaccounted for on ordinary dev pages, from saved readings.

    python spikes/other-amounts/leftover.py <corpus_dir> <saved_pages_dir>

``saved_pages_dir`` is the ``pages`` cache of ``spikes/checks-eval/run.py``: today's prompt,
no model needed. Only the dev split is counted (ADR 0007).
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from score import _leftover

from invoice_processing.extraction import OcrLine
from invoice_processing.vision import VisionFields


def main(corpus_dir: str, saved_dir: str) -> None:
    seen: Counter[str] = Counter()
    raised: Counter[str] = Counter()
    by_template: Counter[str] = Counter()
    for path in sorted(Path(saved_dir).glob("inv-*.json")):
        truth = json.loads((Path(corpus_dir) / path.name).read_text(encoding="utf-8"))
        page = json.loads(path.read_text(encoding="utf-8"))
        if truth["split"] != "dev" or page["read"] is None:
            continue
        lines = [OcrLine(**{**line, "bbox": tuple(line["bbox"])}) for line in page["lines"]]
        kind = "with an error" if truth["case_type"] == "error" else "correct"
        seen[kind] += 1
        left = _leftover(VisionFields.model_validate(page["read"]), lines)
        if left:
            raised[kind] += 1
            by_template[truth["template_id"]] += 1
            text = [line.text for line in lines if any(f"{c % 100:02d}" in line.text and
                    f"{c // 100:,}." in line.text for c in left)]  # fmt: skip
            print(path.stem, truth["template_id"], truth["scan"], sorted(left), text[:3])
    print({kind: f"{raised[kind]}/{seen[kind]}" for kind in seen}, by_template.most_common())


if __name__ == "__main__":
    main(*sys.argv[1:])
