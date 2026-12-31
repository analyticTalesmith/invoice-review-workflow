# ADR 0014: Bounded recovery chosen by fixed rules, at most 3 read-only steps

- **State:** accepted (Jon, 2026-12-14: chose fixed rules over an LLM planner, and "review and arithmetic only" for which verdicts recovery may clear)
- **Date:** 2026-12-14
- **Applies to:** milestone 7 onward: the workflow's recovery step
- **Related:** [ADR 0010](0010-ledger-and-history-checks.md) (tiers, history checks), [ADR 0011](0011-reader-disagreement-and-calibrated-confidence.md) (disagreement, confidence), [ADR 0012](0012-review-workflow-and-autonomy-gate.md) (gate)

## Context

The brief's one agentic step: when a field is low-confidence or the readers disagree, re-read the region at higher resolution, try the other reader, or look the vendor up. Then accept, or ask a person, within a hard step limit.

On the milestone 3–5 report set (456 pages, cached readings), 39 correct invoices do not reach "checks pass":

- **False arithmetic flags (18):** 14 are tax mismatches, mostly tax markers misread on dense layouts.
- **Reviews (21):** a key field OCR did not confirm, two readers disagreeing on an amount, or an unreadable amount.

Another 46 erroneous invoices sit in the same verdicts. Recovery must never clear one of those.

## Decision

1. **Who chooses the next step:** fixed rules in code, not a model. In order:
   - an unconfirmed vendor name gets the **vendor lookup**;
   - each other unconfirmed key field gets a **field re-read**;
   - a disputed amount still unsettled, an arithmetic flag, or an unreadable amount gets the **amounts re-read**.
   Each tool runs at most once per invoice.
2. **The tools, all read-only:**
   - **Field re-read (higher resolution):** OCR on an enlarged crop of the row the field's label sits on, or of the whole page when no label is found.
   - **Amounts re-read (the other reader, at higher resolution):** the vision model *and* OCR on an enlarged crop of the amounts block, from the first printed amount to the last. Only its amounts are used: line items, taxes, subtotal, shipping, discount and total.
   - **Vendor lookup:** a known vendor's name that OCR reads on the page and that is close to the vision model's reading (similarity ≥ 0.85) replaces that reading.
3. **The limit:** at most 3 tool calls per invoice, enforced in the loop. Then the invoice goes to the reviewer as before, with what was tried.
4. **What recovery may clear:**
   - "needs a look", and flags whose every failure is arithmetic (`line_amount_mismatch`, `line_sum_mismatch`, `tax_mismatch`, `total_mismatch`);
   - never a history flag (copy, double bill, duplicate number, recurring), nor any other flag.
5. **When a recovery counts:**
   - The recovered reading must reach "checks pass" by the ordinary rules: every check passes and OCR confirms every key field.
   - After an amounts re-read, OCR must also read every line amount and tax amount the vision model used. Both readers then agree on every amount the arithmetic rests on.
   - Otherwise the original reading and verdict stand, and the attempts are recorded.
6. **Money and the gate:**
   - A recovered invoice still asks the gate for `approve_for_payment`. It never takes the auto-approval route, until recovery's own precision is measured over time.
   - Each recovery is recorded through the gate as `recover_reading` (Tier 1: allowed and audited, like a label).
   - The model's own reading is kept. Reviewer labels compare against it, not against the recovered one.

## Alternatives considered

- **A local LLM choosing the tools (qwen3 with tool calls):** a real agent loop to learn and show. It is slower and less predictable, and needs its own evaluation. Jon chose fixed rules; an LLM planner can be compared later on the same pages.
- **Recovery for review verdicts only:** safest, but it leaves the false tax-mismatch flags, the main cause of low flag precision.
- **Re-reading the whole page at a higher resolution:** the vision model resizes large images itself, so an enlarged crop is what gives it more pixels per character.

## Consequences

- An eligible invoice costs up to two extra OCR runs and one extra vision call. That is about 1 s each for OCR and one vision read, so worst case about doubles its read time.
- A wrong recovery still meets the reviewer at the gate. The measurement records false clears on erroneous invoices; the target is zero.
- **Vendor lookalikes:** the lookup adopts a known name only when OCR reads that exact name on the page. A lookalike vendor's page prints its own name, so it is not laundered into a known one. OCR misreading a lookalike as the known name remains possible.
- **Revisit:** if recovery clears an erroneous invoice, or if an LLM planner beats the rules on the same pages.

**2026-12-14, as built.** A fresh security review of milestone 7 showed that the guard in the Decision was too weak. The build is stricter in four places:

1. **The amounts re-read:** OCR checking only the line and tax amounts left every other value the arithmetic uses free. A second reading is kept only when it passes the checks, so a free value is a way to bend a bad page into a passing one. The reviewer bent a unit price to clear a real line error; a quantity, a tax rate, a tax category, a dropped line or an invented shipping charge would do the same. Now:
   - every amount the second reading uses must be printed inside the re-read region, as often as it is used;
   - every amount printed there must be one it uses;
   - the number of lines and each line's tax category stay as first read;
   - a quantity may change only from unread to a number OCR prints;
   - every tax the first reading found at a rate stays a tax at that rate, and a new rate must be printed. A line read without a rate, such as freight, may be read again as shipping.
2. **Vendor lookup:** OCR must read the known name as the whole vendor line. The first build matched it anywhere in a line, so a page from "Ninefold IT Support Co" adopted the known "Ninefold IT Support".
3. **What the reviewer sees:** the verdict and failures from before recovery, and each value it changed.
4. **The audit record:** `recover_reading` binds a hash of the adopted reading, and the state keeps its request id. If the gate refuses the record, the recovery does not count.

On the same 85 pages the stricter guard resolves the same 19 correct pages and clears none of the 46 erroneous ones.

**2026-12-31, correction.** Decision 1 says each tool runs at most once per invoice. In the code each tool runs at most once **per field** (`recovery.next_step`), so the field re-read can run for several unconfirmed fields. The limit of 3 tool calls per invoice holds.
