# 03-01: Synthetic invoice generator v1

**State:** demonstration batch and spec-scale corpus (990 invoices) implemented and tested; template split frozen ([ADR 0007](../decisions/0007-freeze-template-split.md)); history corpus (323 invoices, recurring series, copies, double billing) added in milestone 4 ([ADR 0010](../decisions/0010-ledger-and-history-checks.md))  
**Milestone:** 1 — Generator v1  
**Primary user:** Builder as primary user  
**Risk:** Moderate; synthetic data contract feeds later evaluation and training

## User story

As a builder evaluating invoice extraction and checks, I need a seeded catalog of realistic synthetic invoices with exact ground truth across layout and scan conditions, in order to measure later workflow behavior without using real financial data.

## Journeys

### Generate the template catalog

Given the documented generator configuration  
When I build the v1 batch  
Then it uses 24 stable template IDs, eight each for clean, typical, and muddled clarity, with eight template IDs held out and balanced across clarity tiers

### Include realistic business and invoice content

Given a generated invoice  
When I inspect its page and truth record  
Then it has a fictional supplier name and business address, a bill-to name and address, line-item and tax/total information, and optional business details such as purchase-order reference, payment terms, remittance contact, or footer copy; a ship-to address appears only for physical goods

### Exercise layout and scan conditions

Given the v1 configuration  
When I generate the batch  
Then clean, typical, and muddled content layouts are crossed with none, light, and heavy scan conditions; scan noise is applied to the PNG while the HTML/PDF remain clean source artifacts, and truth regions point into the resulting PNG

### Measure correctness cases

Given the small v1 measurement batch  
When deterministic reference checks validate its ground truth  
Then each clarity-by-scan cell has ten invoices, six correct and four with one declared arithmetic error, and the manifest reports each cell's counts

### Reproduce the same batch

Given the same seed and tool versions  
When I generate the batch twice  
Then all documented HTML, PDF, PNG, truth, and manifest artifacts are byte-identical

### Preserve the held-out split

Given the 24-template catalog  
When the batch is generated  
Then eight template IDs remain held out, balanced 3/3/2 across clarity tiers, and the remaining templates are marked dev; the split is stable for Project 06

### Keep generation local and synthetic

Given generator v1 is run  
When the batch completes  
Then it uses only Faker-generated and curated fictional content with local rendering/transforms, makes no network calls, and requires no account, key, or paid service

## Scope

- Twenty-four template configurations: eight per clarity tier and eight stable held-out IDs.
- A 90-invoice demonstration batch: ten invoices per clarity × scan cell; six correct and four with one arithmetic error per cell.
- Supplier and bill-to business addresses on all invoices; optional ship-to only for physical goods.
- Optional invoice details and realistic decorative/footer copy with controlled variation; no real bank/card numbers or real invoice data.
- Clean HTML/PDF source and none/light/heavy transformed PNG, with deterministic per-field regions and per-invoice JSON truth.
- No scan noise in the 20-invoice RapidOCR baseline; it remains the clean regression set.

## Proof and quality rubric

- Test reproducibility, catalog counts/split, cell composition, truth consistency, deterministic scan transforms, and field-region bounds.
- Inspect 20 rendered pages per clarity tier before calling that tier visually accepted.
- Layouts remain legible and believable as fictional business records; typical pages vary labels and optional details; muddled pages add density, competing text, and less-direct placement while preserving the intended values.
- Scan damage changes legibility without making the source truth or expected label ambiguous.
- Report extraction accuracy by tier and scan condition separately; results are synthetic-only and descriptive.

## Dependencies and boundaries

- The earlier 20-invoice clean pilot remains available as the RapidOCR regression baseline.
- Follows ADR 0001 modular monolith and series ADR 0005 synthetic invoice data. Stable held-out template IDs must not change after Project 06 begins without a migration decision.
- S1-04 inbox policy is not implemented. No money-action review or payment workflow may begin until that dependency is ready.
- No changes to the series folder; series-level decisions are reported to Jon for recording there.

## Implementation notes (2026-12-13)

