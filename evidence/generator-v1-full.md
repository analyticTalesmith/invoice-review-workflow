# Evidence: generator v1 at spec scale

**Date:** 2026-12-13 · **Card:** [03-01](../docs/cards/03-01-generator-v1.md) · **Split:** frozen by [ADR 0007](../docs/decisions/0007-freeze-template-split.md)

## What ran

```
uv run invoice-pilot generate-v1 --full --output .cache/v1-full
```

- `invoice-generator-v1.1`, seed 304, Chromium 160.0.8195.19, Playwright 1.66, Pillow 13.
- 990 invoices × (HTML, PDF, scanned PNG, truth JSON) plus `manifest.json` with SHA-256 for all 3,960 files. About 990 MB, rendered in about 6 minutes on this machine. Output is ignored under `.cache/` and rebuilt from the seed.
- Test suite: 32 passed (`uv run pytest`), including the composition, the acceptance check, the split pin and an edge-case render. pyright strict: 0 errors. ruff: clean.

## Composition

| Per clarity × scan cell (9 cells) | Count |
|---|---|
| Correct | 33 |
| Tricky but correct (7 kinds rotating) | 33 |
| Arithmetic error | 11 |
| Date-logic error | 11 |
| Reference error | 11 |
| Missing-field error | 11 |
| **Total** | **110** |

- Overall: 594 correct (60%, half of them tricky) and 396 with exactly one injected error (40%), matching the generator spec's v1 mix.
- Tricky kinds: discount, tax-exempt line, mixed tax rates, half-cent rounding, credit note, zero-price line, shipping + discount (42–45 each).
- Error details are balanced within each type: arithmetic 24–25 each across 4 details, and 33 each for the 3-detail types.
- Split: dev 534, test 128 (every fifth dev-template invoice per cell), heldout_template 328.

## Acceptance check

`checks.invoice_failures` is run over the corpus in sequence order, with a context of received date, known vendors and earlier (vendor, number) pairs. **Every invoice fails exactly its injected detail, and every correct or tricky invoice fails nothing** (`test_each_invoice_fails_exactly_its_injected_check_in_sequence`). Reused invoice numbers point to an earlier same-vendor invoice with a different total.

## Visual review

A fresh-eyes subagent (Sonnet) reviewed 60 pages: 20 per tier, every template at least twice, weighted toward the new cases. The sheets are in `.cache/review-full/`, and two are committed here as samples.

- **Result: 60/60 pass** against the rubric (legible and believable for the tier; no key value clipped or covered; scans readable; case shown correctly; nothing broken).
- Ground truth spot checks: 9/9 matched (3 per tier, heavy scans, credit notes, missing totals, mixed rates). Total and tax-ID regions sit on the printed values.
- Credit notes print CREDIT NOTE with negative amounts. Missing fields leave the label with a blank value and never print "None". Impossible dates read as such (06/31/2026). Reduced-rate and exempt lines are marked on the page.
- Limits: 54 of the 60 pages were judged from contact-sheet thumbnails, and 9 were checked at full resolution as crops. The review ran before the error-detail rebalance, which changed only which error each slot carries, not the templates.

Samples: [typical](generator-v1/full-typical-sample.jpg), [muddled](generator-v1/full-muddled-sample.jpg).

## Realism follow-ups (not blocking)

1. Long muddled invoices repeat catalog items with variant suffixes, "(black)" or "visit 2", which looks synthetic. A bigger per-vendor catalog would fix it.
2. Some muddled column headers sit slightly off their value columns.
3. A zero-price "Complimentary sample" row shows a Y tax flag. This is plausible but odd.

## Not in v1

Page-2 tables, multi-error invoices, PO matching, and history cases (recurring series, duplicate copies, double billing; milestone 4). The truth JSON schema is not frozen (ADR 0007).
