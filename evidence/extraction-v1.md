# Evidence: combined extraction on the clean tier (milestone 2)

> **Update 2026-12-14: label check added.** Corpus `invoice-generator-v1.2`: the letter-O tax-ID variant is replaced by a misplaced hyphen, by Jon's decision, and only those pages changed.
>
> A confirmed value must now also sit next to its own label, or no label. Its nearest label before it (in its line, to its left, or a label-only line above) must not name another field. A vendor name must not look like an address.
>
> | Set | Fields correct | Confirmed | Wrong fields | Wrong fields flagged | Correct fields flagged |
> |---|---|---|---|---|---|
> | Test split (40 pages) | 98.6% (276 / 280) | 96.8% | 4 | **4** | 2 |
> | Held-out templates (123 pages) | 99.1% (853 / 861) | 98.3% | 8 | **8** | 6 |
>
> - **Every confirmed field is correct** (1,117 of 1,117), and every wrong field is flagged (12 of 12).
> - Why the 12 were flagged: looks like an address (6), not read by OCR (3), labelled subtotal (2), labelled PO (1).
> - 8 correct fields (0.7%) are flagged needlessly: 7 not read by OCR, 6 of them on template clean-06, and 1 due date taken as labelled by an issue-date label.
> - A first run of the check flagged 159 correct fields. The regex alternations listed "due" before "due date" and "total" before "total credit", so multi-word labels were cut short. Longest-first ordering fixed it, with a test for those labels.
>
> The sections below describe the first pass, before the label check.

**Date:** 2026-12-13 · **Readers:** RapidOCR ([ADR 0008](../docs/decisions/0008-ocr-engine-bakeoff.md)) + `qwen3-vl:4b-instruct` via Instructor ([ADR 0009](../docs/decisions/0009-local-vision-model.md)) · **Code:** `reconcile.py`, `vision.py`

## How it works

- The vision model reads each key field as printed; tested code turns amounts into integer cents.
- Normalization: o/O → 0 next to digits in invoice numbers, and everywhere in tax IDs; label words ("EIN", "Ref.", "No.") are stripped.
- OCR then confirms each value. A field is **confirmed** when an OCR line, or a line joined with the line it wraps onto, contains those characters (dates in any template format, amounts by cent value). The OCR line becomes the field's evidence: quote, bounding box and confidence.
- A field OCR does not confirm is **unconfirmed**, the uncertainty signal for review. A field the model reports as not printed is **absent**.

## What ran

- **Pages:** all 163 clean-tier pages that played no part in choosing the readers. That is 40 in the `test` split and 123 on the 3 held-out templates (layouts neither reader was chosen on). Script: `uv run python spikes/extraction-eval/run.py .cache/v1-full .cache/extraction`; records are in [extraction-v1/results.json](extraction-v1/results.json).
- **Fields:** 7 per page (vendor name, tax ID, invoice number, issue date, due date, subtotal, total), 1,141 in all. A field the page doesn't print is correct only when read as missing.
- **Scoring rule:** vendor names are compared without case. The held-out "ledger" layout uppercases the name in CSS while the truth stores the HTML text. On the first pass, exact-case scoring put vendor name at 0% on those templates although every read was right.
- **Speed:** median 2.7 s per page for both readers, local, with 0 failed vision replies.

## Results

| Set | Pages | Fields correct | Confirmed | Accuracy of confirmed fields | Evidence box on the field |
|---|---|---|---|---|---|
| Test split | 40 | **98.6%** (276 / 280) | 98.2% | 98.9% | 97.8% |
| Held-out templates | 123 | **99.0%** (852 / 861) | 99.0% | 99.2% | 98.3% |

| Field | Test | Held-out templates |
|---|---|---|
| vendor_name | 95.0% | 96.7% |
| vendor_tax_id | 100.0% | 99.2% |
| invoice_number | 100.0% | 99.2% |
| issue_date | 100.0% | 100.0% |
| due_date | 97.5% | 100.0% |
| subtotal_cents | 100.0% | 100.0% |
| total_cents | 97.5% | 97.6% |

By scan level, fields correct: none 99.2%, light 98.4%, heavy 99.0%.

- **Flag quality:** 7 of 1,141 fields (0.6%) were flagged although correct, down from 20 before wrapped OCR lines were joined. Six are on held-out template clean-06.

## What goes wrong: 13 wrong fields

1. **Fields not printed get a value anyway (11 of 13).** Missing-field error pages leave the vendor name, invoice number or total off the page. The model returned null for only 4 of those 15 fields. Otherwise it filled in something printed nearby:
   - the supplier's street address as the vendor name (5)
   - the PO number as the invoice number (1)
   - another amount on the page as the total (4)
   - an address-plus-city line (1)

   Because that text *is* printed, OCR confirms 9 of the 11. Confirmation catches misreads, not the wrong thing read. **Consequence for milestone 3:** missing-field errors will be under-detected unless extraction ties each value to its label. This is logged in the inbox.
2. **A malformed tax ID hidden by normalization (1).** One injected `malformed_tax_id` puts a letter O in place of a zero (`00-73O6759`). Tax-ID normalization turns every O into 0 to undo the readers' old-style-figure confusion, so it erases this error. Both readers confuse 0 and O on these fonts, so this variant can't be told apart from a misread. This is logged in the inbox as a decision.
3. **A US date read day-first (1).** 07/06/2026 was read as 2026-06-07 despite the prompt. It was flagged (unconfirmed), so the cross-check worked.

Of the 13 wrong fields, 3 were flagged.

## Limits

- Clean tier only (the milestone-2 target); typical and muddled pages come next.
- Synthetic pages; the checks run on single invoices only.
