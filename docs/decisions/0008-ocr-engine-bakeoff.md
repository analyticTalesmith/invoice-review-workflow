# ADR 0008: Keep RapidOCR as the OCR engine after the bake-off

- **State:** accepted
- **Date:** 2026-12-13
- **Applies to:** `ocr.RapidOcrReader`, milestone-2 extraction and everything downstream
- **Builds on:** [ADR 0004](0004-rapidocr-python-baseline.md), which chose RapidOCR because it installed, not on measurement

## Context

Milestone 2 asks for an OCR engine chosen by a bake-off on generator output. Jon scoped it on 2026-12-13 to RapidOCR, docTR and PaddleOCR, with Tesseract dropped for a recorded reason. The engine reads every page the checks run on. A wrong choice would surface later as extraction errors that look like checker bugs.

Method ([evidence](../../evidence/ocr-bakeoff.md)):
- 90 pages: 10 from each clarity × scan cell, all from the `dev` split, so the choice isn't tuned on test or held-out data.
- CPU only, on this machine.
- Each printed field region is scored on the OCR text read inside it: the character error rate (CER) of the printed value against the best-matching span, with whitespace ignored. This is `ocr_eval`, with tests.

## Results

| Engine (model) | Key-field exact | Key-field CER | Row exact | Seconds/page (median, p95) |
|---|---|---|---|---|
| RapidOCR 3.10.1 (PP-OCRv6 small, ONNX) | 97.2% | 0.56% | 90.4% | 0.69, 1.02 |
| PaddleOCR 3.8.0 (PP-OCRv6 medium) | 98.0% | 0.24% | 96.7% | 14.79, 22.51 |

Key fields are vendor name, tax ID, invoice number, dates, subtotal, taxes and total. Rows cover all scan levels (551 rows) and are scored with rotated region quads.

## Decision

Keep **RapidOCR 3.10.1 with ONNX Runtime on CPU** behind the existing reader adapter.

- On key fields it is within one point of PaddleOCR, and it reads every total exactly.
- It is about **21× faster**: the 990-page corpus takes about 11 minutes, against about 4 hours.
- It runs on the project's Python 3.14. PaddlePaddle 3.3.1 has no 3.14 wheel, so it would need a separate 3.13 service.
- PaddleOCR's lead comes from its larger model of the same family, mainly on lone characters (the Y/N tax flag) and on 0 vs o in old-style numerals.

Those known weak spots are handled downstream rather than by a slower engine:
- Field-aware normalization (o → 0 inside invoice numbers and amounts).
- The vision model as a second reader, whose disagreement flags a field (brief: "disagreement between them is an uncertainty signal").

### Why decide now (Jon, 2026-12-13)

This is a two-way door: the engine sits behind the reader adapter, so replacing it later means changing one adapter, not the pipeline. The evidence is well past the roughly 70% needed to decide: RapidOCR does the job on every condition tested. Measuring a third engine, or chasing the last point or two, would cost more than it could change. As in production, a 2% gain does not justify paying several times more per page.

## Alternatives considered

- **PaddleOCR (PP-OCRv6 medium).**
  - Slightly more accurate: +0.8 points on key fields (within noise), and +6 points on rows, mostly the tax flag.
  - About 15 s per page on CPU.
  - Needs Python ≤ 3.13.
  - On Windows CPUs it crashes in its oneDNN executor unless `enable_mkldnn=False` is set (PaddlePaddle 3.3.1).
- **docTR 1.2.0 (PyTorch, CPU).** Not evaluated, by decision. It installed, but it imports `h5py` unconditionally, and Windows Application Control on this machine blocks an h5py DLL. Jon chose not to pursue it (see below).
- **Tesseract.** Dropped with Jon's approval. The Windows installer's signer certificate failed verification (ADR 0004). It could run in a Debian container, but the series brief allows dropping it with a recorded reason, and the two PP-OCR engines already cover the strong-accuracy end.
- **Hosted OCR.** Excluded: local-only boundary (ADR 0004, series DR 0012).

## Consequences

- No dependency change: RapidOCR is already pinned and integrated.
- The extraction layer owns field normalization for the 0/o confusion and must treat a single-character tax flag as low confidence.
- **A ground-truth gap was found and fixed here.** Rotated scans made axis-aligned row boxes swallow neighbouring rows. The truth now records `scan_rotation_deg` and a rotated `quad` per region, which brought heavy-scan row scores from 3–67% to about 90–95%.
- The engine runners and scorer are kept in `spikes/ocr-bakeoff/` so the bake-off can be rerun.

## Revisit when

- Field accuracy after normalization and the vision cross-check misses the milestone-2 target on clean pages because of OCR errors. Then try RapidOCR with PP-OCRv6 medium ONNX models, then PaddleOCR.
- A GPU path becomes part of the deployment, which changes the speed trade-off.
- Real (non-synthetic) invoices enter scope.

## Notes

**2026-12-31, as built.** Two statements above don't match the code:

- **The letter O is read as zero in invoice numbers and tax IDs only,** not in amounts (`reconcile`). An amount OCR reads with a letter O is not matched, so the field is marked unconfirmed.
- **A tax flag is not treated as low confidence,** because OCR never checks tax marks. [ADR 0018](0018-misread-tax-marks-go-to-review.md) covers what happens when a mark may have been misread.
