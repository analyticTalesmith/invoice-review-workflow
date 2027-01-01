# ADR 0022: No invoice is lost, and each takes effect once

- **State:** accepted (Jon, 2027-01-01)
- **Date:** 2027-01-01
- **Applies to:** the intake, the review workflow, the review screen, the server's start-up
- **Related:** [ADR 0012](0012-review-workflow-and-autonomy-gate.md) (the workflow and the gate), [ADR 0015](0015-return-to-vendor.md) (returns)

## Context

Jon's requirement: "for something as serious as an invoice, we need exactly once."

An audit that killed the process at chosen points lost no recorded invoice and approved none twice. It did find invoices out of sight, and work that waited for a person:

- A held invoice was in no list. A kill while saving a correction could end there, with the correction gone.
- The intake skipped anything but `*.png`, silently. That included `.PNG`.
- A run cut short had no "Try again", and a blocked invoice could not be finished.
- After one kill point, the reviewer's first approval did nothing.

## Decision

1. **Every invoice is in a list until it is approved or returned.** Held invoices are listed under "On hold". A held or blocked one can be put back: it is checked and routed again with its corrections kept. A held one always gets the full review.
2. **Every file the intake sees is accounted for.** All of a folder's contents are recorded before the first page is read, and each page leaves that record when it becomes an invoice. What is left shows under "Needs attention".
3. **What the reviewer asked for is saved before it is acted on.** A kill either leaves the invoice waiting for them, or the next start finishes exactly what they asked.
4. **Stopped runs carry on by themselves** when the server starts and after each intake. A page that kills the process three times in a row is left for a person, so it cannot take the server down at every start.
5. **One process works on an invoice at a time.** It holds an open SQLite transaction on a file of the invoice's own (`claims/` in the working folder), which the system drops if the process dies.
6. **A decision is only taken on a run that is ready for it.** Otherwise the run is brought there first, and the reviewer is told to reload.
7. **A page is read only if it is still the file that arrived.** Another invoice saved under the same name is a run of its own.

## Alternatives considered

- **Time-limited claims** (a timestamp renewed while working): needs a guess at how long a page may take, and a wait after every crash.
- **Sending blocked invoices again at every start:** no click, but it would repeat the refusal in the audit log until the policy is fixed.
- **One database for the audit log and the workflow's state:** would close the gap between them, but the audit log comes from the project template. Recovery covers the gap instead.

## Consequences

- `tests/test_no_invoice_lost.py` kills the process before every lasting write of seven actions, then restarts and finishes each. Four copies of the code, each with one protection removed, all failed it.
- **Not covered:** losing power or the disk. SQLite is built for the first, but it was not tested. Nothing here backs up the working folder.
- The intake command exits with 1 when a file was not read.
- A reopened invoice is compared with every other one, including those that arrived after it.

## Before any real payment

Approving only writes a status, so finishing an interrupted approval by writing it again is safe. That stops being true the day the action calls a payment system: a crash before the call would mark an invoice approved though no money moved, and a retry after it could pay twice. Before that:

1. Send the payment system one fixed ID per invoice, made from the file's SHA-256. The gate's `request_id` changes each time the invoice is routed.
2. Record the intent, make the call, then record the outcome.
3. On recovery, ask the payment system about that ID first, and retry only with the same one.

A database transaction cannot cover the outside call.
