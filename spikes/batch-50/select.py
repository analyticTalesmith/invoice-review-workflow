"""Pick the 50-invoice batch for the milestone 8 demo, at a realistic error rate.

From the report set (test and held-out splits): 47 correct pages and 3 erroneous ones, about
5%, drawn with a fixed seed. Errors that need an earlier invoice in the ledger (reused
numbers, copies) are left out, since their originals would not be in the batch. Pages go to
``<workbench>/incoming`` with a sidecar holding only the arrival date; the ground truth
stays in the cache. Usage:

    uv run python spikes/batch-50/select.py .cache/v1-full .workbench-batch50
"""

from __future__ import annotations

import json
import random
import shutil
import sys
from pathlib import Path

SEED = 50
CORRECT, ERRONEOUS = 47, 3
NEEDS_HISTORY = {"duplicate_invoice_number", "duplicate_copy", "double_billing"}


def main() -> None:
    corpus, workbench = Path(sys.argv[1]), Path(sys.argv[2])
    truths = []
    for path in sorted(corpus.glob("inv-*.json")):
        truth = json.loads(path.read_text(encoding="utf-8"))
        if truth["split"] not in ("test", "heldout_template"):
            continue
        details = {e["detail"] for e in truth["injected_errors"]}
        if details & NEEDS_HISTORY or truth["sequence"].get("related_invoice_id"):
            continue
        truths.append(truth)
    rng = random.Random(SEED)
    correct = rng.sample([t for t in truths if not t["injected_errors"]], CORRECT)
    erroneous = rng.sample([t for t in truths if t["injected_errors"]], ERRONEOUS)
    batch = sorted(correct + erroneous, key=lambda t: (t["received_date"], t["id"]))
    incoming = workbench / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    for truth in batch:
        shutil.copy(corpus / f"{truth['id']}.png", incoming / f"{truth['id']}.png")
        sidecar = {"received_date": truth["received_date"]}
        (incoming / f"{truth['id']}.json").write_text(json.dumps(sidecar), encoding="utf-8")
    manifest = [
        {
            "id": t["id"],
            "split": t["split"],
            "clarity": t["clarity"],
            "errors": [e["detail"] for e in t["injected_errors"]],
        }
        for t in batch
    ]
    (workbench / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"{len(batch)} pages; erroneous: {[m['id'] for m in manifest if m['errors']]}")


if __name__ == "__main__":
    main()
