# ADR 0002: Use Tesseract for the clean local baseline

- **State:** superseded by [ADR 0004](0004-rapidocr-python-baseline.md)
- **Date:** 2026-12-13
- **Applies to:** the clean invoice extraction/classification pilot

## Context

The classifier pilot needs real text recognition from generated page images without sending invoice content to a hosted service or making a model call. The handoff calls for a later Tesseract/PaddleOCR/docTR bake-off and a separate local vision-model evaluation; the current scope is intentionally smaller.

## Decision

Use Tesseract's English CPU OCR as the first local reader for clean synthetic pages. Keep the reader behind a small Python interface so other OCR readers can be compared later. Use `pytesseract` only as the wrapper. Treat the result as a baseline, not as the winning OCR engine or a production AP decision.

## Alternatives considered

- **Extract the PDF text layer:** simplest and highly accurate for Playwright PDFs, but it bypasses OCR and would not test the image-reading path.
- **PaddleOCR or docTR now:** directly matches the planned bake-off, but adds heavier setup and compute before the tiny clean baseline is proven.
- **A hosted vision model:** may improve extraction, but adds external data transfer, account/quota risk, and no-spend verification work. It is out of scope for the pilot.
- **Tesseract baseline (chosen):** local, CPU-friendly, and an explicit bake-off candidate; it may be weaker on complex or degraded pages, which the pilot does not cover.

## Consequences

- The pilot records OCR engine and trained-data versions with its metrics.
- OCR confidence and evidence coordinates are exposed for measurement; they do not grant payment authority.
- The Tesseract binary is a separate Windows prerequisite; setup must remain local and documented. A missing binary produces a useful unavailable state.
- The series' future bake-off remains necessary before broader extraction claims.

## Revisit when

The local baseline misses the pilot's prewritten threshold, the Windows binary cannot be installed safely, or the planned bake-off demonstrates another reader is a better fit.
