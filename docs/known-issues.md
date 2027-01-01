# Known issues

What is still wrong or missing, most important first.

## Accuracy

- **An amount outside the fixed fields is noticed, not understood.** A deposit already paid or an earlier balance sends the invoice to review with the amount shown ([ADR 0020](decisions/0020-unused-amounts-go-to-review.md)). The reviewer must work out what it means, and can approve only the total as read.
- **The model misreads tax marks.** It sometimes takes a line marked exempt or reduced rate for another kind, and OCR doesn't check the marks. When one simple misreading explains the tax, the invoice goes to review instead of being flagged ([ADR 0018](decisions/0018-misread-tax-marks-go-to-review.md)). Several misread marks, or a misread amount, still cause false alarms ([precision](../evidence/precision-at-5.md)).
- **A lookalike vendor name split over two lines could pass.** A vendor name must match a whole printed line. If a longer name wraps so that its first line is exactly a known vendor, that line still matches.
- **A missing vendor is sometimes reported as an unknown one,** because the model reads a logo or web address as the name. The invoice is still flagged, with the wrong reason ([checks](../evidence/checks-v1.md)).
- **Every price change in a recurring charge is flagged,** including a real increase. A reviewer can't yet mark the new price as normal.
- **Only "Net 30"-style payment terms are compared with the due date.** Other wording, such as "Due on receipt", is not checked.
- **A reviewer can't add a line the model missed, or remove one it made up.** They can correct the lines that were read, but not tax, shipping or discount amounts.

## Thresholds that are starting assumptions

These values were chosen as reasonable starting points, not worked out from data. Real use should tune them on its own invoices.

| Value | What it decides | Where it is set |
|---|---|---|
| 45 days | How far back to look for a possible double bill | `DOUBLE_BILLING_DAYS` in `checks.py` |
| 0.85 | How closely a misread vendor name must match a known one, also printed on the page, before the app corrects it | `VENDOR_SIMILARITY` in `recovery.py` |
| $1,000 | The largest invoice allowed in the clean list | `config/limits.json` |
| $10,000 | Where the large-payment approval starts | `config/limits.json` |

## Testing the reviewer

- **Planted invoices test whether an invoice is opened, not whether a misreading is spotted.** Opening one shows its failed check.
- **Planted invoices can be told apart** by their place in the list and their file names.
- **No person's catch rate has been measured yet** ([clean list](../evidence/batch-lane-v1.md)).

## Before any real use

- **One test fails on Linux.** Without the Georgia font, one of the four pilot designs is drawn in another font, and OCR misses its total ([development](development.md)).
- **Approving must not call a payment system yet.** It only writes a status, so an interrupted approval can safely be finished by writing it again. A real payment would need a fixed ID per invoice first ([ADR 0022](decisions/0022-no-invoice-is-lost.md)).
- **Losing power or the disk was not tested.** Killing the process at any write loses nothing, but nothing backs up the working folder.
- **Only PNG pages are read.** PDFs, JPGs and files in subfolders are listed as not read, and someone has to convert or move them.
- **A reviewer can list a new vendor and then approve its invoice.** Each change is recorded, but no second person approves it ([ADR 0021](decisions/0021-vendor-settings-in-the-app.md)).
- **No login and one reviewer.** Other containers on the same Docker network could reach the review API.
- **Reviewer decisions don't reach the ledger.** A held invoice can still be the baseline for a recurring charge.
- **Developer tools have security advisories.** `npm audit` reports critical ones in `cross-spawn`, which comes in through `promptfoo`. It is used only to run evals, not by the application.
- **The Python package doesn't build as a wheel:** one template is added twice. Running from the source folder works.
