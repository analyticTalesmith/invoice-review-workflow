# Amounts the reader has no field for (trial)

**Date:** 2026-12-31. **Question (Jon):** does a fixed list of fields limit the system on invoices that also print a previous balance, new charges, a commission, gross and net? **Code:** `spikes/other-amounts/`. **Result per page:** [results.json](other-amounts-v1/results.json). Nothing in the app changed.

## Method

- **40 new pages,** 8 each of five kinds, drawn on Linux with a fixed seed: two account statements with an earlier balance, two agency invoices with a commission, one invoice with a deposit already paid. Every page's arithmetic is right.
- **40 ordinary pages:** the first 40 dev-split pages of generator v1 (all 16 dev designs).
- **Each page read twice** by `qwen3-vl:4b-instruct`: with today's prompt, and with one that also asks for every other labelled amount. Today's OCR cross-check and checks ran on both readings.
- **A second way to notice, "leftover":** no new question. It raises any non-zero amount OCR read that today's reading does not account for. Its false alarms were also counted on all 134 dev pages with a saved reading.

## What today's system does

| Kind | Accepted | What happens |
|---|---|---|
| Deposit already paid | 5 / 8 | The full invoice total is taken; the balance due is lower. **Paying it pays the deposit twice** |
| Statement, balance in a box | 5 / 8 | Only the new charges are taken; the earlier balance is never mentioned |
| Statement, balance in a list | 0 / 8 | The full amount due is taken, then flagged `total_mismatch`: safe, wrong reason |
| Commission in a list | 8 / 8 | Right: the commission is read as a discount |
| Commission, labelled "Net due" | 0 / 8 | The right total is read, then dropped and flagged `missing_total` |

**10 of 40 pages pass every check with no word that the amount due differs from the total.** A person still approves each one.

## Two ways to notice

| | Ask the model for more | Leftover amounts |
|---|---|---|
| Of the 10 silent passes, noticed | 10 | 10 |
| Extra amounts found, with the right label | 48 / 48 | finds amounts, not what they are |
| Ordinary pages raised, of 40 | 15 (1 once amounts already read are left out) | 1 |
| Ordinary dev pages raised, of 134 | not run | 2 |
| Key fields wrong on ordinary pages, of 280 (today: 5) | 5 | unchanged |
| Verdicts changed on ordinary pages, of 40 | 2, both correct invoices sent to review | none |
| Commission lists wrongly flagged, of 8 (today: 0) | 3 | 0 |

## What it means

- **The gap is real,** and worst where money was already paid.
- **Leftover is the better first step.** It caught the same silent passes, and it cannot make reading worse, because the prompt stays the same.
- **Asking the model works too,** and gives the label, which leftover lacks. But it moved some ordinary readings, so it would need a full re-evaluation. It could be asked only on pages where leftover raises something.
- **"Net due" is a separate bug:** a right total is thrown away. The likely cause is that the label rules read "due" as a due-date label; not confirmed with a test.

## Limits

- The 40 new pages are clean, drawn by us, and use 5 layouts. They show the gap exists, not how common it is on real invoices.
- 8 pages a kind: small numbers.
- Both leftover false alarms are heavy scans of one design (`muddled-04`).
- Leftover did not raise the commission pages, since the commission is already read as a discount there.

## After the fix, 2026-12-31

The leftover check and the "due" label fix are built ([ADR 0020](../docs/decisions/0020-unused-amounts-go-to-review.md)). Same saved readings, old code against new (`verdicts.py`, `checks-eval`, `recovery-eval`):

| | Before | After |
|---|---|---|
| Drawn pages that passed silently with another amount due | 10 / 40 | **0 / 40** |
| "Net due" pages passed (their total is right) | 0 / 8 | **8 / 8** |
| Correct invoices passed, report set after re-reading | 256 / 277 (92.4%) | **253 / 277 (91.3%)** |
| Invoices with an error accepted, report set | 0 / 179 | **0 / 179** |
| Correct invoices flagged, report set | 9 / 277 | 9 / 277 |

- **"Net due" cause, confirmed by tests:** a bare "due" always counted as a due-date label. "Total due" and "Payment due" had the same fault.
- **The drawn pages are the ones the check was designed on,** so 0 of 40 is not an independent result.
- The duplicate and batch figures were not rerun.
