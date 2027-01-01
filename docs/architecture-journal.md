# Architecture journal — Invoice Processing

**Status:** all eight milestones built (slices 0–15). Each slice below keeps the status and wording it had when it was written.  
**Scope:** from the synthetic invoice generator to the review screen; terms such as S1 and "the series" are explained in the [project overview](README.md#terms-used-in-these-notes)  
**Series references:** 03 brief and generator spec; `patterns.md`; ADRs 0004, 0005, 0009, 0010, 0012

This journal records the design and evidence for demoable slices. The series folder remains the source for series-wide decisions. Project-specific durable decisions belong in this repo's `docs/decisions/`.

## System outcome and boundary

Build a local-first synthetic AP invoice workflow whose extraction and checks can be judged against exact ground truth. The active pilot generates 20 clean invoices, then uses local RapidOCR with ONNX Runtime CPU, typed field extraction, and deterministic arithmetic checks. It has no hosted model, ledger, review UI, payment approval, or money-action tool. Private and real invoice data are excluded.

## Architecture principle

Use one modular monolith with a composition root and cohesive modules. Keep the design ready for measured growth without adding a service or queue before it earns its operational cost. See [ADR 0001](decisions/0001-modular-monolith.md).

## Spike: Minimal generator data and HTML path

- **Status:** successful for seeded JSON and HTML; incomplete for PDF/PNG rendering
- **Question and no-criteria:** [`spikes/generator-v1/hypothesis.md`](../spikes/generator-v1/hypothesis.md)
- **Patterns:** one small script as a disposable probe; Jinja template; Python `random.Random` and integer cents; no model or network.
- **Evidence:** two runs with seed 304 produced identical SHA-256 hashes for all nine HTML, truth, PDF, PNG, and manifest artifacts; independent checks confirmed the cent calculations, expected error, ten in-bounds field regions per invoice, and one-page PDF output. See the [spike report](../spikes/generator-v1/hypothesis.md).
- **Cost/data boundary:** all invoices are fictional; generation uses local content only. Faker, Jinja2, and Playwright plus Playwright's Chromium/FFmpeg binaries were installed in ignored spike-local folders through a user-authorized network-enabled command. No account, payment method, hosted service, or project dependency manifest change was made.
- **Fate:** spike code remains isolated and uncommitted until Jon chooses whether to discard, keep as a reference, or rebuild it in `src/`.

## Slice 0: Walking skeleton and dossier

- **Status:** generated; install/check evidence pending
- **User outcome:** the project has a Python package, local eval/build scaffolding, and a reviewed starting boundary for generator v1.
- **Patterns and boundaries:** generated from the Python variant of Agent Paved Road; modular monolith; local-first; tests and evals do not require a hosted model.
- **Decisions:** follow series ADR 0009 for local-first operation and ADR 0012 for zero incremental spend. No project-specific interface or data-shape decision has been made.
- **Trade-offs:** the template is a useful scaffold, but its Docker and hosted CI paths remain unverified; the S1 inbox policy is not implemented.
- **Cost/data boundary:** synthetic-only data; local tools; no account, key, paid plan, remote repo, publish, or deploy.
- **Evidence:** template status is recorded in Agent Paved Road's S1 cards and portfolio-readiness review. Project generation's lock task did not complete: package index access failed in this environment. Do not claim generated locks or install checks pass.
- **What changed from the plan:** Copier could not clone the uncommitted local template checkout, so a temporary local copy of the Python template was used to generate this project. The S1 repo was not edited.

## Slice 1: Small synthetic invoice generator pilot

- **Status:** implemented and covered by the reproducibility check; not the full 1,000-invoice generator v1 acceptance run
- **User outcome:** generate reproducible clean synthetic invoice pages and per-invoice ground truth for correct and arithmetic-error cases.
- **Scope and boundary:** 20 clean invoices across four pilot layouts; 12 correct (including six exact half-cent tax calculations) and eight with one +100-cent total error; no scan noise. Not the final held-out template split. No payment review.
- **Patterns:** synthetic data as a designed experiment; deterministic checks; local-only generation; explicit held-out templates. See the series generator spec and patterns for structured data, integer cents, and reproducible experiments.
- **Decisions:** project-local [ADR 0004](decisions/0004-rapidocr-python-baseline.md) records RapidOCR + ONNX Runtime CPU as the pilot-only local OCR baseline, superseding ADR 0002. PDF, PNG, truth JSON, and manifest artifacts use four pilot layouts; the final Project 06 schema and split stay open.
- **Architecture:** keep one modular monolith; see [ADR 0001](decisions/0001-modular-monolith.md).
- **Alternatives and trade-offs:** Playwright produces PDF, PNG, and in-page field geometry. Its PDFs require deterministic timestamp normalization. The sample proves only small-batch behavior; full template/layout quality and 1,000-invoice throughput remain unverified.
- **Cost/data boundary:** local rendering and local file writes only. If a dependency is unavailable, keep a deterministic fixture or useful unavailable state; never enable paid usage.
- **Quality and risks:** exact same-seed output, valid ground truth, exactly one expected arithmetic failure, split integrity, in-bounds field regions, and no network use. Quality thresholds are recorded in `docs/README.md` before the first eval run.
- **Evidence:** [pilot evidence](../evidence/pilot-v1.md); generated artifacts are kept in the ignored `.cache/pilot-output` directory.
- **What changed from the plan:** Jon chose a small pilot before expanding the full generator, so the pilot is explicitly separate from the final generator and Project 06 data contract.

## Slice 2: Clean extraction and classifier pilot

- **Status:** local OCR implementation and synthetic measurement pass; visual review of all 20 pages remains.
- **Modules:** `generator`, `ocr`, `extraction`, `schemas`, `checks`, `pipeline`, and `cli` remain cohesive in the same Python application. RapidOCR sits behind a reader adapter so a later bake-off can replace it.
- **Behavior:** OCR lines are parsed into Pydantic fields with quote, page, bounding box, and confidence evidence. Integer-cent arithmetic returns `accept` or `flag` with named failed checks. `accept` is not payment approval.
- **Evidence:** tests cover extraction evidence, balancing and injected arithmetic mismatch, batch counts, artifact hashes, same-seed byte reproducibility, and RapidOCR mapping. The clean 20-invoice synthetic run measured 20/20 verdicts and 100% exact accuracy across 12 printed fields. The first generated page was visually inspected; review of the remaining pages and noisy/held-out cases remains open. Tesseract's third-party installer was not run after its signer certificate validity warning; this historical experience prompted the Python-native RapidOCR choice.
- **Cost/data boundary:** Python packages were downloaded through the approved zero-spend package path; all generated content is fictional and local. No key, account, payment method, hosted inference, or external invoice content was used.

## Slice 3: Generator v1 catalog, clarity and scan conditions (demonstration batch)

- **Status:** 90-invoice batch implemented, reproducible, tested and visually reviewed (all 90 pages; four muddled pages fixed); spec-scale corpus and held-out split freeze remain (card 03-01).
- **User outcome:** generate invoices that vary layout clarity and scan quality as separate factors, with exact truth and evidence regions on the damaged PNG.
- **Built vs planned:** matches ADR 0005 (24 templates, 3/3/2 held-out, ten per clarity × scan cell, six correct and four arithmetic errors). Added from the spec: half of the correct invoices are tricky-but-correct, and each cell has one of each of four arithmetic error kinds. Not yet: page-2 tables, credit notes, mixed tax rates, logical/reference/missing-field errors, recurring series (milestone 4).
- **Patterns:** synthetic data as a designed experiment; integer cents; split by group (held-out templates use unseen base layouts); deterministic, seeded generation.
- **Decisions:** [ADR 0005](decisions/0005-generator-catalog-and-scan-conditions.md) (catalog and factors); [ADR 0006](decisions/0006-pillow-scan-transforms.md) (Pillow scan transforms instead of Augraphy).
- **Alternatives and trade-offs:** 24 hand-written templates vs nine base layouts × styles: chosen the latter to keep templates reviewable, at the cost of less authorship variety than the spec asks for (model-designed layouts remain open). Errors carry forward consistently so each injected error fails exactly one check.
- **What failed:** Chromium screenshots were not byte-stable at first (one page in 90 differed between runs). Waiting for `document.fonts.ready` plus two animation frames, and sizing the viewport to the page before capture instead of `full_page`, fixed it; six consecutive regenerations were then byte-identical.
- **Cost/data boundary:** local rendering, fictional vendors (invented names, 555-01xx phones, `.example` emails), no network calls, no new dependencies.
- **Evidence:** `tests/test_generator_v1.py`, `tests/test_generator_v1_truth.py`, [generator v1 evidence](../evidence/generator-v1.md) with sample sheets and the visual review.

## Slice 4: Generator v1 at spec scale and the frozen split

- **Status:** implemented and tested; visual review of 20 pages per tier recorded in [evidence](../evidence/generator-v1-full.md); 60/60 pass.
- **User outcome:** a 990-invoice designed experiment that is balanced across clarity × scan × correctness, with every non-history error type, so that milestone 3 can measure precision and recall per error type.
- **Built vs planned:** follows the generator spec's v1 size and mix (60% correct, half of those tricky; 40% one injected error). Deferred: page-2 tables, multi-error invoices, PO matching. History cases (recurring series, duplicate copies, double billing) are milestone 4.
- **Patterns:** synthetic data as a designed experiment; split by group (held-out layouts, plus a `test` slice of dev-template invoices); integer cents with half-away-from-zero tax rounding so credit notes mirror invoices; one reference checker shared by the generator's acceptance test and, next, the milestone-3 checks.
- **Decisions:** [ADR 0007](decisions/0007-freeze-template-split.md) freezes template IDs, layouts and split (Jon approved 2026-12-13). The truth schema stays open until 06 starts.
- **Alternatives and trade-offs:** errors carry downstream consistency, so each fails exactly one check; the cost is that "wrong subtotal" invoices have totals consistent with the wrong subtotal, which is realistic but means total checks alone miss them. Repeated catalog items get a variant label rather than a bigger catalog, which keeps the catalog small but looks repetitive on long muddled invoices.
- **Cost/data boundary:** local only; fictional vendors and tax IDs (EIN prefix 00 is never issued); ~1 GB of ignored output under `.cache/`.

## Slice 5: OCR bake-off (milestone 2, part 1)

- **Status:** done; [ADR 0008](decisions/0008-ocr-engine-bakeoff.md) keeps RapidOCR; [evidence](../evidence/ocr-bakeoff.md).
- **User outcome:** the engine that reads every invoice is chosen on measurement over all clarity and scan conditions, not on what installed first.
- **Built vs planned:** Jon scoped it to RapidOCR vs PaddleOCR vs docTR, with Tesseract dropped. docTR was not run because Windows Application Control blocks one of its dependencies.
- **Patterns:** evaluation harness with a tested metric (`ocr_eval`); each engine isolated in its own environment behind one JSON line format; model selection on the `dev` split only.
- **Decisions:** keep RapidOCR. It ties PaddleOCR on key fields within noise, is 21× faster and runs on Python 3.14. Its weak spots (0/o, lone tax flags) go to field normalization and the vision cross-check.
- **Alternatives and trade-offs:** PaddleOCR reads table rows 7 points better, but costs about 15 s per page and needs Python ≤ 3.13.
- **Found and fixed:** axis-aligned truth boxes were wrong for rows on rotated scans. Regions now carry rotated quads, and the page images are unchanged.
- **Decided:** Jon locked in RapidOCR as a two-way door (2026-12-13); docTR not pursued. Milestone 6 is unblocked: S1-04 is on agent-paved-road main.
- **Cost/data boundary:** local CPU only; about 1.6 GB of throwaway environments under `.cache/ocr/`.

## Slice 6: Local vision model and Instructor (milestone 2, part 2)

- **Status:** done; [ADR 0009](decisions/0009-local-vision-model.md) picks `qwen3-vl:4b-instruct`; [evidence](../evidence/vision-bakeoff.md).
- **User outcome:** a second, independent reader of every page, so that OCR / vision disagreement can flag uncertain fields.
- **Built:** `vision.VisionReader` (Instructor, JSON schema, local Ollama) and `money_to_cents`, with tests; a comparison script in `spikes/vision-bakeoff/`.
- **Decisions:** 4B over 8B. The 8B is 3 points better on 126 fields, but twice as slow and spills to the CPU. The model is a two-way door behind `VisionReader`.
- **Found:** the default Qwen3-VL tags are thinking models that ignore the no-thinking switches, so the instruct tags are required. Both models share OCR's 0/o confusion and misread US dates day-first.
- **Cost/data boundary:** local GPU only; no hosted model; about 9.5 GB of models in Ollama's store.

## Slice 7: Combined extraction and clean-tier field accuracy (milestone 2, part 3)

- **Status:** done; [evidence](../evidence/extraction-v1.md). Milestone 2 closes with this slice.
- **User outcome:** every key field arrives with a value, a confirmed/unconfirmed status and an evidence box on the page.
- **Built:** `reconcile.py` (normalization, OCR confirmation including wrapped lines, evidence), with tests; an evaluation script in `spikes/extraction-eval/`.
- **Numbers:** 98.6% of fields right on the clean test split and 99.0% on held-out templates. 99% of confirmed fields are right; 0.6% of fields are flagged needlessly; median 2.7 s per page, local.
- **Pattern:** two readers with different failure modes. The vision model supplies meaning, OCR supplies location and a check against misreads. Disagreement is the review signal.
- **Found:** the cross-check catches misreads but not "the wrong printed thing". The model fills most not-printed fields with nearby text, which OCR then confirms. Label anchoring is needed before milestone 3.
- **Follow-up (2026-12-14):** added the label check: the nearest label before a value must not name another field, and a vendor name must not look like an address. Every confirmed field on the clean evaluation is now correct (1,117 / 1,117), every wrong field is flagged (12 / 12), and 0.7% of fields are flagged needlessly. Generator v1.2 drops the letter-O tax-ID variant (Jon).

## Slice 8: Checks, verdicts, precision and recall (milestone 3)

- **Status:** done; [evidence](../evidence/checks-v1.md).
- **User outcome:** each invoice gets a verdict, with the failing checks named: accept, flag, or review when a value could not be confirmed.
- **Built:**
  - Hypothesis property tests for every check (`tests/test_check_properties.py`).
  - The vision reading now covers line items, taxes, shipping and discount.
  - `verdict.py` (check record, verdict), with tests.
  - An end-to-end evaluation in `spikes/checks-eval/` that caches page readings.
- **Numbers (test + held-out templates, 456 pages, all tiers):** no erroneous invoice accepted (173 flagged, 6 to review). 7.2% of correct invoices falsely flagged. Flag precision at a 5% error rate: 41.3%.
- **Pattern:** a check on a value OCR did not confirm is not evidence, so it routes to review rather than flagging. Type the model's output (integer quantity, numeric amounts) where free text made the 4B model drop values.
- **Found:**
  - False flags come from misreads, concentrated on the held-out carbon layout (13 of 20).
  - A missing vendor is often named as an unknown vendor: the model reads a monogram or web address as the name.
  - Raising precision means better reading of tax markers and discounts on dense layouts, or a second reading of pages whose arithmetic fails (the milestone 7 recovery agent).

## Slice 9: Ledger, duplicates, double billing, recurring charges (milestone 4)

- **Status:** done; [evidence](../evidence/history-v1.md); [ADR 0010](decisions/0010-ledger-and-history-checks.md).
- **User outcome:** a page seen before is skipped; a second copy, a double bill or a change in a recurring charge is flagged with the earlier invoice it matches; a subscription billed as usual is accepted.
- **Built:**
  - `ledger.py`: a SQLite table keyed by file SHA-256.
  - History checks in `checks.py`, with property tests.
  - `Decision.related`, naming the earlier invoice.
  - The history corpus: generator v1.3, 323 invoices, seven recurring vendors.
  - `spikes/history-eval/`.
- **Numbers (all 323 pages, after two disclosed fixes):**
  - 0 of 78 history errors accepted;
  - 30 of 30 duplicate copies named with the right original;
  - 15 of 15 same-file pages skipped;
  - 0 history false alarms on 56 recurring charges, 24 repeat orders and 150 other correct invoices.
- **Pattern:** compare what was *read* with what was read before, on values a misread is least likely to change (line amounts, arrival date). A match that rests on an unconfirmed field goes to review.
- **Found:**
  - As run, one double bill was accepted, because the original's issue date was misread; the arrival date now covers that.
  - Pages whose arithmetic could not run skipped the history checks; they now run on key fields.
  - Each remaining miss traces to a misread.

## Slice 10: Reader disagreement, calibration, heatmap (milestone 5)

- **Status:** done; [evidence](../evidence/calibration-v1.md); [ADR 0011](decisions/0011-reader-disagreement-and-calibrated-confidence.md).
- **User outcome:** when OCR and the vision model read different amounts, the invoice goes to review with both values. Every decision carries a calibrated confidence that all key fields are right.
- **Built:**
  - "readers disagree" in `reconcile`, with OCR's value.
  - `confidence.py`: rates fitted by status, reliability, ECE.
  - `Decision.disagreements` and `Decision.confidence`.
  - `spikes/calibration-eval/` (numbers and SVG charts).
- **Numbers (456 report pages, cached readings):**
  - Key fields are read right on 97–99% in every clarity × scan cell. Invoices handled right fall to 74–88% on muddled layouts.
  - Calibration error: 0.003 per field, 0.026 per invoice.
  - Flag precision at 5% errors: 42.9%.
- **Pattern:**
  - Calibrate on the signal that separates right from wrong. Here that is OCR confirmation, not OCR's own confidence, which was high on every line.
  - Fit on dev, measure on the report set.
- **Found:**
  - Clarity, not scan noise, drives accuracy.
  - The vision model sometimes drops a leading digit from an amount; OCR catches it as a disagreement.

## Slice 11: Review workflow, S1 gate, review screen (milestone 6)

- **Status:** done on branch `feat/review-workflow`. [Evidence](../evidence/review-v1.md); [ADR 0012](decisions/0012-review-workflow-and-autonomy-gate.md); [ADR 0013](decisions/0013-workflow-runs-in-a-linux-container.md).
- **User outcome:** the reviewer works through a queue. Each invoice shows:
  - the page, with every key field boxed;
  - why it was flagged, in words;
  - for a copy or a double bill, the earlier invoice beside it.

  The reviewer corrects fields (each correction becomes a label), then approves or holds. Every approval goes through S1's policy gate and is recorded in its audit log.
- **Built:**
  - S1 v1.0.0 adopted by `copier update`;
  - `workflow.py` (LangGraph with a SQLite checkpointer);
  - `review_api.py` (FastAPI, local only), `review_server.py` and `ui/` (React);
  - `redact.py`;
  - `decide(confirmed=…)` and `Ledger.revise`;
  - a dev Docker stage and the Compose services.
- **Numbers (32 real pages):**
  - 4 of 4 history errors flagged and routed to the duplicate override;
  - 3 of 3 repeated files skipped;
  - 22 of 25 correct pages accepted.
- **Pattern:**
  - Each run is keyed by the file's hash, so a pending review survives a restart.
  - The gate binds an approval to its exact arguments.
  - A correction rejects the old action and requests a new one, so the reviewer approves exactly what they last saw.
- **Found:**
  - Smart App Control blocks LangGraph's `meteorjson` on Windows, so the workflow runs in Linux.
  - The fresh security review caught six robustness gaps, including a decision not bound to the request on screen.
  - Looking at the screen showed that the override was the prominent button on a flagged duplicate. Hold is now primary.

## Slice 12: Bounded recovery by fixed rules (milestone 7)

- **Status:** done on branch `feat/recovery-agent`. [Evidence](../evidence/recovery-v1.md); [ADR 0014](decisions/0014-bounded-recovery-by-fixed-rules.md).
- **User outcome:** fewer doubtful invoices reach the reviewer. Before review, the checker re-reads a doubtful page itself, in up to three read-only steps. The screen says what it re-read. A recovered invoice still waits for the reviewer's approval.
- **Built:**
  - `recovery.py` (fixed-rule planner, three tools, a step limit);
  - `regions.py` (OCR and vision on an enlarged crop, with boxes mapped back to the page);
  - `labelled_lines` and `printed_amounts` in `reconcile`;
  - a `recover` node in the workflow, recorded through the gate as `recover_reading` (Tier 1);
  - the recovery note on the review screen.
- **Numbers (85 eligible held-out pages):**
  - 19 of 39 correct pages resolved: 14 reviews and 5 false arithmetic flags;
  - 0 of 46 erroneous pages cleared;
  - median 45 s added per page, on a shared GPU.
- **Pattern:**
  - Recovery may only turn a doubt into "accept" when the checks pass and OCR backs every amount it used.
  - The vendor lookup adopts only a name OCR reads on the page.
  - History flags are out of scope.
- **Found:**
  - Most of the false flags left are `tax_mismatch`, where both readers agree, so re-reading cannot fix them. The cause was later found to be misread tax marks (ADR 0018).
  - Recovery fixes misreadings only. Jon added the other case: a real error in an invoice is returned to the vendor with a reason ([ADR 0015](decisions/0015-return-to-vendor.md)). Its reissue is linked, not flagged as a reused number. Recovery says "the invoice itself looks wrong" on 28 of 46 erroneous pages and on no correct ones.
  - The fresh security review showed that the first guard let a second reading bend an unchecked value, such as a unit price, to clear a real error, and that the vendor lookup matched a known name inside a longer one. Both are fixed: OCR must now back every value a second reading changes. The same 19 pages are still resolved.

## Slice 13: Clean list and approval-fatigue seeding (milestone 8, part 1)

- **Status:** done on branch `feat/batch-lane-and-seeding`. [Evidence](../evidence/batch-lane-v1.md); [ADR 0016](decisions/0016-clean-invoices-in-a-batch-lane.md).
- **User outcome:** the reviewer's queue holds only invoices with something to look at. Clean ones wait in their own list, which a person approves in one action after taking out any that look wrong.
- **Built:**
  - a `lane` on each waiting invoice, `clean()`, `take_out` and an all-or-nothing `approve_batch` in the workflow;
  - `plant`, which puts known-bad pages in the clean list as gate-seeded requests that never enter the ledger and are never executed;
  - the clean-list endpoints, and a list that shows only vendor, number and total;
  - the clean list, take-out button and planted-invoice notices on the screen.
- **Pattern:** planting is trusted operator code, never the API. A planted page is told apart only after it is decided.
- **Found:** the first live run hit a race: the server and `plant` upgraded the workbench at once. The upgrade now takes the write lock first.

## Slice 14: Milestone 8 evidence: precision at 5%, batch, runbooks, k3d, FATURA, DSPy

- **Status:** on branch `feat/milestone-8-evidence`.
- **Evidence:** [precision at 5%](../evidence/precision-at-5.md), [50-invoice batch](../evidence/batch-50.md), [k3d](../evidence/k3d-v1.md), [FATURA](../evidence/fatura-v1.md), [DSPy](../evidence/dspy-v1.md), runbooks in [docs/runbooks](runbooks/).
- **Numbers:**
  - Flag precision at 5% errors: 41.3% → 50.2% after recovery. No erroneous invoice was accepted.
  - The 50-invoice batch: 3 of 3 errors flagged by the right check, 3 false alarms (all `tax_mismatch`).
  - FATURA: 97.0% of key fields on unseen layouts, against 99.0% on ours. Totals are weakest at 92.5%.
  - DSPy against the hand-written prompt: 89–91% of fields against 97.1%. The optimizer kept its seed both times, and with identical wording DSPy's adapter lost 6.7 points, mostly on amounts. The hand-written prompt with Instructor stays.
- **Built:**
  - a stopped run now resumes when its page is sent again;
  - the `backlog` command;
  - a runtime image that serves the API, a screen image (nginx), and a Helm chart for k3d;
  - configurable screen origins, and k3d's host alias for Ollama.
- **Found:**
  - A page whose intake crashed partway stayed stuck for good. Found by writing the A.7 runbook.
  - Routing compared vendor names with case, while the check did not. Found by the batch: 13 of 44 accepted invoices missed the clean list.
  - DSPy, like LangGraph, is blocked on Windows by Smart App Control, so it runs in the container.

## Slice 15: The money limits become operator settings

- **Status:** on branch `feat/workflow-settings-file`. [ADR 0017](decisions/0017-money-limits-in-a-settings-file.md).
- **Built:**
  - `config/limits.json` with `limits.py`, which refuses a bad file at start;
  - the server routes by the file it is pointed at (`LIMITS_FILE`);
  - `GET /api/limits`, shown read-only on the review screen;
  - Helm values rendered into a ConfigMap; a change restarts the API.
- **Checked on k3d:**
  - With a $500 limit set through Helm, the API reported it.
  - A clean-list limit above the large-payment one crash-looped the API, with the reason in its log.
  - Helm reuses the last values when none are given, so restoring the defaults needed `--reset-values` (in the k3d runbook).

## Slice 16: Gaps found by a code audit

- **Status:** done. [ADR 0019](decisions/0019-confidence-is-shown-not-a-gate.md).
- **Where it came from:** a read of the code against the docs in another session. Each gap was confirmed with a failing test first.
- **Fixed:**
  - a possible duplicate resting on an unconfirmed value was hidden from the reviewer;
  - one failing page stopped the whole intake;
  - an approval whose result could not be saved left the invoice awaiting review for good;
  - nothing checked the workflow's own audit log;
  - blocked invoices were in no list;
  - the 0.95 confidence threshold could never act, so it is gone.
- **Pattern:** anything not finished is in a list with its reason. The policy gate still grants each action once; finishing saves what it granted.

## Slice 17: Amounts nothing accounts for

- **Status:** done. [ADR 0020](decisions/0020-unused-amounts-go-to-review.md).
- **Where it came from:** Jon asked whether a fixed list of fields misses what real invoices print: earlier balances, commissions, gross and net. A [trial](../evidence/other-amounts-v1.md) showed that it does.
- **Built:** an amount OCR reads that the reading does not use sends the invoice to review, and the screen shows it with its label.
- **Also fixed:** a total labelled "Net due", "Total due" or "Payment due" was thrown away, because "due" always counted as a due-date label. It now fits a date or a total.

## Open questions

| Question | What depends on it | Owner / revisit trigger |
|---|---|---|
| Ground-truth JSON schema freeze (split already frozen by ADR 0007) | Project 06 data contract | Before Project 06 starts |
| OCR engine bake-off on noisy and held-out layouts | Reader selection beyond this pilot baseline | Revisit after generator v1 expands the corpus |

## Slice 18: Reviewer settings and line corrections

- **Status:** done. [ADR 0021](decisions/0021-vendor-settings-in-the-app.md).
- **Line corrections:** a reviewer can correct each line's quantity, unit price, amount and tax mark. Each correction is a label, and the page is checked again.
- **Payment terms:** when the page prints "Net N" and the due date is not N days after the issue date, the invoice goes to review. It never flags, because vendors move due dates for weekends and agreements. On 590 saved readings, OCR read the terms on all 488 pages that print them, and the check raised no false doubts. None of those pages has terms that disagree with its due date, so only unit tests show it catching one.
- **Vendors and billing cycles:** edited in the app, with a record of each change.

## Slice 19: No invoice is lost

- **Status:** done. [ADR 0022](decisions/0022-no-invoice-is-lost.md).
- **Held invoices** are listed and can be put back in review. Blocked ones can be sent again.
- **Files the intake does not read** are listed with the reason, as are pages a killed intake never reached.
- **Stopped runs carry on** when the server starts and after each intake, and an interrupted correction, return or decision finishes as the reviewer asked.
- **Evidence:** `tests/test_no_invoice_lost.py` kills the process before every lasting write. Claims also held between two containers on the Windows folder, and ended when one was killed.

## Decision index

| ADR | Decision | State | Relevant slices |
|---|---|---|---|
| Series ADR 0005 | Own synthetic invoice data with held-out templates | Accepted | 1 onward |
| Series ADR 0009 | Local-first project | Accepted | All |
| Series ADR 0010 | Risk-tiered autonomy | Accepted; money workflow awaits S1-04 | 6 onward |
| Series ADR 0012 | Zero incremental spend | Accepted | All |
| Project ADR 0001 | Modular monolith | Accepted | All |
| Project ADR 0002 | Tesseract pilot baseline | Superseded by ADR 0004 | 2 |
| Project ADR 0003 | Small local pilot first | Accepted | 1–2 |
| Project ADR 0004 | RapidOCR + ONNX Runtime | Accepted for pilot; supersedes 0002 | 2 |
| Project ADR 0005 | 24-template catalog with separate clarity and scan factors | Accepted | 1, 3 |
| Project ADR 0006 | Seeded Pillow scan transforms instead of Augraphy | Accepted | 3 |
| Project ADR 0007 | Freeze the template split for Project 06 | Accepted | 4 onward |
| Project ADR 0008 | Keep RapidOCR after the OCR bake-off | Accepted | 5 onward |
| Project ADR 0009 | Qwen3-VL 4B Instruct as the local vision model | Accepted | 6 onward |
| Project ADR 0010 | SQLite ledger, history checks, separate history corpus | Accepted | 9 onward |
| Project ADR 0011 | Reader disagreement as a reason; confidence calibrated on status | Accepted | 10 onward |
| Project ADR 0012 | LangGraph review workflow, FastAPI + React, S1 gate, one human reviewer | Accepted | 11 onward |
| Project ADR 0013 | Workflow and API run in a Linux container (Smart App Control) | Accepted | 11 onward |
| Project ADR 0014 | Bounded recovery chosen by fixed rules; at most 3 read-only steps | Accepted | 12 onward |
| Project ADR 0015 | Return to vendor: a reviewer outcome for an invoice that is itself wrong | Accepted | 12 onward |
| Project ADR 0016 | Clean invoices go to a batch lane a person approves; no auto-approval in the demo | Accepted | 13 onward |
| Project ADR 0017 | The money limits live in a settings file the reviewer cannot change | Accepted | 15 onward |
| Project ADR 0018 | A tax that fits a misread mark goes to review, not flag | Accepted | 2026-12-29 fixes |
| Project ADR 0019 | Confidence is shown to the reviewer, not used as a gate | Accepted | 16 |
| Project ADR 0020 | An amount the reading does not use goes to review | Accepted | 17 |
| Project ADR 0021 | The reviewer edits vendors and billing cycles in the app | Accepted | 18 |
| Project ADR 0022 | No invoice is lost, and each takes effect once | Accepted | 19 |

