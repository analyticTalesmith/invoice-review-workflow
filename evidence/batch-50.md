# The 50-invoice batch (milestone 8)

**Date:** 2026-12-14. **Code:** branch `feat/milestone-8-evidence`. **Selection:** `spikes/batch-50/select.py`, seed 50.

**Two runs of the same 50 pages,** each on a fresh workbench separate from the dev one:
- **Run 1** (`./.workbench-batch50`) found the bug below, with another program holding the GPU.
- **Run 2** (`./.workbench-batch50-v2`) ran after the fix, on a free GPU. Run 2 is the recorded batch.

## What went in

- **50 report-set pages:** 47 correct and 3 erroneous (6%, near the 5% a real inbox might see), drawn from the test and held-out-template splits. Clarity: 19 clean, 19 typical, 12 muddled.
- **Errors that need an earlier invoice were left out** (reused numbers, copies, double billing), because their originals would not be in the batch.
- **Arrival order:** the generator's received dates, as the mailroom would record them.
- **One command:** `invoice-review intake /data/incoming`, in the container, with the readers live: RapidOCR and `qwen3-vl:4b-instruct` in Ollama.

## Result

| | Invoices |
|---|---|
| Erroneous pages flagged by the right check | **3 of 3**: `due_before_issue`, `line_sum_mismatch`, `impossible_date` |
| Correct pages flagged (false alarms) | 3 of 47, all `tax_mismatch` (the same pages in both runs) |
| Correct pages accepted | 44 of 47 |
| Pages stuck or failed | 0 |
| Time | **6 min 2 s for 50 pages** (7.2 s a page, run 2, free GPU). Run 1 took 70 min while another program held the GPU. |

### Where they waited

| | Run 1, before the fix | Run 2, after the fix |
|---|---|---|
| Clean list (approve as a batch) | 12 | **19** |
| Review queue | 38 | **31**: 6 flagged and 25 accepted invoices over $1,000 |

## Found: capitalised vendor names never reached the clean list

- **What happened:** 13 accepted invoices print the vendor name in capitals, such as "QUILLMORE OFFICE GOODS". The `unknown_vendor` check matched the vendor list without case and passed them. Routing compared names exactly and called those vendors unknown, so these invoices went to the full review although every check passed.
- **Fixed:** check and routing now share one match, `is_known_vendor`, with a test.
- **Confirmed twice:** replaying run 1's stored decisions through the fixed routing moved 7 of the 13 to the clean list; run 2 put the same 19 there. The other 6 are over $1,000.
- **Not a safety failure:** the bug sent invoices to more review, not less.

## What this says about the design

- **The $1,000 limit decides most of the routing.** 25 of 44 accepted invoices go to the full review only for their size. The limit is a project setting (`auto_approve_limit_cents`); where it sits is Jon's call.
- **The false alarms are the known tax-rule issue** (evidence/precision-at-5.md). With it fixed, this batch would have flagged only the 3 real errors.

## For the video

The workbench is kept. To show it on the screen:

```powershell
$env:WORKBENCH = "./.workbench-batch50-v2"; docker compose up -d review-api
```

Then open the review screen (`npm run dev` in `ui`): 6 flagged and 25 large invoices in the review queue, and 19 in the clean list. Nothing has been decided, so the video can start from the beginning.
