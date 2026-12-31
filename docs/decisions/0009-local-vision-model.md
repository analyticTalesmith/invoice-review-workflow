# ADR 0009: Qwen3-VL 4B Instruct as the local vision model

- **State:** accepted
- **Date:** 2026-12-13
- **Applies to:** `vision.VisionReader`, milestone-2 extraction, the OCR / vision cross-check
- **Related:** [ADR 0008](0008-ocr-engine-bakeoff.md) (RapidOCR), series DR 0012 (no new spend)

## Context

The brief pairs the OCR engine with a vision model. Where the two disagree on a field, that disagreement is an uncertainty signal. Milestone 2 needs a vision model that fits the 8 GB RTX 5060 Ti, or a verified no-cost hosted model used for synthetic data only. Structured output goes through Instructor.

## Decision

Use **`qwen3-vl:4b-instruct`** on the local Ollama server (0.40.21), called through Instructor (JSON-schema mode) on Ollama's OpenAI-compatible endpoint.

- The model returns text as printed; `vision.money_to_cents` turns amounts into integer cents.
- No hosted model.

## Evidence

18 dev-split pages, 2 per clarity × scan cell, 7 key fields each (126 fields per model). Details: [evidence](../../evidence/vision-bakeoff.md).

| Model | Key fields exact | Subtotal and total | s/page (median) | GPU placement |
|---|---|---|---|---|
| qwen3-vl:4b-instruct | 94.4% | 100% | 2.1 | 3.6 GB, 100% GPU |
| qwen3-vl:8b-instruct | 97.6% | 100% | 3.9 | 6.3 GB, 14% spilled to CPU |

- The 4B's extra misses are 4 tax IDs read as "oo-" for "00-" on old-style-figure fonts, plus one label kept in two values ("EIN ...", "Ref. ..."). Field normalization fixes both, and extraction needs it anyway for OCR (ADR 0008).
- Both models read the US date "01/09/2026" day-first. The prompt must state the date order.

## Why decide now

This is a two-way door: the model is one configuration string behind `VisionReader`. The gap is 4 fields in 126, and most of it is one fixable pattern. The 4B leaves VRAM for the other local models this machine runs, while the 8B already spills to the CPU when anything else is loaded. The vision model is a second reader, not the only one. Under Jon's rule (decide at about 70% on a two-way door), the evidence is enough.

## Alternatives considered

- **qwen3-vl:8b-instruct.** About 3 points better before normalization, but nearly twice as slow. It needs 6.3 GB and spilled to the CPU while another session had models loaded.
- **qwen3-vl thinking variants** (the default `qwen3-vl:4b` and `:8b` tags). Ruled out: they reason before answering and ignore `think: false` / `reasoning_effort="none"`. The 4B spent all 1,500 output tokens reasoning and returned no fields. They were removed from Ollama.
- **Qwen2.5-VL, Gemma 3 4B.** Not tested. They are older or weaker on documents, and two sizes of one current family were enough to decide.
- **Free hosted model (synthetic data only).** Not needed. Local meets the need at no cost, needs no account or API key, and keeps one data boundary if real invoices ever arrive.

## Consequences

- New dependency: `instructor` 1.18 (with `openai` as its client).
- Ollama must be running with `qwen3-vl:4b-instruct` pulled; this is a setup step, not part of the Python lock.
- Extraction must do field-aware normalization (o → 0 in IDs and numbers, label prefixes stripped) and state US month/day date order in the prompt.
- First load takes about 3 s; then about 2 s per page on the GPU, about 35 minutes for the 990-page corpus.

## Revisit when

- Field accuracy after normalization misses the milestone-2 target on clean pages because of vision reads. Then try the 8B with nothing else loaded.
- A new local vision model fits in about 4 GB and reads documents better.
- Real invoices enter scope (the local boundary already covers them).

## Notes

**2026-12-31, as built.** The model returns text fields as printed, but amounts as numbers (`vision.VisionFields`), which `vision.dollars_to_cents` turns into integer cents. Asked for amounts as text, the 4B model returned none on pages that print them without a currency sign. `money_to_cents` parses the amounts OCR reads.
