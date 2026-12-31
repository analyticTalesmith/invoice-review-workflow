# ADR 0020: An amount the reading does not use goes to review

- **State:** accepted (Jon, 2026-12-31)
- **Date:** 2026-12-31
- **Applies to:** the verdict, the clean list, the review screen
- **Related:** [ADR 0010](0010-ledger-and-history-checks.md) (a doubt is review, not a flag), [ADR 0016](0016-clean-invoices-in-a-batch-lane.md), [trial](../../evidence/other-amounts-v1.md)

## Context

The reader fills a fixed set of fields with one total. In a trial, 10 of 40 invoices with a deposit already paid or an earlier balance passed every check, and the reviewer was not told that the amount due differed from the total. Paying the total on a deposit invoice pays the deposit twice.

## Decision

1. **Compare the amounts OCR reads with the amounts in the reading.** Any non-zero amount in neither the line items nor the totals is unused. The prompt and the fields stay as they are.
2. **An unused amount means review, never a flag.** It may be harmless, so it is a doubt, not an error. It keeps the invoice off the clean list and never softens a flag.
3. **The reviewer sees each amount with the words on its row,** and the approve button names the sum it would approve.
4. **An amount the two readers disagree on is left out,** since the screen already shows it.

## Alternatives considered

- **Ask the model for every labelled amount:** found all 48 with their labels, but moved some ordinary readings, so it needs a full re-evaluation. It could later be asked only on pages this check raises.
- **Free-form fields instead of fixed ones:** the checks work because the code knows what each number means. The model would be deciding that instead.
- **Fields for previous balance, deposit and so on:** covers only the wordings we think of.

## Consequences

- All 10 silent passes in the trial now go to a person.
- 3 more of 277 correct invoices need a look (253 pass, was 256). Those 3 were not traced. On the two dev pages it raised, OCR had misread an amount on a heavy scan.
- **Not solved:** the system still doesn't know what an unused amount means. An unused amount equal to one already in the reading isn't noticed, nor is one OCR misses.
- **Revisit:** if reviewers wave these through, or real invoices show which labels matter.
