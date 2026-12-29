# ADR 0015: Return to vendor, a reviewer outcome for an invoice that is itself wrong

- **State:** accepted (Jon, 2026-12-14: "add the return to vendor outcome")
- **Date:** 2026-12-14
- **Applies to:** the review workflow, the ledger's history checks and the review screen
- **Related:**
  - [ADR 0010](0010-ledger-and-history-checks.md) (history checks);
  - [ADR 0012](0012-review-workflow-and-autonomy-gate.md) (gate, one reviewer);
  - [ADR 0014](0014-bounded-recovery-by-fixed-rules.md) (recovery fixes misreadings only)

## Context

A flagged invoice has two possible causes: we misread it, or the invoice itself is wrong. Recovery (ADR 0014) handles only the first. A page that is really wrong stays flagged, and until now the reviewer's only answer was Hold.

Jon's point: an invoice with a real error is most likely wrong in the vendor's own system too. It should be corrected there before any payment. "Held" does not say that, and it does not record why.

The reissue raises a second problem. A vendor usually corrects an invoice under the same number. To the history checks, that looks like a reused number (`duplicate_invoice_number`), and possibly double billing.

## Decision

1. **A third reviewer outcome, next to approve and hold:** return to vendor, with a reason.
   - **The reason** is required. The screen pre-fills it with the failed checks in words. It is capped at 500 characters, stripped of control characters, and scrubbed of card and bank numbers.
   - **Returning rejects the pending payment request,** so no payment can follow from this invoice.
   - **The return is recorded through the S1 gate** as `return_to_vendor` (Tier 1). It moves no money and is the reviewer's own action, so the gate audits it and does not ask for a second approval.
   - **The invoice's status becomes `returned_to_vendor`.** The screen lists returned invoices with their reasons.
   - **The system sends nothing to the vendor.** The reviewer contacts them; the record is the dispute log.
2. **The ledger marks a returned invoice,** with its reason. The history checks then treat it as an unpaid, disputed bill:
   - **The same invoice sent again unchanged** (a copy) is flagged as `returned_copy`: "This is the invoice that was returned to the vendor, sent again unchanged." Overriding it is the duplicate override (Tier 3).
   - **A returned invoice is not history for any other check.** A reissue with the same number is not a reused number, and its line amounts are not double billing. Nothing was paid, so a second bill is not a second payment.
   - **A reissue is linked to the invoice it replaces.** That means the same vendor, and the same number or one that starts with the returned number (such as "NF01114-R1"). The reviewer sees "This replaces inv-X, returned to the vendor because …", so they can check the error was fixed.
3. **A reissue goes through the ordinary checks and route.** Linking is information, not a pass: a reissue that is still wrong is flagged again.
4. **Recovery points at the case.** When OCR backs the second reading of the amounts and they still do not add up, the screen says the invoice itself looks wrong and suggests returning it.
   - **Not for a tax mismatch alone.** On the 85 measured pages, that case would have accused 8 correct invoices: our tax rule can disagree with a vendor's rounding, and the cause is in the inbox.
   - **As built,** the message shows on 28 of 46 erroneous pages and on 0 of 39 correct ones.

## Alternatives considered

- **Hold with a note:** records the reason, but cannot tell a dispute from "not now". A reissue would still be flagged as a reused number.
- **Recovery inferring what the error was:** rejected. Working out which value the vendor got wrong is the vendor's job. A guess here could be paid.
- **Sending the vendor a message:** out of scope. Messages leave the machine, and there is no vendor contact data. The reviewer does it.

## Consequences

- The reviewer has to write a reason. That is the cost of a useful dispute record.
- A reissue under an unrelated number is not linked. It is checked as a new invoice, and since the returned one is not history, it is not flagged against it either.
- A returned invoice cannot be un-returned on the screen. If the vendor says the invoice was right, the reviewer re-submits the page or approves the reissue.
- **Revisit:** if reissues often come with unrelated numbers, or if vendors need to be contacted from the system.
