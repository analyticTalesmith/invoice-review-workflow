# Evidence: reader disagreement, calibration and the clarity × scan heatmap (milestone 5)

**Date:** 2026-12-14. **Corpus:** `invoice-generator-v1.2` (990 invoices, all clarity tiers and scan levels). **Decision:** [ADR 0011](../docs/decisions/0011-reader-disagreement-and-calibrated-confidence.md).

**Method:** no page was read again.

- **Readings:** everything comes from the cached milestone 3 readings (RapidOCR + `qwen3-vl:4b-instruct`).
- **Fitting:** field confidence was fitted on the 134 cached dev pages.
- **Measuring:** it was measured on the test split plus held-out templates (456 pages, 3,192 key-field readings), which were run once for milestone 3 (ADR 0007).
- **Verdicts:** re-scored with this milestone's code from the same cache.
- **Runs:** `spikes/checks-eval/run.py <corpus> <checks> report`, then `spikes/calibration-eval/run.py <corpus> <checks> <out>` and `charts.py`.
- **Data:** [`calibration-v1/summary.json`](calibration-v1/summary.json).

## Headline

- **Clarity drives accuracy; scan noise barely moves it.**
  - Key fields are read right on 97.1–99.3% of fields in every cell.
  - Invoices handled right (an erroneous one not accepted, a correct one accepted) fall from 94–100% on clean and typical layouts to 74–88% on muddled ones. No erroneous invoice is accepted in any cell.
- **The confidence is calibrated.** Expected calibration error is 0.003 per field and 0.026 per invoice.
  - Fields OCR confirms: predicted right 99.78% of the time, observed 99.74% (3,119 fields).
  - Unconfirmed fields: under-predicted, 25% against 36% observed (61 fields).
- **Two-reader disagreement:** 9 fields on 7 pages. OCR held the printed amount on 5, the vision model on 4.
  - **One false flag avoided:** a correct invoice whose subtotal and total lost a leading "1" in the vision reading was flagged as missing its total. It now goes to review as a disagreement.
  - Flag precision at a 5% error rate rises from 41.6% to 42.9%.

## Heatmap: clarity × scan quality

![Two heatmaps by clarity and scan quality: key fields read right, and invoices handled right](calibration-v1/heatmap.svg)

Key fields read right (7 per page; vendor, tax ID, number, two dates, subtotal, total):

| Clarity | scan: none | scan: light | scan: heavy |
|---|---|---|---|
| clean | 98.7% (366/371) | 98.7% (380/385) | 99.0% (381/385) |
| typical | 99.2% (382/385) | 98.6% (345/350) | 98.5% (400/406) |
| muddled | 97.1% (340/350) | 99.3% (278/280) | 97.5% (273/280) |

Invoices handled right (erroneous: not accepted; correct: accepted):

| Clarity | scan: none | scan: light | scan: heavy |
|---|---|---|---|
| clean | 94.3% (50/53) | 98.2% (54/55) | 96.4% (53/55) |
| typical | 94.5% (52/55) | 100.0% (50/50) | 94.8% (55/58) |
| muddled | 74.0% (37/50) | 75.0% (30/40) | 87.5% (35/40) |

- **Reading:** heavy scan damage (rotation, blur, stains, fold shadows) costs at most about a point of key-field accuracy at any clarity.
- **Muddled losses:** they come from line items and tax marks, which the key-field score does not cover. Every miss in the muddled row is a correct invoice falsely flagged or sent to review. The milestone 3 evidence traces most of them to the held-out carbon layout.
- **Domain:** the colour domain is fixed at 70–100% on both panels, so the two can be compared.

## Calibration

![Reliability diagram: predicted confidence against observed accuracy, per key field and per invoice](calibration-v1/reliability.svg)

Fitted on dev (938 key-field readings), with add-one smoothing:

| Status | Dev: right / readings | Fitted confidence | Report: right / readings | Observed |
|---|---|---|---|---|
| confirmed by OCR | 920 / 921 | 99.78% | 3,111 / 3,119 | 99.74% |
| unconfirmed | 2 / 10 | 25.0% | 22 / 61 | 36.1% |
| absent (not printed, per the vision model) | 7 / 7 | 88.9% | 12 / 12 | 100% |

Per invoice (the product of its seven field confidences, against "all seven right"):

| Predicted bin | Invoices | Mean predicted | Observed |
|---|---|---|---|
| 0–10% | 5 | 5.3% | 20.0% |
| 20–30% | 50 | 24.7% | 40.0% |
| 80–90% | 12 | 87.7% | 100% |
| 90–100% | 389 | 98.5% | 97.9% |

- **Top bin:** this is where an auto-approval threshold would sit (tier 2, series ADR 0010). Its slight over-confidence (98.5% predicted, 97.9% observed) is the independence assumption: fields fail together on a hard page.
- **Low bins:** they under-predict, because 10 unconfirmed dev fields gave a pessimistic rate. Refitting on more dev pages would narrow that; it would not change which invoices go to review.
- **Reasons for an unconfirmed field (report set):**
  - not read by OCR: 40;
  - readers disagree: 9;
  - looks like an address: 8;
  - labelled for another field: 4.

## Reader disagreement

| Page | Field | Vision | OCR | Printed | Right | Verdict |
|---|---|---|---|---|---|---|
| inv-000503 | subtotal, total | $14,407.18, $14,653.76 | $4,119.50, $4,407.18 | $4,119.50, $4,407.18 | OCR | flag (an injected error) |
| inv-000524 | subtotal, total | $130.16, $183.79 | $1,130.16, $1,183.79 | $1,130.16, $1,183.79 | OCR | **review** (was a false missing-total flag) |
| inv-000865 | subtotal | $149.59 | $2,149.59 | $2,149.59 | OCR | review |
| inv-000409, 543, 762, 964 | subtotal | right | the leading digits only ($4.06 for $4,065.96) | | vision | flag, for other checks |

- **Coverage:** disagreement is detected for the subtotal and total only (ADR 0011). Dates and identifiers still show as "not read by OCR".
- **Side effect:** the disagreement rule changes two milestone 3 report verdicts. Both are recorded here; the [milestone 3 evidence](checks-v1.md) stays as run.
  - inv-000503: still flagged, now without a wrong missing-total reason.
  - inv-000524: false flag → review.

## What this does not show

- Calibration on pages unlike the corpus: the rates are fitted to this generator's layouts and the 4B reader.
- Field-level confidence for line items, taxes, shipping and discount: the arithmetic checks catch those errors, but no confidence is attached to them.
- A tuned auto-approval threshold: that belongs to the workflow (milestone 6), with this calibration as its input.
