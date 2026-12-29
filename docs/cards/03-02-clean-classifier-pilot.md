# 03-02: Clean invoice extraction and classification pilot

**State:** in progress; local OCR and clean synthetic evaluation pass, visual review of all pages remains  
**Milestones:** 2 — extraction; 3 — deterministic checks and verdicts (small local pilot)  
**Primary user:** Builder as primary user  
**Risk:** Moderate; classification is a measurement result, never a payment approval

## User story

As a builder evaluating invoice checks, I need the local pipeline to read a synthetic invoice image, extract fields with page evidence, and return an accept-or-flag result, in order to see whether the generator's known arithmetic cases can be separated without a model call or real financial data.

## Journeys

### Generate the pilot set

Given a seed and the documented pilot configuration  
When I generate a batch  
Then it contains 20 clean synthetic invoices, 12 correct (including 6 cent-rounding cases) and 8 with one arithmetic error, and records the seed, templates, counts, and file hashes

### Reproduce the same pilot

Given the same code, seed, and local tool versions  
When I generate the batch twice  
Then all HTML, PDF, PNG, truth, and manifest artifacts are byte-identical

### Extract evidence from an invoice page

Given a generated PNG and local OCR engine  
When the pipeline reads the page  
Then it returns typed invoice fields with OCR text and an in-bounds page region for each extracted field

### Return an accept-or-flag result

Given one of the 20 generated invoices  
When deterministic arithmetic checks inspect the extracted values  
Then the 12 correct invoices are accepted and the 8 injected arithmetic errors are flagged with reason `arithmetic`

### Keep the workflow local and bounded

Given the demo runs on the pilot batch  
When the OCR engine or input is unavailable  
Then the CLI reports a useful local error and does not call a hosted model, send invoice content, approve payment, or create a human-review item

## Scope

- A small pilot, not the full 1,000-invoice generator acceptance run or the final 24-template split.
- Four clean HTML/CSS/Jinja layout variants; the template IDs are marked `pilot` and are not a training or held-out contract for Project 06.
- Twenty invoices: 12 consistent, including 6 rounding-to-cent cases, and 8 with exactly one +100-cent total error.
- Playwright PDF and PNG rendering, deterministic timestamp normalization, per-invoice JSON truth, and artifact hashes.
- RapidOCR with ONNX Runtime CPU as a local baseline; a reader interface keeps a later bake-off possible.
- Pydantic extraction records and evidence regions; deterministic arithmetic checks; no hosted model or Instructor call.

## Out of scope

- Typical/muddled layouts, scan degradation, multi-error invoices, OCR bake-off conclusions, local vision-language models, prompt optimization, ledger/history cases, reviewer UI, approval actions, and payments.

## Proof and thresholds

- Same seed/tool versions produce identical complete output trees in two runs.
- 100% of the 20 pilot verdicts match ground truth: no false accepts for arithmetic errors and no false flags for correct invoices.
- Exact extraction accuracy is reported per field and overall; it is descriptive for this small pilot and not a claim about real invoices.
- Every extracted evidence box is within its page image and refers to recognized text.
- RapidOCR runs locally with ONNX Runtime CPU. Generator and classifier pages make no network calls.
- Missing OCR dependencies return an actionable unavailable result and never fall back to a hosted service.

## Dependencies and boundaries

- Follows [ADR 0001](../decisions/0001-modular-monolith.md): one local Python application with generator, rendering, OCR, extraction, and checks as cohesive modules.
- Uses RapidOCR + ONNX Runtime CPU as the first measured local baseline; it does not settle the handoff's later OCR bake-off.
- S1-04 inbox policy is still incomplete. The classifier's `accept` result means only “no configured arithmetic check failed” for this synthetic exercise; it does not authorize or approve payment.
- The `pilot` split and four layout variants do not satisfy the full Project 06 data contract. Before 06 starts, expand to the stable 24-template catalog and 8 held-out templates required by the series spec.

## Evidence

The clean synthetic run currently reports 20/20 correct verdicts and 100% exact accuracy across 12 printed fields. Store screenshots, package/tool versions, no-spend note, and any OCR failures under `evidence/` or the ignored local pilot output directory. Keep `.venv/` and browser binaries ignored. Review the full page set before closing the card.
