# ADR 0012: Review workflow, review screen, and the S1 autonomy gate on every money action

- **State:** accepted. Jon chose `copier update`, approved the downloads, and dropped the two-reviewer design (one human reviewer for every gated action).
- **Date:** 2026-12-14
- **Applies to:** milestone 6: workflow, review API, review UI, autonomy policy
- **Related:** series ADR 0010 (risk-tiered autonomy), S1-04 and S1 ADRs 0006/0007 (project inbox, policy contract), [ADR 0010](0010-ledger-and-history-checks.md), [ADR 0011](0011-reader-disagreement-and-calibrated-confidence.md)

## Context

Milestone 6 turns the pipeline (read → check → verdict, with a ledger) into a workflow a person runs. The workflow:

- waits for a reviewer, possibly for days and across restarts;
- shows the problem field on the page and records corrections as labels;
- shows a double bill side by side with the earlier invoice;
- sends every money action through S1's autonomy library.

Tiers (series ADR 0010; brief):

| Action | Tier |
|---|---|
| Read, extract, check, flag | 0–1 |
| Auto-approve a clean invoice from a known vendor under a set amount | 2: opt-in, only after its precision is proven |
| Approve for payment; resolve a duplicate or double-billing flag | 3: one reviewer |
| Approve above a high threshold; override a duplicate-payment flag | 4 in series ADR 0010; **3 in this project** (one reviewer; see decision 6) |

No payment is ever made: "approve for payment" sets a status.

## Proposal

1. **Adopt S1 v1.0.0 by `copier update`, not a copy.**
   - **Steps:** hand-write `.copier-answers.yml` at `v0.1.0`, the template this repo came from, then update to `v1.0.0` on a branch. Resolve conflicts against this repo's changes, and review the diff before merging.
   - **What it brings:** the `autonomy` package, `config/autonomy.json`, docs, and S1's fixes (Ollama timeout, container start, `python -m` on Windows).
   - **Local files:** the HMAC key and audit data stay out of git (`.autonomy/`, `.autonomy-key`).
2. **Workflow: LangGraph (Python), with a SQLite checkpointer.**
   - **Steps:** one graph per page: ingest → read → check (`verdict.decide` + ledger) → route → interrupt for review when needed → apply the decision through the gate.
   - **Ingestion:** a port; the first adapter is a watched folder. The file hash is the idempotency key (ADR 0010), and so is each approval's action digest.
3. **Gated tools, declared in `config/autonomy.json` (trusted configuration, never from a prompt):**
   - `record_label`: tier 1;
   - `auto_approve_clean`: tier 2, graduation thresholds from ADR 0011 calibration, off by default;
   - `approve_for_payment`, `resolve_history_flag`, `approve_large_payment` and `override_duplicate_flag`: tier 3.
4. **Review API: FastAPI.**
   - **Endpoints:** a queue, an item (page image, key fields with evidence boxes, failures, disagreements, confidence, related invoice), corrections, and decisions.
   - **Shape:** asynchronous request–reply (a decision returns 202 and a status to poll). The UI shows only confirmed state; no optimistic updates.
   - **Network:** bound to 127.0.0.1.
5. **Review UI: React + TypeScript (Vite).**
   - **Screens:** a queue, and an item with the page and highlighted regions, the failing check in words, a correction form, and a side-by-side view for copies and double bills.
6. **One human reviewer (Jon, 2026-12-14):**
   - The two-reviewer design is dropped. Every gated action needs one human reviewer's approval, so no tool is configured at tier 4.
   - The reviewer is the OS account that runs the server, listed in `reviewers` and supplied by S1's `SqliteInbox` identity.
   - The large-payment and duplicate-override actions keep their own tool names, so their approvals and metrics stay separate. Raising them back to tier 4 is a one-line configuration change.
   - **Departure from series ADR 0010:** that ADR asks two reviewers for tier 4. This project does not; Jon records the change in the series folder.
7. **Scrubbing:** a scrubber removes card- and bank-number patterns from every log and trace line the workflow writes, following the kitshared Scrubber pattern.
8. **Order of work:** each slice is test-first and committed separately.
   1. S1 adoption.
   2. Workflow and gate, no UI.
   3. API.
   4. UI.
   5. Evidence: screenshots and a demo run.
   - The review-UI **video** needs Jon to record it, or a recording tool approved separately.

## New dependencies (downloads need Jon's OK)

- **Python:** `langgraph`, `langgraph-checkpoint-sqlite`, `fastapi`, `uvicorn`.
- **Node (dev):** `react`, `react-dom`, `vite`, `@vitejs/plugin-react`, `typescript`, `@types/react`, `@types/react-dom`.
- **Tooling:** `copier` is already in the S1 checkout's venv.

## Alternatives considered

- **Copy only the `autonomy` package:** less churn, but it is a fork that S1 fixes never reach. The series rule is to take it from S1.
- **A hand-rolled state machine instead of LangGraph:** fewer dependencies, but the brief names LangGraph, durable interrupts and a checkpointer.
- **Two distinct reviewers for tier 4 (series ADR 0010):** dropped by Jon. A one-person business has one reviewer, and keeping tier 4 would leave those actions blocked forever.
- **Server-rendered pages instead of React:** simpler, but the brief names React, and the side-by-side and highlight interactions are UI-heavy.

## Revisit when

- S1 publishes a newer tag: run `copier update` again.
- A second person reviews invoices: then raise the large-payment and override tools to tier 4 and add an authenticated inbox adapter.
- Auto-approval precision (tier 2) is proven on generated data: then offer the opt-in.

## Notes

**2026-12-14, as built.** The build departs from this text in five places, each found by the security review of milestone 6:

1. **Reviewer identity:** the reviewer is `INVOICE_REVIEWER` (`local-reviewer`), not the OS account. Inside the container there is no named OS account (ADR 0013).
   - **Who counts as the reviewer:** anyone who can reach the API on this machine's loopback address. That is the same trust as "whoever is logged in", for one local reviewer.
   - **Start-up check:** the server refuses to start when that name is not in the policy's `reviewers`.
2. **Decisions answer synchronously,** not with 202 and polling: deciding or correcting takes milliseconds, so the API returns the confirmed state directly. Every decision names the request it acts on, and a newer request is a conflict (409), so the reviewer decides exactly what they saw.
3. **Binding:** the server binds `0.0.0.0` inside the container, and Compose publishes it on `127.0.0.1` only. A host check and an origin check refuse other sites.
4. **Scrubbing:** only the review summary is scrubbed. The workflow writes no logs. Checkpoints hold the pages' full OCR text, in the git-ignored working folder.
5. **Corrected pages never auto-approve,** even after `auto_approve_clean` has earned autonomy: saving a correction is not an approval.

**Consent:** there is no consent command yet, so Tier 2 cannot graduate (see the inbox).

**2026-12-31, corrections.**

- **Item 7 is superseded** by as-built note 4. Card and bank numbers are scrubbed from the review summary and from return-to-vendor reasons, not from every log and trace line.
- **A grant is used once, and its result can be finished.** The gate logs `executed` before the action runs. If saving the result then failed, the invoice stayed "awaiting review" and every retry changed nothing. Such an invoice now shows under "Needs attention", refuses a second decision, and can be finished. Finishing saves the status the gate already granted and logs `execution_finished`; it does not ask the gate again.
