# Generator v1 demonstration batch — evidence (2026-12-13)

**Scope:** 90 synthetic invoices, seed 304, 24 template IDs over 9 base layouts, clarity (clean/typical/muddled) × scan (none/light/heavy). This is the ADR 0005 demonstration batch, not the ~1,000-invoice spec-scale corpus.

## What ran

- `uv run invoice-pilot generate-v1 --seed 304 --output .cache/v1-output`: 361 files (90 × HTML, PDF, PNG, truth JSON, plus `manifest.json`), about 30 s on this PC, 89 MB.
- Tool versions (from the manifest): Faker 40.69.0, Jinja2 3.1.6, Pillow 13.0.0, Playwright 1.66.0, Chromium 160.0.8195.19; CPython 3.14.7.
- `uv run pytest`: 21 passed, including both generator v1 test files.
- Reproducibility: the test generates the batch twice and compares every byte; five further regenerations were also identical (see [what-failed.md](what-failed.md) for the fix that got there).
- `uv run pyright` (strict): 0 errors. `uv run ruff check` and `ruff format --check`: clean.
- Local CI steps: `uv lock --check`, `uv sync --locked --all-groups`, `npm ci`, `npm run eval` (1/1 passed), `npm run sbom`, `cyclonedx-py environment` all succeeded. `docker build` **not run**: the Docker engine did not respond.

## Composition (from the manifest)

| Per clarity × scan cell | Count |
|---|---:|
| Correct | 3 |
| Tricky but correct (discount, tax-exempt line, half-cent rounding, zero-price line, shipping + discount) | 3 |
| Arithmetic error, one of each: line amount, line sum, tax, total | 4 |

Every invoice re-validates: correct ones pass all four arithmetic checks, and each error invoice fails exactly its declared check (`tests/test_generator_v1_truth.py`).

## Held-out split (proposed, not yet frozen)

| Clarity | Dev templates (layout) | Held-out templates (layout) |
|---|---|---|
| clean | clean-01..03 (classic), clean-04..05 (banded) | clean-06..08 (ledger) |
| typical | typical-01..03 (modern), typical-04..05 (letterhead) | typical-06..08 (sidebar) |
| muddled | muddled-01..03 (dense), muddled-04..06 (statement) | muddled-07..08 (carbon) |

Held-out templates use base layouts that no dev template uses, so held-out results measure unseen layouts rather than unseen colours.

## Samples

- [layouts-clean.jpg](generator-v1/layouts-clean.jpg), [layouts-typical.jpg](generator-v1/layouts-typical.jpg), [layouts-muddled.jpg](generator-v1/layouts-muddled.jpg): one page per base layout, no scan damage.
- [scans-with-regions.jpg](generator-v1/scans-with-regions.jpg): light and heavy scans with the truth regions drawn in red.

## Visual review (2026-12-13)

A fresh-eyes reviewer (a Sonnet subagent with a written rubric) looked at all 20 pilot pages and all 90 v1 pages on contact sheets, opened 8 pages at full resolution, and spot-checked ground truth on 8 pages across tiers and scans. Most pages were judged from thumbnails only.

- **Pilot:** 20/20 pass. The pages are legible but very plain: one line item, identical dates, mostly empty.
- **v1, first pass:** clean 30/30, typical 30/30, muddled 26/30. The four borderline muddled pages (inv-000013, 040, 047, 066) all had a handwritten note over line-item rates or tax labels. The amounts stayed legible, but the labels became ambiguous.
- **Fixed:** handwritten notes in the dense and carbon layouts now sit in the page flow below the totals, as the statement layout already did. Checked on a new sheet (inv-000016, 040, 050). Repeated catalog items now keep one price per invoice. The batch was regenerated after these fixes, so the page ids above refer to the first pass.
- **Ground truth:** 8/8 spot checks matched (invoice number, due date, total, and the total region sitting on the printed total), including five heavy scans.
- **Left for the spec-scale pass (card 03-01):** handwriting phrases repeat; stamps usually land on the ship-to block; Faker taglines read as buzzword nonsense; pages are mostly blank below the table; quantities are sometimes implausible.

## Limits

Synthetic, fictional data only. Nothing here measures OCR accuracy on v1 pages (milestone 2 / 5), and nothing claims realism beyond the review above.
