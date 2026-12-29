# Evidence: the review workflow, the S1 gate and the review screen (milestone 6)

**Date:** 2026-12-14. **Decisions:** [ADR 0012](../docs/decisions/0012-review-workflow-and-autonomy-gate.md) (with its as-built note), [ADR 0013](../docs/decisions/0013-workflow-runs-in-a-linux-container.md). **Corpus:** the first 32 pages of the history corpus (`invoice-generator-v1.3`, seed 410), in arrival order. Arrival dates come from the generator; nothing else from the truth files was given to the workflow.

## What was built

- **A LangGraph workflow, one durable run per file:** read → check → route → wait for the reviewer → correct or apply. It runs in a Linux container because Smart App Control blocks a LangGraph library on Windows.
- **Every money action goes through S1's policy gate,** adopted with `copier update` to S1 v1.0.0. One human reviewer approves every gated action; "approve" only sets a status.
- **A local-only review API:** host check, origin check, JSON-only bodies. Every decision names the request on screen.
- **A React review screen** with:
  - the page, with each key field boxed by its OCR status;
  - check failures in words;
  - reader disagreements;
  - the amounts read;
  - the earlier invoice side by side for a history flag;
  - corrections that become labels.

## Tests

| Suite | Where | Result |
|---|---|---|
| Workflow and API (45 tests) | Linux container, `docker compose run --rm workflow-tests` | 45 passed |
| Everything else (313 tests, incl. S1's autonomy tests) | Windows, `uv run python -m pytest` | 313 passed, 2 skipped (POSIX permissions; the workflow modules, which run in the container) |

ruff and pyright (strict) are clean, and so is `tsc --noEmit` for the UI.

The workflow and API tests cover these behaviors:

- **Normal path:**
  - a clean invoice waits, then is approved;
  - the same file twice is read once;
  - a rejection holds the invoice.
- **History and corrections:**
  - a double bill needs the duplicate override;
  - a correction becomes a label and a new approval;
  - a corrected page never takes the auto-approval route.
- **Durability:** a pending review survives a restart.
- **Failing closed:**
  - no trusted reviewer leaves the payment blocked;
  - a decision by someone not on the list changes nothing;
  - a stale decision is a conflict;
  - a mistyped correction is refused and the invoice stays decidable.
- **Intake:** two files with one name both arrive.
- **API boundary:**
  - a request for another host is refused;
  - a decision from another site's page is refused;
  - a plain-form decision is refused;
  - the server refuses a reviewer missing from the policy.

## Demo run (real OCR + vision model, 32 pages)

| Truth | Pages | Workflow |
|---|---|---|
| Copy of an earlier invoice (`duplicate_copy`) | 3 | 3 flagged, routed to `override_duplicate_flag` |
| Double bill (`double_billing`) | 1 | flagged, routed to `override_duplicate_flag`, shown beside inv-000004 |
| The same file again | 3 | 3 skipped as already received; not read again |
| Correct (incl. recurring and tricky) | 25 | 22 accepted; 2 false `tax_mismatch` flags (inv-000009, inv-000014); 1 to review (inv-000013, vendor misread) |

How the accepted pages were routed:

- **`auto_approve_clean`:** 9 pages (known vendor, ≤ $1,000, confidence ≥ 0.95). None ran without review, because the tool has not earned autonomy.
- **`approve_for_payment`:** the rest.

**Throughput:** 22.4 minutes for the 29 pages read (the 3 repeats were not read), about 46 s a page, against 5.6 s in milestone 4. OCR in the container took 1.2 s a page. One vision read from Windows took 126 s at the same time. Ollama had `qwen3:4b`, `qwen3:1.7b` and `nomic-embed-text` loaded for another program, so the GPU was shared. This is not a container cost; re-time it on an idle GPU.

## Reviewer walk-through

1. **Double bill, held.** inv-000031 (Larchmere Bookkeeping, $3,231.74) was flagged: "The same line amounts were billed again under a new invoice number within 45 days."
   - The earlier invoice, inv-000004, appears beside it with every key field compared.
   - Hold is the prominent button; the override is secondary.
   - Held.

   ![Double bill beside the earlier invoice](review-v1/double-bill-side-by-side.jpg)

2. **Misread vendor, corrected, then approved.** The vision model read "Bellridge Pest Control"; the page prints "Pellridge Pest Control".
   - OCR could not confirm the vendor, so the invoice came to review at 24.7% confidence.
   - The reviewer corrected the vendor. The checks ran again: the vendor is known and the confidence is now 98.5%, so the checks pass.
   - The reviewer then approved.

   ![The misread vendor, before correction](review-v1/misread-vendor-needs-a-look.jpg)
   ![After the correction: checks pass, the label recorded](review-v1/correction-rechecked.jpg)

The gate's audit trail for these two invoices, in order:

| Invoice | Event | Tool | Actor |
|---|---|---|---|
| inv-000031 | decision recorded → rejected | `override_duplicate_flag` | local-reviewer |
| inv-000013 | decision recorded → rejected (the uncorrected action) | `approve_for_payment` | local-reviewer |
| inv-000013 | allowed → executed (label) | `record_label` (Tier 1) | |
| inv-000013 | decision recorded → approved → executed | `approve_for_payment` (new request, corrected arguments) | local-reviewer |

**Durability, end to end:** intake and the API ran as separate container processes, and the API was restarted between them. Every pending review was still decidable.

## Security review

A fresh reviewer read the change against the ADRs. **No path approves a payment without a trusted reviewer's decision on the exact arguments.**

- **Fixed before this evidence:**
  - a mistyped correction could leave an invoice stuck;
  - a decision was not bound to the request on screen;
  - two files with one name stopped intake;
  - after graduation, saving a correction could act as an approval;
  - a misconfigured reviewer failed silently;
  - a second correction's label recorded the first correction.
- **Recorded in ADR 0012's note:** where the build departs from the ADR's text.
- **Parked in the inbox:**
  - there is no consent command yet;
  - the Compose network;
  - reviewer outcomes are not fed back to the ledger;
  - summary text from the model is not sanitized;
  - some scrubber patterns are missing.

## What this does not show

- **Auto-approval earning autonomy.** There is no seeding of known-bad items and no consent command, so Tier 2 cannot graduate. It fails safe: everything waits for the reviewer.
- **Metrics.** The gate's approval rate counts a request superseded by a correction as a rejection. After this walk-through it reads 1 of 3, not 1 of 2 real decisions.
- **Usability.** The screen was walked through by Claude, not by Jon. The review-UI video still needs Jon to record it.
- **Evidence boxes.** On inv-000013 the subtotal box sits on the line amount, which prints the same value as the subtotal. OCR confirmation finds the first match.
