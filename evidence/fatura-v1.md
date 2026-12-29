# FATURA outside check (milestone 8)

**Date:** 2026-12-14. **Reader:** `qwen3-vl:4b-instruct` with the production prompt (`vision.py`), unchanged. **Run:** `spikes/fatura-check/run.py` → [results.json](fatura-v1/results.json).

**Data:** FATURA, Limam, Dhiaf and Kessentini, "FATURA: A Multi-Layout Invoice Image Dataset for Document Analysis and Understanding" (arXiv:2311.11856), Zenodo [10.5281/zenodo.8261508](https://doi.org/10.5281/zenodo.8261508), licensed **CC BY 4.0**. The archive's MD5 matched the record. These are 10,000 invoice images on 50 templates that neither our generator nor any of our choices ever saw. The images are not in this repository; [results.json](fatura-v1/results.json) holds only the annotated values we scored against.

## Why extraction only

FATURA's amounts are random: in the first file opened, the total is below its subtotal. Its invoices cannot test the checks, only reading (series ADR 0005).

## Method

- **Pages:** 2 per template, 100 in all, drawn with a fixed seed.
- **Fields:** vendor, invoice number, issue date, due date, subtotal and total, each scored only where the template annotates it, which gives 460 fields. This is milestone 2's rule: vendor without case, invoice number without its printed label, dates as YYYY-MM-DD, amounts in cents.
- **Vision model only.** Our OCR cross-check, which marks a value it cannot find on the page as unconfirmed, was not run here, so these are raw readings.

## Result

| | FATURA (unseen, real-style layouts) | Our clean tier, held-out templates (milestone 2) |
|---|---|---|
| Key fields correct | **97.0%** (446 / 460; 95% interval 95.0–98.2%) | 99.0% (852 / 861) |
| Failed replies | 0 of 100 | 0 |
| Median seconds per page | 3.2 | 2.7 |

| Field | Correct | Accuracy |
|---|---|---|
| Subtotal | 68 / 68 | 100% |
| Invoice number | 87 / 88 | 98.9% |
| Due date | 57 / 58 | 98.3% |
| Issue date | 96 / 98 | 98.0% |
| Vendor name | 64 / 68 | 94.1% |
| Total | 74 / 80 | **92.5%** |

## What goes wrong (14 fields)

- **Totals (6):** two are near misses: transposed digits (1,131.03 read as 1,113.03) and wrong cents (693.27 read as 693.80). The other four are a different amount altogether: 581.79 clearly printed was read as 259.57.
- **Years "corrected" toward the present (3):** 2012-08-20 read as 2026-08-20; 2014 read as 2024; 2012 read as 2014. FATURA's dates span decades. Our prompt and pages are all recent, and the model leans on that.
- **Vendor name (4):** on two templates the seller's name sits in a logo, or sits apart from the other seller details. The model returned nothing, or read other text.
- **A clearly printed invoice ID returned as null (1).**

## What it means

- **The gap from our synthetic pages is small, about 2 points,** and is concentrated in totals and old dates. ADR 0005's synthetic-data choice holds up for reading.
- **Totals are where the risk is.** A misread total is a money error. In the product, the OCR cross-check would mark 259.57 unconfirmed, since it is not printed, and send the page to review. A transposed total that is also printed elsewhere would get through, and only the arithmetic checks would stop it, which FATURA's random amounts cannot test.
- **Old dates would show up as `issue_in_future`** only if the model pushed them past the arrival date. Here it pulled them toward the present instead. Real archives with old invoices would need the prompt to stop assuming recent years.

## Limits

- 100 pages, 2 per template: wide per-field intervals (total: 85–97%).
- Vision only. With OCR, the product's confirmed-field accuracy on FATURA is not measured.
- FATURA is itself generated from templates, cleaner than real scans.
