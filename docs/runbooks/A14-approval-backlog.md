# Runbook A.14: approval backlog and approval fatigue

**What it covers:**
- **Backlog:** invoices wait longer than their due dates allow, because the review queue or the clean list grows faster than it is decided.
- **Fatigue:** under that pressure a reviewer approves without looking. A clean list approved in one click (ADR 0016) makes this easy, and planted test invoices measure it.

**Who acts:** the reviewer; the operator for planting.

## Symptoms

| You see | It means |
|---|---|
| `backlog` shows the oldest arrival in `review` or `clean` more than a few days back | Invoices may miss their due dates |
| The clean list holds many more invoices than one sitting can open | The one-click list invites approving unseen |
| Planted catch rate below 100%, or median seconds to decide falling sharply | Approvals are given without looking |
| Approval rate near 100% in the review queue | Flags are being waved through. Either they are false alarms (see evidence/precision-at-5.md), or the reviewer has stopped reading them |

## Steps

1. **Look at the backlog and the reviewer's measures.**

   ```powershell
   docker compose run --rm review-api python -m invoice_processing.review_server backlog
   ```

2. **Work the review queue oldest first.** It holds every invoice with something to look at: flags, review verdicts, recoveries, corrections, large payments and history flags. An invoice that is itself wrong is returned to the vendor (ADR 0015), not held without a reason. Held invoices wait under "On hold", where "Put back in review" reopens one.
3. **Approve the clean list in batches small enough to open.** Open each invoice and take out any that look wrong before pressing "Approve these N". The list shows only vendor, number and total, so opening is the check.
4. **Plant known-bad pages before and during a long session** to measure attention. Use pages with a known vendor and a total under the clean-list limit (`config/limits.json`, $1,000 by default), so they could pass as clean, and name them like real invoices. Give their folder an ordinary name too, and plant before the next intake: until its pages are planted, the screen lists the folder as not read.

   ```powershell
   docker compose run --rm review-api python -m invoice_processing.review_server plant /data/incoming/planted
   ```

5. **Act on a miss.** A missed planted invoice is never paid (the gate refuses it), but it means real ones could slip through. Stop approving batches, and open each clean invoice until a session catches every planted one.
6. **If the queue is mostly false alarms,** fix the cause rather than the reviewer: the open item is misread tax marks and amounts ([known issues](../known-issues.md)).

## Boundaries

- **No invoice is paid without a person.** Auto-approval stays off (ADR 0016). The S1 graduation rule asks for at least 10 planted invoices at a 100% catch rate, plus Jon's consent, and no consent path exists.
- **The catch rate measures opening, not spotting a misread.** A planted page shows its flag when it is opened (evidence/batch-lane-v1.md).

## Drill

Live on the dev workbench (evidence/batch-lane-v1.md): 3 planted among 9 clean invoices; 2 caught, 1 approved unopened and refused by the gate.
