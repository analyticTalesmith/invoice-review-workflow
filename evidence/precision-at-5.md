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

## Update, 2026-12-29: misread tax marks and vendor names

**What changed:** a tax that fits one simple misread mark goes to review, not flag ([ADR 0018](../docs/decisions/0018-misread-tax-marks-go-to-review.md)), and a vendor name must match a whole printed line. Same 456 pages and cached readings. The "before" column was rerun with the old code and matched the published recovery verdicts exactly.

| At 5% errors, after recovery | Before | After |
|---|---|---|
| Flag precision | 50.4% | **61.2%** (48–79%) |
| Correct invoices flagged | 14 of 277 | **9 of 277** |
| Correct invoices sent to a person | 21 of 277 | 21 of 277 |
| Erroneous invoices accepted | 0 of 179 | **0 of 179** |
| False flags per 1,000 invoices | 48 | 31 |

- **Six pages changed.** Five correct ones went from flag to review. One with no printed vendor went from flag to review: it had been flagged for the wrong reason (`unknown_vendor`).
- **The queue is no shorter.** The gain is that fewer correct invoices are called wrong, and the reviewer is told what to check.
- **Not a fully untouched test.** The rule was designed on dev pages and run on the report set once, but false flags on the report set prompted the work.
- **What is left:** 9 false flags. Six involve the tax check, with several marks or an amount misread; the other three are one each of `total_mismatch`, `missing_total` and `line_amount_mismatch`.
- **Data:** [checks](tax-vendor-fix/checks.json), [recovery](tax-vendor-fix/recovery.json), [precision](tax-vendor-fix/precision.json).

The sections below describe the 2026-12-14 run.

## By layout

| At 5% errors, after recovery | Pages | Flag precision | Sent to a person, real errors |
|---|---|---|---|
| Seen layouts (test) | 128 | 42.0% (27–77%) | 31.5% |
| Unseen layouts (held out) | 328 | 53.7% (40–73%) | 45.6% |

Recovery helped the held-out layouts more, because more of their doubts were misreadings it could fix. On seen layouts, flag precision did not move: none of their false flags were fixable by re-reading.

## What limits it

- **Half of flags are still false alarms at 5% errors.** Most of the false flags left are `tax_mismatch` where both readers agree, so re-reading cannot fix them (recovery-v1). The cause given here at the time, a rounding difference, was wrong: see the update above.
- **The intervals are wide.** There are 277 correct pages, and a handful of false flags moves precision by several points.
- **This is synthetic data.** The FATURA check (milestone 8) is the outside view.
