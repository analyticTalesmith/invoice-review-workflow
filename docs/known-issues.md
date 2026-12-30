# Known issues

What is still wrong or missing, most important first.

## Accuracy

- **The model misreads tax marks.** It sometimes takes a line marked exempt or reduced rate for another kind, and OCR doesn't check the marks. When one simple misreading explains the tax, the invoice goes to review instead of being flagged ([ADR 0018](decisions/0018-misread-tax-marks-go-to-review.md)). Several misread marks, or a misread amount, still cause false alarms ([precision](../evidence/precision-at-5.md)).
- **A lookalike vendor name split over two lines could pass.** A vendor name must match a whole printed line. If a longer name wraps so that its first line is exactly a known vendor, that line still matches.
- **A missing vendor is sometimes reported as an unknown one,** because the model reads a logo or web address as the name. The invoice is still flagged, with the wrong reason ([checks](../evidence/checks-v1.md)).
- **Every price change in a recurring charge is flagged,** including a real increase. A reviewer can't yet mark the new price as normal.

## Testing the reviewer

- **Planted invoices test whether an invoice is opened, not whether a misreading is spotted.** Opening one shows its failed check.
- **Planted invoices can be told apart** by their place in the list and their file names.
- **No person's catch rate has been measured yet** ([clean list](../evidence/batch-lane-v1.md)).

## Before any real use

- **No login and one reviewer.** Other containers on the same Docker network could reach the review API.
- **Reviewer decisions don't reach the ledger.** A held invoice can still be the baseline for a recurring charge.
- **Developer tools have security advisories.** `npm audit` reports critical ones in `cross-spawn`, which comes in through `promptfoo`. It is used only to run evals, not by the application.
- **The Python package doesn't build as a wheel:** one template is added twice. Running from the source folder works.
