# DSPy against the hand-written extraction prompt (milestone 8)

**Date:** 2026-12-14. **Run:** `spikes/dspy-eval/run.py`, in the container: DSPy 3.5 with MIPROv2 and Optuna. On Windows, Smart App Control blocks DSPy's `regex` dependency.

**Statistics:** project 05's `eval_platform.statistics.paired`, commit 0622f34, mounted read-only and not copied: an exact McNemar test and a paired bootstrap interval.

**Results:**
- [results-generic-seed.json](dspy-v1/results-generic-seed.json)
- [results-hand-seed.json](dspy-v1/results-hand-seed.json)

## Setup

- **Same model** (`qwen3-vl:4b-instruct`) and **same output schema** (`VisionFields`).
- **Hand-written arm:** the production reader. The prompt in `vision.py`, sent through Instructor in JSON-schema mode.
- **DSPy arm:** `dspy.Predict` over the same schema, with DSPy's JSON adapter. MIPROv2 (`auto="light"`) optimized its instruction on 20 + 16 `dev` pages.
  - **No few-shot examples:** an image example does not fit the model's 4,096-token context next to the page.
  - **A shorter proposer prompt:** the full prompt (program code, data summary, examples) was about 7,900 tokens, so the proposer worked from the signature and a prompting tip.
- **Test:** 60 held-out-template pages, all clarity tiers, layouts neither arm saw.
- **Measures:** the share of the 7 key fields read as printed, and whether all 7 are right on a page.
- **Two DSPy runs:**
  - **Generic seed:** the search starts from a one-line instruction. Can DSPy write the prompt itself?
  - **Hand seed:** the search starts from our prompt. Can DSPy improve it?

## Result

| | Fields right | Pages with all 7 right | Paired difference in fields (95% interval) | McNemar on all 7 |
|---|---|---|---|---|
| Hand-written (production) | **97.1%** | **50 / 60** | | |
| DSPy, generic seed | 89.3% | 34 / 60 | −7.9 points (−11.4 to −4.3) | 18 vs 2, p = 0.0004 |
| DSPy, hand seed | 90.5% | 39 / 60 | −6.7 points (−12.4 to −2.1) | 12 vs 1, p = 0.003 |

- **The optimizer found nothing better than its seed, in either run.** In both, the seed instruction scored highest on the 16 validation pages (96.4%). Every proposed rewrite scored lower (72–93%). MIPROv2 kept the seed each time.
- **Generic seed:** the gap is dates (77% against 98%) and amounts. Our prompt's US month/day rule is the difference on dates.
- **Hand seed:** the DSPy arm sent our prompt word for word and still lost 6.7 points, mostly on amounts. The total was right on 80% of pages against 98%, and the subtotal on 87% against 100%. 2 replies could not be parsed (`AdapterParseError`). With the instruction held equal, **the difference is how the request is framed and the answer parsed.** Instructor asks Ollama for schema-constrained JSON; DSPy's adapter describes the schema in text and parses free output.
- **Speed:** about equal (median 5.1 s against 5.4 s a page). Optimizing took 16–18 min a run.

## Decision

Keep the hand-written prompt with Instructor. On this small local vision model, with a 4,096-token context, DSPy's optimization had nothing to gain on the wording, and its adapter cost accuracy where it matters most: amounts.

**What would reverse it:**
- a model with a larger context, so DSPy can propose from data and use image examples;
- a DSPy adapter that uses the server's schema-constrained decoding;
- a reader whose prompt is weaker than ours to begin with.

## Limits

- 60 test pages: the intervals are wide, but both exclude zero.
- One optimizer setting (`light`), and the proposer was cut down to fit the context, so a stronger search was not tried.
