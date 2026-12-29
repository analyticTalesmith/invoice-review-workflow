# Evidence: OCR bake-off (milestone 2)

**Date:** 2026-12-13 · **Decision:** [ADR 0008](../docs/decisions/0008-ocr-engine-bakeoff.md) keeps RapidOCR · **Scope agreed with Jon:** RapidOCR vs PaddleOCR vs docTR; Tesseract dropped with a recorded reason.

## What ran

- **Sample:** 90 pages from the spec-scale corpus (`invoice-generator-v1.1`, seed 304). There are 10 per clarity × scan cell, all `dev` split, chosen with seed 2026. The page list is in [ocr-bakeoff/sample.txt](ocr-bakeoff/sample.txt).
- **Engines:** each ran in its own environment, on CPU, on this Windows 11 machine.
  - RapidOCR 3.10.1 + ONNX Runtime 1.32.0 in the project environment (Python 3.14). Its default models are PP-OCRv6 small.
  - PaddleOCR 3.8.0 + PaddlePaddle 3.3.1 in a throwaway Python 3.13 environment under `.cache/ocr/`. Its default models are PP-OCRv6 medium. It needs `enable_mkldnn=False`, because the oneDNN path raises `NotImplementedError (ConvertPirAttribute2RuntimeAttribute)` on Windows CPUs.
  - docTR 1.2.0 + torch 2.15 CPU: installed, **not run**. `import doctr` loads `h5py`, and Windows Application Control blocked an h5py DLL ("An Application Control policy has blocked this file"). The policy was left alone.
- **Scripts:**
  - `spikes/ocr-bakeoff/run_engine.py` is standalone, so it runs in each engine's own environment.
  - `spikes/ocr-bakeoff/score.py` uses `invoice_processing.ocr_eval`, which has 9 tests.
  - Raw scores are in [ocr-bakeoff/results.json](ocr-bakeoff/results.json).
- **Metric:**
  - Each printed field region (from the truth JSON) is scored on the OCR lines whose vertical center falls inside it and that overlap it horizontally.
  - CER is the edit distance from the printed value to its best-matching span of that text, divided by the value's length, with whitespace ignored. A label read on the same line therefore costs nothing.
  - "Exact" means CER = 0.

## Results

Scored with rotated region quads (added after the first pass; see below).

| Engine | Pages | Key-field exact | Key-field CER | Line-item exact | s/page (median, p95) |
|---|---|---|---|---|---|
| paddleocr | 90 | 98.0% | 0.24% | 96.7% | 14.79, 22.51 |
| rapidocr | 90 | 97.2% | 0.56% | 90.4% | 0.69, 1.02 |

Key-field exact-read rate by clarity / scan:

| Cell | paddleocr | rapidocr |
|---|---|---|
| clean/none | 98.7% | 97.5% |
| clean/light | 98.8% | 97.5% |
| clean/heavy | 98.7% | 96.2% |
| typical/none | 97.4% | 97.4% |
| typical/light | 96.3% | 95.1% |
| typical/heavy | 100.0% | 98.8% |
| muddled/none | 96.7% | 97.8% |
| muddled/light | 97.8% | 96.7% |
| muddled/heavy | 97.8% | 97.8% |

Exact-read rate by field:

| Field | paddleocr | rapidocr |
|---|---|---|
| vendor_name | 100.0% | 98.9% |
| vendor_tax_id | 100.0% | 96.7% |
| invoice_number | 88.5% | 82.8% |
| issue_date | 96.7% | 100.0% |
| due_date | 98.9% | 100.0% |
| subtotal_cents | 98.9% | 97.8% |
| taxes | 100.0% | 100.0% |
| total_cents | 100.0% | 100.0% |
| line_items | 96.7% | 90.4% |
| other | 92.7% | 92.7% |

**Rows by scan level** (exact-read rate of table rows):

| Scan | PaddleOCR | RapidOCR |
|---|---|---|
| None (185 rows) | 98.4% | 87.6% |
| Light (182 rows) | 97.3% | 93.4% |
| Heavy (184 rows) | 94.6% | 90.2% |

## What the errors are

- **0 read as o** in invoice numbers on the two serif templates (clean-02, typical-04), which use old-style figures. Both engines do this (invoice number exact: PaddleOCR 88.5%, RapidOCR 82.8%). It can be fixed with field-aware normalization.
- **Lone tax-flag character.** On muddled-03, RapidOCR reads the single "Y" in the tax column as Λ or X, or drops it. That accounts for 16 of its 22 row misses on unscanned muddled pages. PaddleOCR reads it correctly.
- **Stamp text inside a row** ("ENTERED", "OSTED") is read into the row by both engines. This is genuine page content, and the extractor has to cope with it.
- Totals: both engines read 100% exactly.

## Ground-truth gap found and fixed

- **First pass.** Row scores on heavy scans were 3–67% for both engines, because light and heavy scans rotate the page 1–2° but `field_regions` held only axis-aligned boxes. A row about 1,150 px wide on a rotated page has a box about 35 px taller than the row, so it took in a neighbouring row.
- **Fix, same day.** The truth now records `scan_rotation_deg`, and each region has a `quad` (rotated corners) alongside its `bbox`. The scorer measures lines in the region's own rotated frame.
- **Corpus.** Re-rendering changed only the truth JSON: all 990 PNG, PDF and HTML files are byte-identical. So the OCR runs were rescored without rerunning the engines.
- **Result.** Heavy-scan rows are now 94.6% (PaddleOCR) and 90.2% (RapidOCR), in line with the other conditions. Key-field figures moved by at most 0.2 points.

## AI review notes

- I first grouped `line_items` under "other" in the summary script, which showed 0% row accuracy on the smoke run. I caught it by inspecting per-row scores, which were correct.
- My first region rule (≥ 50% vertical overlap) was replaced by a center-inside rule, pinned by a test that fails under the old rule. It changed key-field results by less than 0.2 points. The real row problem was the rotation gap above.
- I drafted the ADR row figures (92.1%, 97.4%) and this file's comparison count (1,059) before measuring them. All were corrected to measured values (90.5%, 97.8%, 748) before committing.

## Limits

- Synthetic pages only, from one renderer and fonts. CPU timings come from one machine.
- 90 pages give 748 key-field and 551 row comparisons per engine. The key-field gap (0.8 points) is inside the noise: the standard error of the difference is about 0.8 points at 97% on 748 fields. The row gap (6 points on 551 rows) is not.
- docTR was not measured.
