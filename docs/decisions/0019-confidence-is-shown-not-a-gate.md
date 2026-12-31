# ADR 0019: Confidence is shown to the reviewer, not used as a gate

- **State:** accepted (Jon, 2026-12-31)
- **Date:** 2026-12-31
- **Applies to:** routing to the clean list (`workflow.payment_tool`)
- **Supersedes in part:** [ADR 0011](0011-reader-disagreement-and-calibrated-confidence.md) (confidence as an auto-approval threshold) and [ADR 0016](0016-clean-invoices-in-a-batch-lane.md) (the 0.95 in its definition of clean)

## Context

The clean list required a calibrated confidence of at least 0.95. That test could never fail. Confidence is the product of one rate per key field, and the rate depends only on whether OCR confirmed the field. An invoice is accepted only when all seven key fields are confirmed, so every accepted invoice scores 0.9978⁷ = 0.985. The threshold looked like a safeguard and was not one.

## Decision

1. **Remove the threshold.** An invoice is clean when every check passes, which includes OCR confirming all seven key fields; the vendor is known; the total is within the clean-list limit; the readers agree; and it was neither corrected nor recovered.
2. **Keep showing the confidence** on the review screen, where it does separate invoices with an unconfirmed field from the rest.

No invoice changes list.

## Alternatives considered

- **Make the score vary among accepted invoices:** it needs a signal that separates right from wrong when OCR agrees. OCR's own line confidence does not (ADR 0011), and on the dev pages only 1 of 921 confirmed fields was wrong, too few to fit anything finer.
- **Keep it as a second barrier:** it would only act if the accept rule changed, and until then it misleads a reader about what protects the list.

## Revisit when

- A signal is found that varies among accepted invoices, such as OCR checking line items or tax marks.
