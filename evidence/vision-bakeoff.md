# Evidence: local vision-model comparison (milestone 2)

**Date:** 2026-12-13 · **Decision:** [ADR 0009](../docs/decisions/0009-local-vision-model.md), `qwen3-vl:4b-instruct` · **Downloads approved by Jon:** Qwen3-VL 4B and 8B, then swapped to the instruct variants.

## What ran

- **Pages:** 18 from the spec-scale corpus, the first two of each clarity × scan cell in the OCR sample ([ocr-bakeoff/sample.txt](ocr-bakeoff/sample.txt)). All are dev split.
- **Fields:** vendor name, vendor tax ID, invoice number, issue date, due date, subtotal and total, compared with `printed_fields`. A null is right only when the field wasn't printed.
- **Stack:** Ollama 0.40.21 on the RTX 5060 Ti (8 GB) and Instructor 1.18 in JSON-schema mode via Ollama's OpenAI-compatible endpoint, at temperature 0.
  - The prompt asks for text exactly as printed, dates as YYYY-MM-DD even when impossible, and null for anything not printed.
  - `vision.money_to_cents` converts amounts to cents; it has tests.
- **Script and data:** `uv run python spikes/vision-bakeoff/run.py .cache/v1-full .cache/vision qwen3-vl:4b-instruct qwen3-vl:8b-instruct`. Raw replies and scores are in [vision-bakeoff/results.json](vision-bakeoff/results.json).
- **Shared GPU:** another session had `qwen3:4b` and `nomic-embed-text` loaded in Ollama during the run, so placements and timings reflect a shared GPU.

## Results

| Model | Key fields exact | clean | typical | muddled | s/page (median, max) | Failed replies |
|---|---|---|---|---|---|---|
| qwen3-vl:4b-instruct | 94.4% | 90% | 98% | 95% | 2.1, 2.3 | 0 |
| qwen3-vl:8b-instruct | 97.6% | 98% | 95% | 100% | 3.9, 4.2 | 0 |

| Field | 4B | 8B |
|---|---|---|
| vendor_name | 100% | 100% |
| vendor_tax_id | 72% | 100% |
| invoice_number | 94% | 89% |
| issue_date | 94% | 94% |
| due_date | 100% | 100% |
| subtotal_cents | 100% | 100% |
| total_cents | 100% | 100% |

Placement: the 4B used 3.6 GB, 100% on the GPU. The 8B used 6.3 GB, 14% on the CPU and 86% on the GPU.

## Every miss

| Page | Cell | Model | Field | Read | Printed |
|---|---|---|---|---|---|
| inv-000142 | clean/none | 4B | vendor_tax_id | oo-307967 | 00-307967 |
| inv-000314 | clean/light | 4B | vendor_tax_id | oo-3624087 | 00-3624087 |
| inv-000567 | clean/light | 4B | vendor_tax_id | oo-0634884 | 00-0634884 |
| inv-000002 | clean/heavy | 4B | vendor_tax_id | oo-3853346 | 00-3853346 |
| inv-000023 | muddled/light | 4B | vendor_tax_id | EIN 00-2662841 | 00-2662841 |
| inv-000023 | muddled/light | 4B | invoice_number | Ref. SPC03502 | SPC03502 |
| inv-000002 | clean/heavy | 8B | invoice_number | FPWo8109 | FPW08109 |
| inv-000049 | typical/light | 8B | invoice_number | CWSO8522 | CWS08522 |
| inv-000012 | typical/heavy | both | issue_date | 2026-09-01 | 2026-01-09 (printed "01/09/2026") |

## Findings

- **Old-style figures again.** On the serif templates, "0" is read as "o" or "O", the same confusion as both OCR engines (ADR 0008). Field-aware normalization fixes it.
- **Label kept with the value.** On the muddled statement layout, the 4B twice kept the label ("EIN ", "Ref. "). Stripping known label prefixes fixes it.
- **Ambiguous US dates.** Both models read 01/09/2026 day-first. The prompt must state month/day order for US vendors.
- **Amounts are solid.** Both models read every subtotal and total exactly, including the negative credit note in the sample.
- **Thinking variants are unusable here.** The default `qwen3-vl:4b` tag reasons before answering and ignored both `think: false` (native API) and `reasoning_effort="none"` (OpenAI endpoint). It spent all 1,500 output tokens reasoning and returned an empty answer. They were swapped for the instruct tags with Jon's approval and removed.

## Limits

- 18 pages and 126 fields per model. The 3.2-point gap is 4 fields: indicative, not significant.
- Ollama ran with its default 4,096-token context. A full page used about 2,200 prompt tokens.
- Synthetic pages only.
