# Flag precision at a realistic 5% error rate (milestone 8)

**Date:** 2026-12-14. **Corpus:** the milestone 3 report set (456 pages: 128 seen layouts, 328 held-out layouts; 179 erroneous, 277 correct). **Inputs:** the per-page verdicts in [checks-v1](checks-v1.md), with the "after" verdict from [recovery-v1](recovery-v1.md) on the 85 pages recovery re-ran. **Run:** `spikes/precision-at-5/run.py` → [results.json](precision-at-5/results.json).

## Method

The report set is 39% erroneous; a real inbox is nearer 5%. How often an erroneous invoice, or a correct one, gets each verdict does not depend on that mix, so each figure below applies those per-class rates at 5% errors. The 95% intervals come from 2,000 bootstrap resamples of the pages.

## Headline (whole report set, at 5% errors)

| | Before recovery (milestone 3) | After recovery (now) |
|---|---|---|
| Flag precision: flagged invoices that really have an error | 41.3% | **50.2%** (95% interval 39–66%) |
| Sent to a person (flag or review) that really have an error | 26.7% | **41.0%** (32–53%) |
| Erroneous invoices accepted | 0 of 179 | **0 of 179** |
| Correct invoices flagged | 7.2% | 5.1% |
| Correct invoices sent to a person | 14.4% | 7.6% |

Per 1,000 invoices at 5% errors, now: **122 go to the review queue, about 50 of them with real errors**, and 48 correct invoices are flagged. The other 878 are accepted; ADR 0016 sends the clean ones among them to the clean list.

**The clean list stays clean:** no erroneous invoice was accepted. With 0 of 179, the 95% upper bound on how often an error is accepted is about 1.7% (rule of three), which at 5% errors is at most about 1 erroneous invoice per 1,000 accepted. Accepted is a superset of the clean list, which also needs a known vendor, a total of $1,000 or less and high confidence.

## By layout

| At 5% errors, after recovery | Pages | Flag precision | Sent to a person, real errors |
|---|---|---|---|
| Seen layouts (test) | 128 | 42.0% (27–77%) | 31.5% |
| Unseen layouts (held out) | 328 | 53.7% (40–73%) | 45.6% |

Recovery helped the held-out layouts more, because more of their doubts were misreadings it could fix. On seen layouts, flag precision did not move: none of their false flags were fixable by re-reading.

## What limits it

- **Half of flags are still false alarms at 5% errors.** Most of the false flags left are `tax_mismatch` where both readers agree, so re-reading cannot fix them (recovery-v1). The cause, our tax rule against the generator's rounding, is in the inbox. Fixing it is the largest single gain left.
- **The intervals are wide.** There are 277 correct pages, and a handful of false flags moves precision by several points.
- **This is synthetic data.** The FATURA check (milestone 8) is the outside view.
