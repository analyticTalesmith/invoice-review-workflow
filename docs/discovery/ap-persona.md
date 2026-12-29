# Discovery: assumed AP persona and process map

**Method:** research persona (no AP users to interview). Everything here is an **assumption** drawn from public accounts-payable material, not user research. Stories derived from it are labeled "builder as primary user".

## Persona and controls

There are no AP users to interview. Treat this persona and process map as hypotheses, not user research: a small-business AP clerk receives vendor invoices, checks the supplier and amounts, matches a purchase order and receipt when those records exist, records an invoice once, and routes mismatches to an authorized reviewer. Non-PO costs such as rent or utilities may instead be checked against contract terms. Duplicate prevention and separation of invoice handling from payment authorization are assumed control needs. Generator v1 models only invoice fields and deterministic arithmetic errors; it does not claim to model purchase-order matching, receipt verification, tax compliance, vendor onboarding, or payment release.

Sources for these assumptions:

- [UK government procure-to-pay controls](https://www.gov.uk/government/publications/help-with-vat-compliance-controls-guidelines-for-compliance-gfc8/procure-to-pay-part-4) describes invoice recording once, two- or three-way matching, non-PO contract matching, and exception escalation.
- [GAO/CIGIE Financial Audit Manual, approval and segregation controls](https://www.gao.gov/assets/830/826085.pdf#page=226) describes authorized transaction approval, exception review, master-file checks, and matching purchase orders, receipt reports, and invoices.
- [Microsoft Dynamics 365 invoice matching overview](https://learn.microsoft.com/en-us/dynamics365/finance/accounts-payable/accounts-payable-invoice-matching) describes matching vendor invoices, purchase orders, and product receipts and routing discrepancies according to tolerances.

The acceptance journeys in [cards/README.md](../cards/README.md) are written for the builder using synthetic fixtures. Revisit the persona assumptions if an AP practitioner becomes available.

## Process map (assumed)

| Step | What the clerk does | Control it supports | Where this project models it |
|---|---|---|---|
| 1. Receive | Invoice arrives by email, upload or post | Record each invoice once | Ingestion port, watched folder first (milestone 6); idempotency keys |
| 2. Capture | Key in supplier, number, dates, lines, tax, total | Accurate master data | OCR + typed extraction with evidence regions (milestone 2) |
| 3. Check | Recompute lines, tax and total; check dates and supplier | Arithmetic and reference checks | Deterministic checks (`checks.py`, milestone 3) |
| 4. Match | Two- or three-way match against PO and receipt where they exist; contract terms for non-PO costs | Matching within tolerances | Not modelled in v1 (generator spec: no PO matching) |
| 5. History | Look for duplicates, double billing, recurring-charge anomalies | Duplicate-payment prevention | Ledger and history checks (milestone 4) |
| 6. Route | Approve within authority, or send exceptions to an authorized reviewer | Approval thresholds; segregation of duties | Review interrupt and autonomy tiers (milestone 6, ADR 0010) |

**Unsourced assumption:** approval authority is tiered by amount (for example, a clerk approves small invoices and a manager approves above a threshold). None of the three sources above sets specific amounts. This project's thresholds are user-set configuration, not a claim about real practice.
