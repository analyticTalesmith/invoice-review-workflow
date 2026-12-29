"""DSPy against the hand-written extraction prompt (milestone 8).

Same model (qwen3-vl:4b-instruct in the host's Ollama), same output schema (VisionFields).
Two arms, paired page by page:

- **hand-written:** the production reader, ``VisionReader`` with ``PROMPT`` through Instructor;
- **DSPy:** a ``dspy.Predict`` over the same schema, its instruction optimized by MIPROv2 on
  ``dev`` pages. Instructions only, no few-shot demos: an image demo would not fit the
  model's 4,096-token context next to the page.

Scored on held-out-template pages (layouts neither arm saw), all three clarity tiers: the
share of the 7 key fields read as printed (milestone 2's rule; vendor without case), and
whether all 7 are right. Paired statistics come from project 05 (eval_platform): a paired
bootstrap interval on the per-page score and an exact McNemar test on all-7-right.

Runs in the Linux container (DSPy's ``regex`` dependency is blocked on Windows by Smart App
Control). Usage, from the repository root:

    docker compose run --rm --no-deps -v ../eval-platform/src:/eval-platform:ro \\
        -e PYTHONPATH=/eval-platform -e EVAL_OUT=/app/out review-api \\
        python spikes/dspy-eval/run.py /cache/v1-full /app/out
"""



import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any

import dspy
from eval_platform.statistics.paired import exact_mcnemar, paired_bootstrap_interval

from invoice_processing.vision import (
    PROMPT,
    VisionFields,
    VisionReader,
    ollama_client,
    score_fields,
)

SEED = 3
TRAIN, VAL, TEST = 20, 16, 60
MODEL = "qwen3-vl:4b-instruct"


class ReadInvoice(dspy.Signature):
    """Read this invoice image and return its fields as printed."""

    page: dspy.Image = dspy.InputField(desc="One invoice page")
    invoice: VisionFields = dspy.OutputField(desc="The invoice fields; null when not printed")


def page_score(read: VisionFields, printed: dict[str, Any]) -> dict[str, bool]:
    scores = score_fields(read, printed)
    if read.vendor_name and printed.get("vendor_name"):
        scores["vendor_name"] = (
            " ".join(read.vendor_name.split()).casefold()
            == " ".join(printed["vendor_name"].split()).casefold()
        )
    return scores


def share(scores: dict[str, bool]) -> float:
    return sum(scores.values()) / len(scores)


def load(corpus: Path) -> dict[str, list[dict[str, Any]]]:
    truths = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(corpus.glob("inv-*.json"))]
    rng = random.Random(SEED)
    dev = rng.sample([t for t in truths if t["split"] == "dev"], TRAIN + VAL)
    test = rng.sample([t for t in truths if t["split"] == "heldout_template"], TEST)
    return {"train": dev[:TRAIN], "val": dev[TRAIN:], "test": test}


def example(corpus: Path, truth: dict[str, Any]) -> Any:
    return dspy.Example(
        page=dspy.Image.from_path(str(corpus / f"{truth['id']}.png")),
        printed=truth["printed_fields"],
        id=truth["id"],
    ).with_inputs("page")


def metric(gold: Any, prediction: Any, trace: Any = None) -> float:
    try:
        return share(page_score(prediction.invoice, gold.printed))
    except Exception:
        return 0.0


