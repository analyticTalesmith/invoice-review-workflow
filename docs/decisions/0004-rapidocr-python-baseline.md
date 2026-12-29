# ADR 0004: Use RapidOCR with ONNX Runtime for the local pilot

- **State:** accepted for the pilot
- **Date:** 2026-12-13
- **Applies to:** clean synthetic invoice OCR and classification
- **Supersedes:** [ADR 0002](0002-tesseract-clean-baseline.md)

## Context

The 20-image classifier pilot needs local text recognition and page regions. The Tesseract package wrapper installed, but Windows had no Tesseract executable. The current UB Mannheim installer was linked from upstream Tesseract documentation, but Windows reported its signer certificate expired; it was not run. Jon chose to get OCR working and prioritize compatibility in the existing project environment (CPython 3.14.7).

## Decision

Use RapidOCR 3.10.1 with ONNX Runtime 1.32.0 on CPU. Pin both Python packages in this repo; RapidOCR supplies its small default models in its wheel, and ONNX Runtime is installed as a Python wheel. Keep OCR behind the existing reader adapter. The images and recognition run remain local; there is no hosted OCR fallback.

## Options considered

- **Do nothing:** safe, but the critical image-to-classification path remains unusable.
- **Run the downloaded Tesseract installer:** familiar baseline, but the signer certificate verification failed on this machine.
- **PaddleOCR:** capable local alternative, but separates its package from the selected inference engine and has a larger setup surface for this narrow pilot.
- **RapidOCR + ONNX Runtime (chosen):** small OCR models bundled in a Python wheel, with a Windows CPython 3.14 ONNX Runtime wheel available; the costs are additional Python packages and a runtime-version compatibility check.
- **Hosted OCR:** excluded by ADR 0012 and the synthetic-only local boundary.

## Consequences

- The retired `rapidocr-onnxruntime` package is not used; current RapidOCR documentation says development continues in `rapidocr`.
- The pilot records RapidOCR and ONNX Runtime versions in its evaluation report.
- Results on 20 clean synthetic pages are descriptive only and do not establish real-invoice performance.
- If the locked install or 3.14 run fails, revisit whether to use the existing system Python 3.13.17 or choose another local runtime; do not add hosted processing.

## How we check it

Install from the locked project dependencies in the project virtual environment, OCR the full synthetic batch, and verify field evidence bounds, field accuracy, and expected accept/flag results. Target: all 20 verdicts match ground truth. No payment action is part of this check.
