# Clean synthetic classifier pilot evidence

**Status:** generator and local OCR measured on the clean synthetic pilot; full visual review remains open  
**Scope:** 20 synthetic invoices, four pilot layouts, no scan noise  
**Seed:** 304

## What ran

- Local environment: CPython 3.14.7 in `.venv`; locked dependencies include RapidOCR 3.10.1 and ONNX Runtime 1.32.0 using its CPU provider. The default `python` command on this PC is separately CPython 3.13.17; project commands use `.venv`/uv.
- `uv sync --locked`: completed successfully.
- RapidOCR integration over the generated batch: 20/20 verdicts matched ground truth; exact accuracy was 100% on each of the 12 measured printed fields and 100% overall. The report includes engine/runtime versions. This is a small clean synthetic sample, not a real-invoice performance claim.
- `.venv\\Scripts\\python.exe -m invoice_processing.cli evaluate --input-dir .cache\\pilot-output`: completed against the 20 generated invoices; eight declared arithmetic errors were flagged and twelve correct invoices were accepted.
- The OCR integration test passed (1 passed, 12.18 seconds). It exercises the actual local reader, page evidence, field extraction, and classification against synthetic truth.
- The first PNG was visually inspected. The remaining 19 pages still need the card's visual review before 03-02 can close.
- The manifest records Faker 40.69.0, Jinja2 3.1.6, Playwright 1.66.0, Chromium 160.0.8195.19, the seed, template IDs, and artifact SHA-256 hashes. The test confirmed two complete output folders for seed 304 were byte-identical.

Generated files live in ignored `.cache/pilot-output/` (81 files: 20 truth JSON, HTML, PDF, and PNG groups plus `manifest.json`). The manifest reports 12 consistent invoices, including six exact half-cent tax cases, and eight invoices with one $1.00 printed-total error.

## Compatibility and engine choice

The project virtual environment is CPython 3.14.7, despite the system `python` currently resolving to 3.13.17. RapidOCR 3.10.1 and ONNX Runtime 1.32.0 installed and ran in the existing 3.14 environment, so no interpreter change was needed. The dependencies are pinned in `pyproject.toml` and `uv.lock`.

The earlier Tesseract attempt found no local executable. The upstream Tesseract documentation links the University of Mannheim Windows distribution; Windows reported that installer signer's certificate was outside its validity period, so it was removed without running. That historical issue prompted the switch to RapidOCR, a Python package using ONNX Runtime locally. See [RapidOCR installation](https://rapidai.github.io/RapidOCRDocs/main/en/install_usage/rapidocr/install/) and [ONNX Runtime](https://pypi.org/project/onnxruntime/).

## What remains unverified

- ~~Full visual review of the 20-page pilot.~~ Done 2026-12-13: 20/20 legible and consistent ([generator-v1.md](generator-v1.md#visual-review-2026-12-13)).
- Accuracy on noisy, typical, muddled, held-out, or real invoices; performance claims do not extend beyond this synthetic clean batch.
- Full generator v1 acceptance (1,000 invoices and the final 24-template split), OCR engine bake-off, and timing measurements.
- Docker and hosted CI, which remain unverified per the S1 handoff.

Nothing in this pilot approves, routes, or releases a payment. S1-04 inbox policy remains incomplete, so the money-action review workflow has not started.

## Cost and data

All invoice names, dates, and amounts are generated synthetic content. Rendering and OCR ran locally; no real invoice, account, key, hosted model, or paid service was used. No files in `ai-portfolio-series` were edited.