def main() -> None:
    corpus, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    base = os.environ.get("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
    # Ollama's OpenAI-compatible endpoint, as the production reader uses; the key is unused.
    lm = dspy.LM(f"openai/{MODEL}", api_base=f"{base}/v1", api_key="ollama", temperature=0,
                 max_tokens=3000, cache=False)  # fmt: skip
    dspy.configure(lm=lm, adapter=dspy.JSONAdapter())
    split = load(corpus)
    train = [example(corpus, t) for t in split["train"]]
    val = [example(corpus, t) for t in split["val"]]

    started = time.monotonic()
    optimizer = dspy.MIPROv2(metric=metric, auto="light", num_threads=1, seed=SEED,
                             max_bootstrapped_demos=0, max_labeled_demos=0)  # fmt: skip
    # The proposer's full prompt (program code, data summary, examples) is about 7,900
    # tokens, past the model's 4,096: propose from the signature and a prompting tip only.
    # SEED=hand starts the search from the production prompt; otherwise from DSPy's one line.
    hand = os.environ.get("SEED") == "hand"
    signature = ReadInvoice.with_instructions(PROMPT) if hand else ReadInvoice
    program = optimizer.compile(
        dspy.Predict(signature), trainset=train, valset=val, minibatch=False,
        program_aware_proposer=False, data_aware_proposer=False, fewshot_aware_proposer=False,
    )  # fmt: skip
    optimize_seconds = round(time.monotonic() - started)
    program.save(str(out / "optimized.json"))
    instruction = program.signature.instructions

    reader = VisionReader(ollama_client(), MODEL)
    records: list[dict[str, Any]] = []
    for truth in split["test"]:
        path = corpus / f"{truth['id']}.png"
        printed = truth["printed_fields"]
        arms: dict[str, Any] = {}
        for arm in ("hand_written", "dspy"):
            t0 = time.monotonic()
            try:
                if arm == "hand_written":
                    read = reader.read(path)
                else:
                    read = program(page=dspy.Image.from_path(str(path))).invoice
                scores = page_score(read, printed)
            except Exception as error:
                scores = {field: False for field in page_score(VisionFields(), printed)}
                arms[f"{arm}_error"] = type(error).__name__
            arms[arm] = {"scores": scores, "seconds": round(time.monotonic() - t0, 2)}
        records.append({"id": truth["id"], "clarity": truth["clarity"], **arms})
        print(truth["id"], share(arms["hand_written"]["scores"]), share(arms["dspy"]["scores"]))

    hand = tuple(share(r["hand_written"]["scores"]) for r in records)
    tuned = tuple(share(r["dspy"]["scores"]) for r in records)
    hand_all = tuple(all(r["hand_written"]["scores"].values()) for r in records)
    tuned_all = tuple(all(r["dspy"]["scores"].values()) for r in records)
    interval = paired_bootstrap_interval(hand, tuned, seed=SEED)
    mcnemar = exact_mcnemar(hand_all, tuned_all)
    fields = list(records[0]["hand_written"]["scores"])
    summary = {
        "model": MODEL,
        "seed_instruction": "hand-written" if os.environ.get("SEED") == "hand" else "generic",
        "pages": {"train": TRAIN, "val": VAL, "test": len(records)},
        "optimize_seconds": optimize_seconds,
        "dspy_instruction": instruction,
        "hand_written_prompt_chars": len(PROMPT),
        "field_share": {"hand_written": sum(hand) / len(hand), "dspy": sum(tuned) / len(tuned)},
        "all_seven": {"hand_written": sum(hand_all), "dspy": sum(tuned_all)},
        "paired_bootstrap": {"mean_difference": interval.mean_difference,
                             "lower": interval.lower, "upper": interval.upper},  # fmt: skip
        "mcnemar": {"hand_only": mcnemar.baseline_pass_candidate_fail,
                    "dspy_only": mcnemar.baseline_fail_candidate_pass,
                    "p_value": mcnemar.p_value},  # fmt: skip
        "per_field": {
            f: {arm: sum(r[arm]["scores"][f] for r in records) / len(records)
                for arm in ("hand_written", "dspy")}
            for f in fields
        },  # fmt: skip
        "errors": {arm: sum(f"{arm}_error" in r for r in records)
                   for arm in ("hand_written", "dspy")},  # fmt: skip
    }
    (out / "results.json").write_text(
        json.dumps({"summary": summary, "records": records}, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
