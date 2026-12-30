# ADR 0018: A tax that fits a misread mark goes to review, not flag

- **State:** accepted (Jon, 2026-12-30)
- **Date:** 2026-12-29
- **Applies to:** the verdict, recovery's step rules, the review screen
- **Related:** [ADR 0014](0014-bounded-recovery-by-fixed-rules.md), [ADR 0015](0015-return-to-vendor.md) (its reason for leaving tax out, a rounding difference, was wrong)

## Context

Most false flags were `tax_mismatch` on correct invoices. The notes blamed rounding. The generator and the check share one rounding function and never disagree on a correct invoice. In the cached first readings, 13 of the 17 correct pages that failed the tax check (14 report, 3 dev) had a tax mark misread (exempt, reduced rate or taxed), some along with an amount. The other 4 had misread amounts. OCR confirms amounts but not marks, so "both readers agree" was only true of the amounts.

## Decision

1. **When the tax is the only arithmetic that fails,** try the simple misreadings: one line belongs to another category, or every line of one category does. If every tax then comes out exactly right, the failure becomes `tax_category_unclear`.
2. **Alone, it means review, never accept.** With any other failure, such as an unknown vendor, the invoice is still flagged.
3. **The reviewer is told both explanations:** a misread mark, or a vendor who taxed the wrong line. The screen shows the category read for each line.

## Alternatives considered

- **Accept when a misread mark explains the tax:** fewer invoices for a person, but a vendor that taxes an exempt line would be paid.
- **Try every mix of categories:** on a long invoice, some mix fits almost any wrong tax.
- **Have OCR confirm the marks:** the real cure. OCR often misses one-letter marks, so it needs its own evaluation.

## Consequences

- Fewer correct invoices are called wrong; the same number still reach a person.
- A vendor that really taxed an exempt line is now "needs a look" instead of "flagged".
- **Revisit:** if OCR can confirm the marks, or if reviewers wave these through.
