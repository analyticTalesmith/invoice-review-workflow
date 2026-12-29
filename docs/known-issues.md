# Known issues

What is still wrong or missing, most important first.

## Accuracy

- **One tax check causes most false alarms.** On some correct invoices, both readers agree on every amount and the tax check still fails. The likely cause is a difference in rounding between the check and the generator, but that hasn't been confirmed ([precision](../evidence/precision-at-5.md)).
- **A shortened vendor name can pass.** The first comparison accepts a vendor name found anywhere in a printed line, so a lookalike with a longer name could be taken for the known vendor. The re-reading step already requires the whole line to match.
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
