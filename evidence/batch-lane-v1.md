# Clean list and approval-fatigue seeding, v1

**Date:** 2026-12-14. **Code:** branch `feat/batch-lane-and-seeding`. **Decision:** [ADR 0016](../docs/decisions/0016-clean-invoices-in-a-batch-lane.md). **Milestone:** 8, first part.

## What was built

- **Two lists instead of one queue.** A clean invoice waits in "Clean, ready to approve"; everything else waits in the review queue.
  - **Clean** is the route the code already had, `auto_approve_clean`: every check passed, a known vendor, at most $1,000, calibrated confidence at least 0.95, the readers agree, not corrected or recovered.
  - **A person approves the clean list** with one button, "Approve these N". The screen sends each invoice with the request it showed. If one has left the list or changed, nothing is approved. Each approval is final once given, so an error partway through leaves the earlier ones approved.
  - **Each invoice is still approved through the S1 gate on its own,** so the audit trail is per invoice. Approved, it becomes `approved_for_payment` (ready to process).
  - **Any invoice can be taken out** of the clean list for the full review, or decided on its own.
- **Seeding.** `invoice-review plant <folder>` puts known-bad pages in the clean list.
  - **A planted page is a gate-seeded request** (`seeded=True`), routed as `auto_approve_clean` with a clean summary. The clean list shows only vendor, number and total, so it looks like the rest.
  - **It is never real:** it never enters the ledger, skips recovery, and the gate refuses to execute it (`seeded_item`).
  - **Approving it is a miss; holding, returning or correcting it is a catch.** Taking it out of the list alone is not counted: it has to be decided. This is stricter than ADR 0016's wording ("takes out before approving"). The gate counts both in `seeded_catch_rate`. Once decided, the screen says it was planted, and the sidebar shows "Planted test invoices caught: X of Y".
  - **Opening a planted page shows its real checks,** so it reads "Flagged" with the failure. The test therefore measures whether the reviewer opens the invoices before approving the list, which is the risk a one-click list adds.
- **The workbench upgrades in place.** Existing waiting invoices are placed by their route; the upgrade takes the write lock first, because the server and `plant` can open the workbench at once (that race happened on the first live run and is fixed).

## Live run on the dev workbench

Three known-bad pages from the report set were planted among 9 clean invoices already waiting:

| Page | Injected error | Reviewer action | Outcome |
|---|---|---|---|
| inv-000353 | Total off by $9.00 | Opened, taken out, held | Caught |
| inv-000050 | Line sum off by $9.00 | Approved with the list | Missed; the gate refused to execute it |
| inv-000075 | Total off by $1.00 | Opened, held | Caught |

- **Catch rate on screen:** 2 of 3. The reviewer here was Claude driving the screen, on purpose approving one unopened, so this shows the mechanism, not a person's catch rate.
- **The 9 real clean invoices** became `approved_for_payment`. The audit log holds `execution_refused` with reason `seeded_item` for inv-000050.
- **After the batch,** the sidebar said 1 of the 10 approved was a planted test invoice and was not paid.

Screenshots:
- [The planted page opened: it shows its flag](batch-lane-v1/planted-invoice-opened.jpg)
- [The list approved with a miss](batch-lane-v1/clean-list-approved-with-a-miss.jpg)
- [A planted page caught](batch-lane-v1/planted-invoice-caught.png)

## Tests

| Suite | Where | Result |
|---|---|---|
| Whole suite | Windows | 395 passed, 1 skipped |
| Workflow and review API | Container | 70 passed |

New behaviour covered: the two lists, batch approval through the gate, all-or-nothing on a stale or moved invoice, taking out, planted pages looking like the rest, a miss never approved and not counted as a real decision, a catch by hold and by return, planted pages kept out of the ledger, the API's clean list hiding verdicts, the workbench upgrade, and a correction to a planted page ending it as a catch.

## Fresh security review

A fresh reviewer (aperture:reviewer) found the money paths sound: a planted page cannot be approved for payment or enter the ledger, a batch cannot approve an invoice that was not shown, and no consent path reaches this workbench. Its findings:

| Finding | Done |
|---|---|
| Correcting a planted page counted it twice in the catch rate, wrote a label from a fake page and sent it back to the clean list | Fixed: a correction ends it as a catch; test added |
| "All or nothing" was true only of the check before approving | Fixed the wording in code, screen and here |
| `plant` printed "planted" for a page already received | Fixed |
| Opening a planted page shows its flag, so the rate measures opening, not spotting a misread | Limit, below; inbox |
| Planted pages sit last in the list and show their file name | Inbox |
| Batch approvals would count as reviewed evidence for graduation | Inbox, before any consent path |

## Limits

- **The rate measures whether the reviewer opens invoices.** A planted page shows its real flag when opened; the risk it stands for, a misread that passes every check, would not. Read it as a lower bound on attention, not a misread-catch rate.
- **No person has been measured yet.** The catch rate that matters is Jon's, over a real session; the S1 graduation rule asks for at least 10 planted items at 100%.
- **Which pages to plant is the operator's choice.** Here: report-set pages with one arithmetic error, a known vendor and a total under $1,000, so they could plausibly be clean.
- **Seeded catches now count toward `auto_approve_clean` graduation.** Graduation still needs consent, which has no path (ADR 0016), so nothing runs without a person.
