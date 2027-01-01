# Decision log

Dated record of decisions made while building. Architectural choices also get an ADR in `docs/decisions/`.

| Date | Decision | By | Record |
|---|---|---|---|
| 2026-12-13 | Commit spike code and report only; keep spike sample outputs out of git | Jon | `.gitignore`; commit `chore(spikes)` |
| 2026-12-13 | Private remote `analyticTalesmith/invoice-processing`; Actions disabled; Dependabot alerts, security updates and version updates off until the repo goes public | Jon (series rule), applied by Claude | Repo settings; `.github/dependabot.yml.disabled` |
| 2026-12-13 | Held-out templates use base layouts no dev template uses (ledger, sidebar, carbon); split frozen | Proposed by Claude, frozen by Jon | [ADR 0007](../docs/decisions/0007-freeze-template-split.md); `tests/test_template_split.py` |
| 2026-12-13 | Scan damage via seeded Pillow transforms instead of Augraphy | Claude | [ADR 0006](../docs/decisions/0006-pillow-scan-transforms.md) |
| 2026-12-13 | Python 3.14 everywhere (venv, pyright, CI, Docker) because the pilot was measured on 3.14.7 | Claude (small, reversible) | commit `build: align Python 3.14` |
| 2026-12-13 | Remove unfilled S1 placeholder docs; `docs/README.md` is the single dossier; persona lives in `docs/discovery/` | Claude (brief step 3) | commit `docs: keep one dossier` |
| 2026-12-13 | Every fifth dev-template invoice per cell is `test`; 06 trains on `dev` only | Claude, within the approved freeze | ADR 0007 |
| 2026-12-13 | Spec-scale corpus: 990 invoices with all non-history error types; truth schema extended (tax categories, credit notes, received date, vendor tax ID), not frozen | Claude | Card 03-01 |
| 2026-12-13 | Keep RapidOCR after the bake-off; Tesseract dropped; docTR not run (blocked by host policy) | Jon scoped engines; Claude decided on measurement | [ADR 0008](../docs/decisions/0008-ocr-engine-bakeoff.md) |
| 2026-12-13 | Lock in RapidOCR; no docTR run — two-way door, evidence past ~70%, cost outweighs a 1–2 point gain | Jon | ADR 0008 |
| 2026-12-13 | Vision model: qwen3-vl:4b-instruct via Instructor and local Ollama; no hosted model | Jon approved downloads and the swap; Claude chose on measurement under Jon's 70% rule | [ADR 0009](../docs/decisions/0009-local-vision-model.md) |
| 2026-12-13 | Score vendor names case-insensitively (CSS uppercase on the ledger layout; vendor matching ignores case) | Claude | evidence/extraction-v1.md |
| 2026-12-14 | Drop the letter-O malformed tax ID; a misplaced hyphen replaces it (generator v1.2) | Jon | evidence/extraction-v1.md |
| 2026-12-14 | Vision reading returns quantity as an integer and amounts as numbers, not as printed text (the 4B model dropped printed 1s and unsigned amounts as text) | Claude, measured on dev pages, under Jon's 70% rule | evidence/checks-v1.md |
| 2026-12-14 | Verdict rules: a total OCR cannot find counts as not printed; a failed check on a value OCR did not confirm goes to review, not flag; a tax's category comes from its label | Claude | evidence/checks-v1.md |
| 2026-12-14 | Stop tuning on dev and run the report sets once at 69/76 correct accepted, 0 errors accepted (remaining false flags are model misreads) | Claude, under Jon's 70% rule | evidence/checks-v1.md |
| 2026-12-14 | Ledger in SQLite (built-in `sqlite3`), keyed by file SHA-256; history checks for copies, reused numbers, double billing and recurring anomalies; recurring vendors known from the vendor list | Claude, under Jon's 70% rule | [ADR 0010](../docs/decisions/0010-ledger-and-history-checks.md) |
| 2026-12-14 | History cases go in a separate 323-invoice sequence corpus (seed 410); the v1 corpora stay byte-identical (pinned by a test) | Claude | ADR 0010; `tests/test_generator_history.py` |
| 2026-12-14 | Rules built against the history corpus truth; the reading run is done once over the whole corpus and reported by split, with no tuning on reads | Claude | ADR 0010 |
| 2026-12-14 | After the reading run: double billing also matches on arrival date (within 45 days), and history checks run on pages whose arithmetic cannot run; both disclosed, with as-run and fixed results | Claude, under Jon's 70% rule | evidence/history-v1.md; ADR 0010 |
| 2026-12-14 | Keep the milestone 3 evidence as run; note that the milestone 4 change moves two reused-number pages from review to a correct flag | Claude | evidence/history-v1.md |
| 2026-12-14 | Reader disagreement on subtotal and total is a named review reason with both values; a disputed total is not treated as missing | Claude, under Jon's 70% rule | [ADR 0011](../docs/decisions/0011-reader-disagreement-and-calibrated-confidence.md) |
| 2026-12-14 | Field confidence = dev-set accuracy by OCR status (add-one smoothing); invoice confidence = product over key fields; measured on the report set from cached readings | Claude | ADR 0011; evidence/calibration-v1.md |
| 2026-12-14 | Heatmap colour domain fixed at 70–100% for both panels so they compare | Claude | evidence/calibration-v1.md |
| 2026-12-14 | Milestone 6: adopt S1 v1.0.0 by `copier update`; LangGraph + SQLite checkpointer; FastAPI + React review screen; new dependencies approved | Jon | [ADR 0012](../docs/decisions/0012-review-workflow-and-autonomy-gate.md) |
| 2026-12-14 | One human reviewer for every gated action; the two-reviewer (tier 4) design is dropped, so large payments and duplicate overrides are tier 3 in this project. Departs from series ADR 0010; to be recorded in the series folder by Jon | Jon | ADR 0012 |
| 2026-12-14 | Run the LangGraph workflow, API and their tests in a Linux container; keep Smart App Control on | Jon ("I would REALLY like to learn LangGraph") | [ADR 0013](../docs/decisions/0013-workflow-runs-in-a-linux-container.md) |
| 2026-12-14 | Fix six security-review findings now (request binding, typed corrections, name collisions, no auto-approval after a correction, reviewer start check, label read value); park five in the inbox | Claude | evidence/review-v1.md |
| 2026-12-14 | On a flagged invoice, Hold is the primary button and the approve/override action is secondary | Claude, after looking at the screen | evidence/review-v1.md |
| 2026-12-14 | Milestone 7: fixed rules choose the recovery steps (not a model); at most 3 read-only steps | Jon | [ADR 0014](../docs/decisions/0014-bounded-recovery-by-fixed-rules.md) |
| 2026-12-14 | Recovery may clear only reviews and arithmetic flags; history flags are never touched, and a recovered page never auto-approves | Jon | ADR 0014 |
| 2026-12-14 | Fix all five security-review findings on recovery now, including the stricter guard, rather than excluding line-amount flags from recovery; park two in the inbox | Claude | ADR 0014 as-built note |
| 2026-12-14 | Add "return to vendor": an invoice with a real error is rejected, recorded with a reason through the gate, and marked in the ledger; its reissue is linked, not flagged | Jon ("add the return to vendor outcome") | [ADR 0015](../docs/decisions/0015-return-to-vendor.md) |
| 2026-12-14 | Recovery says "the invoice itself looks wrong" only for non-tax arithmetic, since tax-only cases accused 8 correct invoices | Claude | evidence/recovery-v1.md |
| 2026-12-14 | Clean invoices go to a "clean, ready to approve" list a person approves as a batch; flagged ones keep full review; no auto-approval or consent path in the demo | Jon (chose the one-click lane) | [ADR 0016](../docs/decisions/0016-clean-invoices-in-a-batch-lane.md) |
| 2026-12-14 | Precision at 5% errors is computed from per-class verdict rates of the cached report-set runs, with recovery's verdicts applied, instead of a new run | Claude | evidence/precision-at-5.md |
| 2026-12-14 | The DSPy arm optimizes instructions only, no few-shot demos: an image demo does not fit the 4,096-token context next to the page | Claude | spikes/dspy-eval/run.py |
| 2026-12-14 | Keep the hand-written prompt with Instructor; DSPy stays an experiment | Claude, on measurement (evidence/dspy-v1.md) | evidence/dspy-v1.md |
| 2026-12-15 | The clean-list limit and the large-payment threshold move to config/limits.json, read at start and shown read-only on the screen | Jon (chose the settings file) | [ADR 0017](../docs/decisions/0017-money-limits-in-a-settings-file.md) |
| 2026-12-29 | A wrong tax that one misread mark explains goes to review, not flag, and never to accept | Claude; accepted by Jon 2026-12-30 | [ADR 0018](../docs/decisions/0018-misread-tax-marks-go-to-review.md) |
| 2026-12-29 | A vendor name is confirmed only by a whole printed line, in the first comparison as in recovery | Claude (Jon asked for the fix) | evidence/precision-at-5.md |
| 2026-12-31 | Remove the 0.95 confidence threshold, which no accepted invoice could fail, instead of refining the score | Claude; accepted by Jon 2026-12-31 | [ADR 0019](../docs/decisions/0019-confidence-is-shown-not-a-gate.md) |
| 2026-12-31 | A possible duplicate on an unconfirmed value stays a review, but needs the duplicate override to approve | Claude | [ADR 0010](../docs/decisions/0010-ledger-and-history-checks.md) note |
| 2026-12-31 | Every test and the type check move to a Linux test image, after Smart App Control blocked the project's Python; it stays on | Jon | [ADR 0013](../docs/decisions/0013-workflow-runs-in-a-linux-container.md) note |
| 2026-12-31 | An amount on the page that the reading does not use sends the invoice to review, instead of asking the model for more fields | Jon | [ADR 0020](../docs/decisions/0020-unused-amounts-go-to-review.md) |
| 2026-12-31 | The reviewer edits vendors and billing cycles in the app; the money limits stay read-only | Jon | [ADR 0021](../docs/decisions/0021-vendor-settings-in-the-app.md) |
| 2026-12-31 | Reviewers can correct line items and tax marks, not only the seven key fields | Jon | [Journal, slice 18](../docs/architecture-journal.md) |
| 2026-12-31 | Compare the due date with the printed payment terms; a mismatch means review, not a flag | Jon chose the check; review rather than flag was the build's choice | [Journal, slice 18](../docs/architecture-journal.md) |
| 2027-01-01 | No invoice is lost, and each takes effect exactly once | Jon set the requirement and accepted how it is met | [ADR 0022](../docs/decisions/0022-no-invoice-is-lost.md) |
