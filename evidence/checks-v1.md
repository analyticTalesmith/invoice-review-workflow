# Evidence: flag precision and recall per error type (milestone 3)

**Date:** 2026-12-14. **Code:** commit 2442fee. **Corpus:** `invoice-generator-v1.2`, all three clarity tiers and scan levels.

**Pipeline, end to end:** page image → RapidOCR + `qwen3-vl:4b-instruct` reading → OCR confirmation and label check (`reconcile`) → deterministic checks → verdict (`verdict.decide`):

- **flag:** a check fails;
- **review:** the checks pass, but a key field was not confirmed by OCR, or an amount, date or tax ID could not be read;
- **accept:** otherwise.

**Context:** the duplicate check's ledger holds the printed vendor and number of every earlier invoice in sequence, as an accounts-payable ledger would.

**Method:** iterated on a dev sample (every 4th `dev` page, 134 pages). Then one run on the test split (128 pages, seen layouts) and held-out templates (328 pages, unseen layouts), per ADR 0007. Run: `spikes/checks-eval/run.py <corpus> <out> report`. Results: `checks-v1/results-report.json`.

## Headline

- **No erroneous invoice was accepted:** 173 of 179 were flagged, and 6 sent to review.
- **Correct invoices:** 237 of 277 accepted, 20 flagged (7.2%), 20 sent to review.
- **Flag precision at a realistic 5% error rate:** 41.3%. Every false flag traced on dev came from a misread (tax category marks, a missed discount), not from check logic. At 5% errors, more than half of flags would be false alarms, so this is the number to raise next.
- **Weak spot:** the held-out "carbon" layout (muddled-07 / muddled-08) gives 13 of the 20 false flags. Line-item reading is exact on 98 of 130 muddled pages, against 162 of 163 clean pages.
- **A missing vendor is often named as an unknown vendor** (8 of 18): the model reads a logo monogram or web address as the name. The invoice is still flagged, with the reference reason instead of missing-field.
- Median 6.01 s/page.

How to read the columns:

- **Recall (check names it):** the failing check names the injected error.
- **Caught:** the invoice was not accepted, so a human sees it.
- **Precision:** when a check names this error, how often the invoice really has it.

## Test split (seen layouts, 128 pages)

| Error detail | Reason | Injected | Recall (check names it) | Caught (not accepted) | Precision (when the check names it) |
|---|---|---|---|---|---|
| due_before_issue | date_logic | 4 | 100.0% (4/4) | 100.0% (4/4) | 100.0% (4/4) |
| duplicate_invoice_number | reference | 3 | 100.0% (3/3) | 100.0% (3/3) | 100.0% (3/3) |
| impossible_date | date_logic | 9 | 100.0% (9/9) | 100.0% (9/9) | 100.0% (9/9) |
| issue_in_future | date_logic | 6 | 100.0% (6/6) | 100.0% (6/6) | 100.0% (6/6) |
| line_amount_mismatch | arithmetic | 2 | 100.0% (2/2) | 100.0% (2/2) | 66.7% (2/3) |
| line_sum_mismatch | arithmetic | 1 | 100.0% (1/1) | 100.0% (1/1) | 50.0% (1/2) |
| malformed_tax_id | reference | 5 | 100.0% (5/5) | 100.0% (5/5) | 100.0% (5/5) |
| missing_invoice_number | missing_field | 5 | 100.0% (5/5) | 100.0% (5/5) | 100.0% (5/5) |
| missing_total | missing_field | 4 | 100.0% (4/4) | 100.0% (4/4) | 100.0% (4/4) |
| missing_vendor | missing_field | 2 | 50.0% (1/2) | 100.0% (2/2) | 100.0% (1/1) |
| tax_mismatch | arithmetic | 8 | 100.0% (8/8) | 100.0% (8/8) | 61.5% (8/13) |
| total_mismatch | arithmetic | 4 | 100.0% (4/4) | 100.0% (4/4) | 100.0% (4/4) |
| unknown_vendor | reference | 5 | 100.0% (5/5) | 100.0% (5/5) | 100.0% (5/5) |

| Invoices | accept | flag | review |
|---|---|---|---|
| erroneous | 0 | 57 | 1 |
| correct_plain | 29 | 1 | 0 |
| correct_tricky | 30 | 4 | 6 |

| Clarity | Pages | Errors flagged | Correct accepted | Line items exact |
|---|---|---|---|---|
| clean | 40 | 95.2% (20/21) | 94.7% (18/19) | 100.0% (40/40) |
| typical | 40 | 100.0% (17/17) | 82.6% (19/23) | 97.5% (39/40) |
| muddled | 48 | 100.0% (20/20) | 78.6% (22/28) | 89.6% (43/48) |

