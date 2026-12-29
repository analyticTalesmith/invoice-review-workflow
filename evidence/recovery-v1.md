# Evidence: bounded recovery by fixed rules (milestone 7)

**Date:** 2026-12-14. **Code:** branch `feat/recovery-agent`, after the security review fixes. **Decision:** [ADR 0014](../docs/decisions/0014-bounded-recovery-by-fixed-rules.md). **Corpus:** the milestone 3 report set (`invoice-generator-v1.2`, test and held-out-template splits, 456 pages). Each page's first reading comes from the milestone 3 cache, so the "before" verdicts are the ones in [checks-v1](checks-v1.md).

## What was built

Before an invoice reaches the reviewer, a recovery step tries to settle a doubtful reading itself. **Fixed rules** pick each step, and each tool runs at most once:

| Step | Tool | What it does |
|---|---|---|
| 1 | `vendor_lookup` | Adopts a known vendor only if OCR reads that vendor's name on the page (similarity ≥ 0.85, exactly one match). |
| 2 | `reread_field` | Runs OCR on the row each unconfirmed key field sits on, enlarged 2×. If no label is found, it reads the whole page. |
| 3 | `reread_amounts` | Takes a second reading of the amounts block by both readers, enlarged 2×. |

There are **at most 3 steps**, and every step is read-only.

**Which pages it may touch:**
- a "review" verdict;
- a "flag" whose failures are all arithmetic: line amount, line sum, tax or total.

History flags are never touched. That covers copies, double bills, duplicate numbers and recurring charges.

**When a page counts as resolved:**
- the checks must give "accept";
- OCR must confirm every key field;
- after a second reading, OCR must back it:
  - every amount it uses is printed in the re-read region, and every amount printed there is used;
  - the number of lines and their tax categories stay as first read;
  - a quantity may change only from unread to a number OCR prints;
  - every tax found at a rate stays a tax at that rate.

Otherwise the original reading and verdict stand, and the screen lists the steps tried.

**After a page is resolved:**
- It still waits for the reviewer: it routes to `approve_for_payment`, never `auto_approve_clean`.
- The recovery is recorded through the S1 gate as `recover_reading` (Tier 1).

## Tests

| Suite | Where | Result |
|---|---|---|
| Recovery and region reader (32 tests) | Windows | 32 passed |
| Everything on Windows, now including the workflow and API | `uv run python -m pytest -q` | 382 passed, 1 skipped |
| Workflow and API | `docker compose run --rm workflow-tests` | 57 passed |

ruff, pyright (strict) and `tsc --noEmit` are clean.

The new tests cover these behaviors:

- **Recovering pages:**
  - a misread vendor is recovered by lookup;
  - a total disagreement is settled by an enlarged re-read;
  - a second reading clears a tax misread.
- **Refusing to clear a page:**
  - a lookalike vendor is not adopted;
  - a second reading OCR cannot back is refused;
  - a real arithmetic error is not cleared;
  - a history flag is never touched.
- **Bending a second reading:** a real error stays flagged when the second reading bends any of these values to make the arithmetic pass:
  - a unit price;
  - a quantity;
  - a tax rate;
  - a tax category;
  - a dropped line;
  - an invented shipping charge;
  - a tax relabelled as shipping.
- **Vendor names:** a known name inside a longer printed name is not adopted.
- **Reading the page fairly:**
  - a printed rate such as 6.50% is not read as an amount;
  - freight that the first reading took for a tax can be read again as shipping;
  - an unread quantity is filled from the number OCR prints.
- **Limits:** recovery stops at three steps.
- **Mapping:** an enlarged crop's OCR boxes are mapped back to the page.
- **In the workflow:**
  - a recovered page still waits for the reviewer;
  - an unfixable page reaches the reviewer with the steps tried;
  - recovery does not rerun after a correction;
  - the reviewer sees the verdict from before recovery, in words, and each value it changed;
  - the audit record binds the adopted reading;
  - if the gate refuses to record a recovery, the page goes to the reviewer unrecovered.

## Measurement

```
uv run python spikes/recovery-eval/run.py .cache/v1-full .cache/checks .cache/recovery
```

`spikes/recovery-eval/run.py` runs `recover()` with the real RapidOCR 3.10.1 and `qwen3-vl:4b-instruct` on every eligible page and caches each region read. The page-by-page results are in [recovery-v1/results.json](recovery-v1/results.json) and [recovery-v1/run.log](recovery-v1/run.log).

| Eligible pages | Pages | Resolved by recovery |
|---|---|---|
| Correct, sent to review | 21 | **14** |
| Correct, falsely flagged for arithmetic | 18 | **5** |
| **Correct, total** | **39** | **19 (49%)** |
| Erroneous (a real error the checks caught, or a review) | 46 | **0** |

**Which tool settled each of the 19:**
- `reread_amounts`: 11;
- `reread_field`: 7;
- `vendor_lookup`: 1.

**Steps used, all 85 pages:**
- 1 step: 71 pages;
- 2 steps: 11;
- 3 steps: 3.

No page went past the limit.

**Time added:**
- median 45 s per eligible page; 20 s for the pages it resolved;
- 74 minutes for all 85 pages;
- the slowest page took 516 s, because the first vision call loaded the model.

### The 20 correct pages it did not resolve

| Why | Pages |
|---|---|
| A false `tax_mismatch` flag, alone or with another failure. The second reading agreed with OCR, but the checks still failed. | 11 |
| Other arithmetic flags, where the second reading still did not add up | 2 |
| Reviews where the second reading did not settle an amount, or OCR did not read every amount it used | 4 |
| Vendor not printed legibly enough for OCR to match a single known vendor | 2 |
| A date the enlarged re-read could not confirm | 1 |

