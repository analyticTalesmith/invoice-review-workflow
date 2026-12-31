# ADR 0016: Clean invoices go to a batch lane a person approves; no auto-approval in the demo

- **State:** accepted (Jon, 2026-12-14: chose "one-click lane" over straight-to-ready and keeping one queue)
- **Date:** 2026-12-14
- **Applies to:** routing, the review screen, approval-fatigue seeding (milestone 8)
- **Related:**
  - [ADR 0011](0011-reader-disagreement-and-calibrated-confidence.md) (calibrated confidence);
  - [ADR 0012](0012-review-workflow-and-autonomy-gate.md) (gate, tiers, `auto_approve_clean` at Tier 2);
  - [ADR 0014](0014-bounded-recovery-by-fixed-rules.md) (a recovered page never takes the clean route)

## Context

Today every invoice waits in one review queue. The clean route, `auto_approve_clean`, is Tier 2: the gate holds it for a person until it has earned autonomy and the reviewer has consented, and nothing can give that consent yet.

Jon's view: the system is there to catch problems. Invoices are money, so the ones with issues should get a person's review more often than not, and the ones that are fine should move on to ready to process. Auto-approval with consent is his to turn on later, in the project, if he needs it; it is not part of this demo.

## Decision

1. **A clean invoice goes to its own list, "Clean, ready to approve"**, not the review queue.
   - **Clean** means what `payment_tool` already calls clean: accepted by every check, a known vendor, at most $1,000, calibrated confidence at least 0.95, the two readers agree, not corrected and not recovered.
   - **A person still approves it.** The list is approved as a batch in one action, and the reviewer can take any invoice out of the batch first. Each invoice's request is approved through the gate as before, so the audit trail is per invoice.
   - **Approved, it becomes `approved_for_payment`** ("ready to process"). No payment is made by this system.
2. **Everything else keeps the full review:** flags, review verdicts, recoveries, corrections, large payments, history flags and returns.
3. **No auto-approval in the demo.** `auto_approve_clean` stays Tier 2 with its graduation rule. No consent path is built.
4. **Seeding measures the lane's risk.** Approval-fatigue seeding plants known-bad invoices among the clean ones and reports how many the reviewer takes out before approving the batch.

## Alternatives considered

- **Straight to ready, no person:** fastest, but a misread clean invoice could be approved unseen, and it needs the gate's Tier 2 consent, which Jon is keeping out of the demo.
- **Keep one queue:** no change, but clean invoices bury the flagged ones that need attention, which is the fatigue the milestone measures.

## Consequences

- One click approves many invoices, so a reviewer can approve without looking. That risk is the reason for seeding, and its catch rate is reported, not assumed.
- The clean lane depends on the confidence calibration; its known weakness (unconfirmed fields under-predicted, in the inbox) applies here too.
- **Revisit:** if the seeded catch rate in the lane is low, or when Jon turns on auto-approval with consent.

## Notes

**2026-12-31.** The definition of clean no longer includes a confidence of at least 0.95, which no accepted invoice could fail ([ADR 0019](0019-confidence-is-shown-not-a-gate.md)). The same invoices are clean as before.