- `src/invoice_processing/generator_v1.py` and `templates/v1/`: nine base layouts (classic, banded, ledger; modern, letterhead, sidebar; dense, statement, carbon) styled into 24 template IDs. Held-out templates use layouts no dev template uses (ledger, sidebar, carbon).
- Each clarity × scan cell: 3 correct, 3 tricky-but-correct (discount, tax-exempt line, half-cent rounding, zero-price line, shipping + discount, in rotation), and 4 arithmetic errors, one of each kind: line amount, line sum, tax, total. Downstream figures stay consistent with the injected mistake, so each error fails exactly one check (`checks.arithmetic_failures`).
- Scan transforms are seeded Pillow operations on the PNG ([ADR 0006](../decisions/0006-pillow-scan-transforms.md)); regions are mapped through the rotation.
- `uv run invoice-pilot generate-v1 --output .cache/v1-output` renders the batch in about 30 seconds.

- Visual review 2026-12-13 ([evidence](../../evidence/generator-v1.md#visual-review-2026-12-13)): handwritten notes moved clear of values; realism follow-ups for the spec-scale pass: vary handwriting phrases and stamp positions, replace Faker taglines with curated copy, fill more of the page (remittance stubs, notes, longer tables), and use plausible quantities per item.

## Spec-scale corpus (2026-12-13)

- `uv run invoice-pilot generate-v1 --full --output .cache/v1-full`: 990 invoices, 110 per clarity × scan cell. Each cell has 33 correct, 33 tricky-but-correct, and 44 errors: 11 each of arithmetic, date logic, reference and missing field. Rendering takes about 6 minutes and about 1 GB.
- Tricky-but-correct kinds: discount, tax-exempt line, mixed tax rates (reduced-rate lines), half-cent rounding, credit note (negative total), zero-price line, shipping + discount.
- Error kinds: line amount, line sum, tax, total; due before issue, issue after receipt, impossible date; reused invoice number (points to the earlier invoice), malformed tax ID, unlisted vendor; missing invoice number, total, or vendor name.
- `checks.invoice_failures` is the reference checker. Every invoice fails exactly its injected check, evaluated in sequence order.
- Truth additions beyond the spec's example: `document_type`, `received_date`, `vendor_tax_id`, per-line `tax_category` with per-tax `category`, `decor` (note and stamp placement), `scan_rotation_deg`, and a rotated `quad` (corners in PNG pixels, top-left clockwise) beside each region's `bbox`, and `split` values `dev`, `test` and `heldout_template`. The truth schema is **not frozen** yet (ADR 0007).
- Not in v1: page-2 tables (every page fits one letter page at up to 16 lines), multi-error invoices, PO matching (history cases are in the separate history corpus below).

## History corpus (2026-12-14, generator v1.3)

- `uv run invoice-pilot generate-v1 --history --seed 410 --output .cache/history-v1`: 323 invoices issued over 2026, in arrival order ([ADR 0010](../decisions/0010-ledger-and-history-checks.md)). The v1 corpora are unchanged; a test pins their truth digests.
- 150 ordinary invoices (half tricky-but-correct) from the v1 vendors; 24 repeat orders (the same items in other quantities, which must not read as double billing).
- Seven recurring vendors (five monthly, two quarterly; a `cadence` on the vendor list), each with one template for the year and a footer naming the billing period. 56 regular charges stay correct.
- Injected relative to an earlier invoice: 30 duplicate copies (same page, another scan quality), 15 copies of the same file (byte-identical PNG and PDF), 30 double bills (new number, same items and amount, 1–45 days later), 6 second charges in one billing period, 6 amount changes, 6 extra line items. `sequence.related_invoice_id` names the earlier invoice; `sequence.recurring_series_id` names the series.
- Acceptance check: replaying the corpus against a ledger of earlier truth, each invoice fails exactly its injected history check and no recurring charge or repeat order is flagged.
- Visual check 2026-12-14: recurring pages in each tier (clean-02, typical-04, muddled-04) and an extra-line anomaly (typical-07) read correctly by eye. Muddled pages keep v1's random stamps, so a regular charge can carry a "COPY" stamp; the checks do not read stamps.

## Open questions

- Visual acceptance of 20 examples per clarity tier remains after implementation.
- OCR extraction across all scan/clarity combinations is a later measurement; this card does not close the classifier card or claim robust OCR.