When OCR and the vision model agree on the amounts and the tax check still fails, re-reading cannot help. The cause is either in the tax check or in how the generator rounds tax. This is in the inbox.

**Unresolved by clarity tier:** 15 of the 20 are muddled pages, against 12 of the 19 resolved.

## Live run

After the fixes, two report-set pages went through intake with the real readers and the rebuilt API:

- **inv-000772:** the first reading took freight ($16.85) for a third tax, so the page would have gone to review. The second reading of the amounts read it as shipping; OCR backed every value, and every check passed.
- **inv-000269:** the vision model read the vendor in capitals. The vendor lookup and an enlarged OCR re-read confirmed the known name.

Both resolved without a person, and both still wait for approval as `approve_for_payment`. Each recovery is recorded through the gate with the hash of the adopted reading.

The screen shows what each recovery did:
- the verdict the page had before recovery;
- a table of each value it changed, first read against re-read;
- the steps it took.

![A recovered page: freight read as a tax, read again as shipping](recovery-v1/recovered-freight-read-as-tax.jpg)

Looking at the screen led to two fixes:
- field names now read as words;
- a removed value shows as "none", not "not read".

The step text on this page predates the last wording change.

## Return to vendor ([ADR 0015](../docs/decisions/0015-return-to-vendor.md))

Recovery fixes our misreadings, never an error in the invoice itself. Jon's point: a real error is most likely wrong in the vendor's own system as well, so it should be corrected there before any payment. The reviewer now has a third outcome besides approve and hold.

**Return to vendor** needs a reason; the screen pre-fills it with the failed checks in words. Returning:
- rejects the payment request, so the invoice cannot be paid;
- records the return through the gate (`return_to_vendor`, Tier 1);
- marks the invoice as returned in the ledger;
- lists it under "Returned to vendor" with its reason.

The system sends nothing to the vendor.

**The vendor's corrected invoice** is linked to the one it replaces when it has the same number, or a number that starts with it. The reviewer sees "This replaces inv-X…" with the reason. Because nothing was paid, the reissue is not flagged as a reused number or as double billing. The same wrong invoice sent again unchanged is flagged as `returned_copy`.

**Recovery now says when the invoice itself looks wrong.** That happens when OCR backs the second reading of the amounts and they still do not add up. On the 85 pages:

| Message shown | Erroneous pages (46) | Correct pages (39) |
|---|---|---|
| "The invoice itself looks wrong", first version | 40 | **8**, all with a tax mismatch |
| The same, not for a tax mismatch alone (as built) | 28 | **0** |

With tax included, the message accused 8 correct invoices, all through the false tax flags already in the inbox. Those 8 are now held back. A tax-only error goes to the reviewer as an ordinary flag, without the message.

**Tests:**
- **Return:**
  - a return rejects the payment and is recorded;
  - a return needs a reason;
  - a card number and control characters are removed from the reason.
- **Reissues and resends:**
  - a reissue under the same number is linked, not flagged;
  - a numbered reissue ("-R1") is linked;
  - the returned invoice sent again unchanged is flagged.
- **History:** a returned invoice is not double billing or a recurring charge.
- **Ledger:** a ledger from before returns gains the new column in place.
- **API:**
  - a return without a reason is refused;
  - returning twice is a conflict.

**On screen:** inv-000786 from the report set has a one-cent error in its line sum. It was returned with a reason, moved to the "Returned to vendor" list, and shows that no payment will be made. That page was taken in before the "looks wrong" message existed, so the screenshots do not show it; the message is covered by tests only.

![The return form, pre-filled with the failed check](recovery-v1/return-to-vendor-reason.jpg)
![A returned invoice](recovery-v1/returned-to-vendor.jpg)

## Security review

A fresh reviewer read the branch against ADR 0014 and tried to make recovery clear a bad page.

**Fixed, with a test each.** The as-built note in ADR 0014 records each fix.

- **High: a second reading could clear a real arithmetic error.**
  - OCR checked only that each line and tax amount was printed somewhere.
  - Bending an unchecked value made a real line error pass, for example the unit price on a page printing 2 × $100.00 = $210.00.
  - The measured 0 of 46 did not rule this out: the model simply never produced such a bend.
- **High: the vendor lookup adopted a known name found inside a longer one.**
  - A page from "Ninefold IT Support Co" was accepted as the known "Ninefold IT Support".
- **Medium: the reviewer could not see what recovery changed.**
  - The screen now shows the verdict from before recovery and a before-and-after table.
- **Medium-low: the audit record did not bind the adopted reading.**
  - It now includes a hash of the reading, and the state keeps the record's request id.
- **Low: a refused audit record stopped the run.**
  - The recovery now does not count, and the page goes to the reviewer.

**The first stricter guard was too strict.** The re-measurement showed two causes:

- it took a printed rate such as 4.75% for an amount;
- it refused freight that the first reading had taken for a tax.

It resolved only 11 of the 39 correct pages until both were fixed, with tests. After the fixes, the same 19 pages are resolved, and still none of the 46 erroneous ones.

**Parked in the inbox:**
- reconcile's vendor confirmation is a substring match outside recovery too;
- a failure that recovery uncovers but cannot resolve, such as a likely duplicate, is not shown to the reviewer.

## What this does not show

- **Speed on an idle GPU.** During the run, Ollama also had `qwen3:4b` and `nomic-embed-text` loaded for another program, and the GPU was at 99%. Re-time with only the vision model loaded.

- **A blurrier corpus.** The demo story is a blurry total. The report set has muddled pages, but no motion blur or low resolution beyond the scan factors of generator v1.2.
- **Learned planning.** Fixed rules were chosen on purpose (ADR 0014); nothing here compares them with a model-chosen plan.
