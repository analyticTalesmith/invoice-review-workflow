# Evidence: duplicates, double billing and recurring charges (milestone 4)

**Date:** 2026-12-14. **Corpus:** history corpus, `invoice-generator-v1.3`, seed 410: 323 invoices issued over 2026, all clarity tiers and scan levels ([ADR 0010](../docs/decisions/0010-ledger-and-history-checks.md)).

**Pipeline, end to end, in arrival order:**

1. The page file's SHA-256 is looked up in the SQLite ledger; a file seen before is skipped.
2. RapidOCR + `qwen3-vl:4b-instruct` read the page.
3. The checks run against the ledger rows of every earlier page, and `verdict.decide` gives a verdict.
4. The page's values *as read* go into the ledger.

The ledger holds readings, not truth, so a misread earlier page affects later ones. Run: `spikes/history-eval/run.py <corpus> <out>`.

**Method:** the rules were built against the corpus truth. The generator's acceptance test replays the corpus against a ledger of earlier truth: each invoice fails exactly its injected history check, and no recurring charge or repeat order trips one. The reading run then covered every page once.

Two fixes followed that run, so both results are reported:

- **As run:** [`history-v1/results-as-run.json`](history-v1/results-as-run.json).
- **After the fixes:** [`history-v1/results-fixed.json`](history-v1/results-fixed.json), rescored from the cached readings with no page read again.

## Headline (after the fixes)

- **No history error was accepted:** of 78 injected history errors, 76 were flagged and 2 went to review. All 15 copies of the same file were skipped before reading; no other page was skipped.
- **No false alarms from the history checks:** 0 of 56 legitimate recurring charges, 0 of 24 repeat orders and 0 of 150 other correct invoices drew a history flag.
- **Every duplicate copy was named,** with the right earlier invoice (30 of 30). This is the brief's must-never-miss case: paying one invoice twice.
- **Double billing:** 28 of 30 named; the other 2 were flagged for arithmetic or sent to review.
- **Where it fails:** each remaining miss traces to a misread of the page or of the earlier invoice it should match, not to check logic.
- **Reading time:** 308 pages read, median 5.6 s/page.

| History detail | Reason | Injected | Named (recall) | Not accepted | Right earlier invoice | Precision when named |
|---|---|---|---|---|---|---|
| duplicate_copy | duplicate_copy | 30 | 100.0% (30/30) | 100.0% (30/30) | 100.0% (30/30) | 100.0% (30/30) |
| double_billing | double_billing | 30 | 93.3% (28/30) | 100.0% (30/30) | 93.3% (28/30) | 100.0% (28/28) |
| recurring_two_in_period | recurring_anomaly | 6 | 100.0% (6/6) | 100.0% (6/6) | 100.0% (6/6) | 100.0% (6/6) |
| recurring_amount_change | recurring_anomaly | 6 | 83.3% (5/6) | 100.0% (6/6) | 66.7% (4/6) | 100.0% (5/5) |
| recurring_extra_line | recurring_anomaly | 6 | 100.0% (6/6) | 100.0% (6/6) | 100.0% (6/6) | 100.0% (6/6) |

| Case | accept | flag | review | skip |
|---|---|---|---|---|
| correct | 69 | 1 | 5 | 0 |
| tricky_correct | 61 | 9 | 5 | 0 |
| recurring (legitimate) | 53 | 2 | 1 | 0 |
| repeat_order | 20 | 1 | 3 | 0 |
| history error | 0 | 76 | 2 | 0 |
| same_file | 0 | 0 | 0 | 15 |

| Split | History errors named | Not accepted | History false alarms |
|---|---|---|---|
| dev | 94.3% (33/35) | 100.0% (35/35) | 0.0% (0/136) |
| test | 100.0% (12/12) | 100.0% (12/12) | 0.0% (0/26) |
| heldout_template | 96.8% (30/31) | 100.0% (31/31) | 0.0% (0/83) |

The 13 flags and 14 reviews on pages with no history case come from the milestone 3 checks on misread pages, or from unconfirmed fields, not from history checks. The failures named on them: 11 tax mismatches, 3 line-sum, 2 line-amount, 1 total and 1 tax ID. The milestone 3 evidence covers those.

## The two fixes after the reading run

| As run | Cause | Fix |
|---|---|---|
| 1 double bill **accepted** (inv-000318) | The original's issue date was misread (October read as April), so the 45-day window on printed issue dates missed the pair | A row also keeps the page's arrival date, which is known and never misread; double billing matches within 45 days of issue *or* of arrival |
| 1 duplicate copy and 1 amount change sent to review unnamed (inv-000021, inv-000190) | An unreadable tax line made the page "unreadable", and the history checks did not run on it | History checks also run on a page whose arithmetic cannot run, using its key fields and the line amounts that were read |

- **As run, the headline was:**
  - 1 history error accepted;
  - double billing named 26/30, duplicate copy 29/30, amount change 4/6;
  - history false alarms 0.
- **Neither fix adds a false alarm:** none on the reading run, and none in either corpus's ground-truth replay.
- A third fix came before the run's results were read: two unread totals no longer count as the same bill. A test caught it; rescoring changed no verdict.
- **Side effect on milestone 3:** rescoring its report run from cache, two reused-invoice-number pages move from review to a correct flag (inv-000401, inv-000732). Errors flagged rise from 173 to 175 of 179, and flag precision at 5% from 41.3% to 41.6%. Nothing else changes. The [milestone 3 evidence](checks-v1.md) stays as it was run.

## Remaining misses (each one not accepted)

- **inv-000207, double bill:** a line on the double bill was misread, so its line amounts differ from the original's. Flagged for arithmetic instead.
- **inv-000299, double bill:** this page's issue date was read with day and month swapped (07-11 for 11-07) and OCR did not confirm it. A double-billing match that rests on an unconfirmed date goes to review.
- **inv-000102, amount change:** the series' first charge was read with a wrong vendor name ("Bellridge" for "Pellridge"), so there was no baseline; the page went to review.
- **inv-000321, amount change:** named, but compared with an older baseline, because the month before was itself not accepted. This is by design (ADR 0010).

## What this shows, and what it does not

- The history rules hold on readings, not only on truth. Comparing line *amounts*, not descriptions, kept copies matching across scan qualities.
- A recurring vendor list and an accepted-only baseline kept subscription false alarms at zero on this corpus.
- **Not shown:**
  - Legitimate price changes in a series: every change is flagged by design.
  - Recurring vendors not on the vendor list.
  - More than one recurring series per vendor.
  - A real AP volume: 56 legitimate recurring charges is small, so a 0% false-alarm rate here bounds the true rate below about 5.4% at 95% confidence (rule of three), not at zero.