Flag precision at a 5% error rate: 42.0% (flag rate 98.3% on erroneous, 7.1% on correct). Unconfirmed fields: {'vendor_name': 5, 'subtotal_cents': 6, 'due_date': 1, 'vendor_tax_id': 1}. Unreadable pages: 1. Median 6.38 s/page.

## Held-out templates (unseen layouts, 328 pages)

| Error detail | Reason | Injected | Recall (check names it) | Caught (not accepted) | Precision (when the check names it) |
|---|---|---|---|---|---|
| due_before_issue | date_logic | 7 | 100.0% (7/7) | 100.0% (7/7) | 100.0% (7/7) |
| duplicate_invoice_number | reference | 10 | 80.0% (8/10) | 100.0% (10/10) | 100.0% (8/8) |
| impossible_date | date_logic | 8 | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) |
| issue_in_future | date_logic | 11 | 90.9% (10/11) | 100.0% (11/11) | 100.0% (10/10) |
| line_amount_mismatch | arithmetic | 9 | 88.9% (8/9) | 100.0% (9/9) | 66.7% (8/12) |
| line_sum_mismatch | arithmetic | 8 | 87.5% (7/8) | 100.0% (8/8) | 53.8% (7/13) |
| malformed_tax_id | reference | 14 | 100.0% (14/14) | 100.0% (14/14) | 100.0% (14/14) |
| missing_invoice_number | missing_field | 7 | 100.0% (7/7) | 100.0% (7/7) | 100.0% (7/7) |
| missing_total | missing_field | 11 | 100.0% (11/11) | 100.0% (11/11) | 78.6% (11/14) |
| missing_vendor | missing_field | 16 | 43.8% (7/16) | 100.0% (16/16) | 100.0% (7/7) |
| tax_mismatch | arithmetic | 5 | 100.0% (5/5) | 100.0% (5/5) | 26.3% (5/19) |
| total_mismatch | arithmetic | 6 | 100.0% (6/6) | 100.0% (6/6) | 50.0% (6/12) |
| unknown_vendor | reference | 9 | 100.0% (9/9) | 100.0% (9/9) | 52.9% (9/17) |

| Invoices | accept | flag | review |
|---|---|---|---|
| erroneous | 0 | 116 | 5 |
| correct_plain | 97 | 4 | 8 |
| correct_tricky | 81 | 11 | 6 |

| Clarity | Pages | Errors flagged | Correct accepted | Line items exact |
|---|---|---|---|---|
| clean | 123 | 97.9% (46/47) | 93.4% (71/76) | 99.2% (122/123) |
| typical | 123 | 100.0% (42/42) | 97.5% (79/81) | 100.0% (123/123) |
| muddled | 82 | 87.5% (28/32) | 56.0% (28/50) | 67.1% (55/82) |

Flag precision at a 5% error rate: 41.0% (flag rate 95.9% on erroneous, 7.2% on correct). Unconfirmed fields: {'subtotal_cents': 9, 'vendor_name': 4, 'issue_date': 2, 'due_date': 2, 'invoice_number': 2}. Unreadable pages: 13. Median 5.8 s/page.

## Changes made while iterating on dev

Each change is tested in `tests/test_reconcile.py` / `tests/test_verdict.py`, with the reason in its commit:

- **Quantity as an integer:** asked for text, the model left a printed 1 empty.
- **Amounts as numbers:** asked to copy text, the model returned no amounts at all on pages that print them without a currency sign.
- **A tax's category comes from its label:** asked for it, the model marked ordinary taxes as reduced.
- **A total OCR cannot find counts as not printed:** on pages with no total, the model sums one up.
- **A check resting on a value OCR did not confirm sends the page to review instead of flagging it.**
- **Label check fixes:** a value's own line first; only near, bare labels beside or directly above it; a label alone is no invoice number.

On the dev sample, these took correct invoices accepted from 3 of 14 (the first 27-page sample) to 69 of 76 (the 134-page sample). The final dev run accepted no erroneous invoice; one intermediate run accepted two, caused by a label read as an invoice number, and that was fixed.

## Property tests

`tests/test_check_properties.py` (Hypothesis) covers every deterministic check:

- Consistent invoices pass.
- Breaking one relation fails exactly that check.
- Tax rounding is symmetric for credit notes and within half a cent.
- Every printed money and date format reads back.

It found one real edge case: an invoice-number prefix ending in the letter O reads as a 0 (documented in `normalize_invoice_number`; no generated vendor uses one).
