# ADR 0011: Reader disagreement as a named reason, and field confidence calibrated on status

- **State:** accepted
- **Date:** 2026-12-14
- **Applies to:** `reconcile`, `confidence`, `verdict.decide`, milestone 5
- **Related:** [ADR 0008](0008-ocr-engine-bakeoff.md), [ADR 0009](0009-local-vision-model.md) (the two readers), series ADR 0010 (tier 2 auto-approval needs proven precision)

## Context

Milestone 5 asks for two-reader disagreement, calibration and a clarity × scan heatmap. The vision model says what each key field is; OCR confirms those characters are printed, next to the right label (`reconcile`). A field OCR cannot confirm already sends the invoice to review. Two things are missing:

- **A named disagreement:** the brief's reason "readers disagree on total".
- **A confidence the later auto-approval tier can trust:** Series ADR 0010 makes auto-approval opt-in, and only after its precision is proven.

On the 134 cached dev pages (938 key-field readings), a field OCR confirmed was right 920 of 921 times. An unconfirmed field was right 2 of 10 times, and an absent one 7 of 7 times. OCR's line confidence was 0.93 or more on every line, right or wrong, so it does not separate them.

## Decision

1. **Disagreement:** when OCR does not find the vision model's amount, but reads a different amount labelled for that field (subtotal or total), the reading is `unconfirmed` with reason "readers disagree" and OCR's value. A disputed total is printed, so it goes to review, not to the missing-total check.
2. **Field confidence** is the dev-set rate of correct readings for the field's status (confirmed, unconfirmed or absent), with add-one smoothing. It is fitted by `confidence.fit_rates` on dev pages only, and stored as constants with the counts they came from.
3. **Invoice confidence** is the product of its seven key-field confidences: the chance that every key field is right, treating fields as independent.
4. **Measurement:** reliability and expected calibration error on the test split plus held-out templates, from the cached milestone 3 readings, with no new reads. The heatmap shows key-field accuracy and verdict outcomes by clarity × scan on the same pages.

## Alternatives considered

- **OCR line confidence as the score:** free, but it does not separate right from wrong here (see Context).
- **Logistic regression or isotonic fit:** finer, but it needs a dependency and more data than 10 unconfirmed dev fields; groups by status are as fine as the data supports.
- **A second vision model as the second reader:** a 2× slowdown, and ADR 0009 found the 8B spills off the GPU. OCR is already the independent reader.
- **Disagreement on dates and identifiers too:** OCR would need its own field locator for every format. Deferred until a measured case needs it.

## Consequences

- The confidence is only as fine as three groups. It ranks invoices with any unconfirmed field far below fully confirmed ones, which is what the verdict already does; its value is a calibrated number for an auto-approval threshold.
- Fitting on 10 unconfirmed dev fields leaves that group's rate uncertain. The report-set reliability shows how far it moves.
- The independence assumption overstates confidence when fields fail together (a skewed scan). Invoice-level reliability on the report set measures that.

## Revisit when

- Auto-approval (tier 2) needs a threshold finer than the three groups allow.
- A reader change (the milestone 7 re-read, a fine-tuned model from project 06) shifts the rates: refit on dev.

## Notes

**2026-12-31.** Confidence no longer gates anything: every accepted invoice has the same score, so a threshold could not act ([ADR 0019](0019-confidence-is-shown-not-a-gate.md)). It is still shown to the reviewer.
