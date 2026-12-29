"""Flag precision at a realistic 5% error rate, before and after recovery (milestone 8).

The report set has 39% erroneous invoices, far above a real accounts-payable inbox. Rates
per class (how often an erroneous or a correct invoice gets each verdict) do not depend on
that mix, so precision at 5% is computed from them, with a bootstrap over pages for a 95%
interval.

Inputs: the milestone 3 per-page verdicts (checks-v1) and the milestone 7 recovery results,
which re-ran every page recovery is eligible for. Usage:

    uv run python spikes/precision-at-5/run.py evidence/checks-v1/results-report.json \
        evidence/recovery-v1/results.json evidence/precision-at-5/results.json
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Any

PREVALENCE = 0.05
DRAWS = 2000


def rates(pages: list[dict[str, Any]], verdict_key: str) -> dict[str, float]:
    """Per class, the share of pages given each outcome."""
    bad = [p for p in pages if p["erroneous"]]
    good = [p for p in pages if not p["erroneous"]]

    def share(group: list[dict[str, Any]], verdicts: set[str]) -> float:
        return sum(p[verdict_key] in verdicts for p in group) / len(group)

    return {
        "bad_flag": share(bad, {"flag"}),
        "good_flag": share(good, {"flag"}),
        "bad_person": share(bad, {"flag", "review"}),
        "good_person": share(good, {"flag", "review"}),
        "bad_accept": share(bad, {"accept"}),
        "good_accept": share(good, {"accept"}),
    }


def at_prevalence(r: dict[str, float], p: float = PREVALENCE) -> dict[str, float | None]:
    def precision(hit_bad: float, hit_good: float) -> float | None:
        total = p * hit_bad + (1 - p) * hit_good
        return None if total == 0 else p * hit_bad / total

    return {
        # Of flagged invoices, the share that really have an error.
        "flag_precision": precision(r["bad_flag"], r["good_flag"]),
        # Of invoices sent to a person (flag or review), the share that really have an error.
        "person_precision": precision(r["bad_person"], r["good_person"]),
        # Of invoices in the clean list, the share that have an error (the escape rate).
        "clean_list_error_share": precision(r["bad_accept"], r["good_accept"]),
        # Per 1,000 invoices: how many go to the review queue, and how many are false alarms.
        "to_person_per_1000": 1000 * (p * r["bad_person"] + (1 - p) * r["good_person"]),
        "false_flags_per_1000": 1000 * (1 - p) * r["good_flag"],
    }


def interval(pages: list[dict[str, Any]], key: str, metric: str) -> list[float]:
    rng = random.Random(8)
    values: list[float] = []
    for _ in range(DRAWS):
        sample = [rng.choice(pages) for _ in pages]
        if not any(p["erroneous"] for p in sample) or all(p["erroneous"] for p in sample):
            continue
        value = at_prevalence(rates(sample, key))[metric]
        if value is not None:
            values.append(value)
    values.sort()
    return [values[int(0.025 * len(values))], values[int(0.975 * len(values)) - 1]]


def main() -> None:
    checks_path, recovery_path, out_path = (Path(a) for a in sys.argv[1:4])
    records = json.loads(checks_path.read_text(encoding="utf-8"))["records"]
    recovered = {
        r["id"]: r["after"]
        for r in json.loads(recovery_path.read_text(encoding="utf-8"))["records"]
    }
    pages = [
        {
            "id": r["id"],
            "split": r["split"],
            "clarity": r["clarity"],
            "erroneous": bool(r["details"]),
            "before": r["verdict"],
            "after": recovered.get(r["id"], r["verdict"]),
        }
        for r in records
    ]
    result: dict[str, Any] = {"pages": len(pages), "prevalence": PREVALENCE, "groups": {}}
    groups = {
        "report set": pages,
        "seen layouts (test)": [p for p in pages if p["split"] == "test"],
        "unseen layouts (held out)": [p for p in pages if p["split"] == "heldout_template"],
    }
    for name, group in groups.items():
        entry: dict[str, Any] = {
            "pages": len(group),
            "erroneous": sum(p["erroneous"] for p in group),
        }
        for key in ("before", "after"):
            r = rates(group, key)
            entry[key] = {"rates": r, "at_5_percent": at_prevalence(r)}
        entry["after"]["intervals"] = {
            m: interval(group, "after", m)
            for m in ("flag_precision", "person_precision", "clean_list_error_share")
        }
        result["groups"][name] = entry
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for name, entry in result["groups"].items():
        b, a = entry["before"]["at_5_percent"], entry["after"]["at_5_percent"]
        print(
            f"{name}: flag precision {b['flag_precision']:.3f} -> {a['flag_precision']:.3f}"
            f" {entry['after']['intervals']['flag_precision']};"
            f" to a person {b['person_precision']:.3f} -> {a['person_precision']:.3f};"
            f" clean-list error share {a['clean_list_error_share']:.4f};"
            f" per 1000: {a['to_person_per_1000']:.0f} to a person,"
            f" {a['false_flags_per_1000']:.0f} false flags"
        )


if __name__ == "__main__":
    main()
