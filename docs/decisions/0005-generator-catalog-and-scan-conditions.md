# ADR 0005: Build the invoice catalog across layout and scan conditions

- **State:** accepted
- **Date:** 2026-12-13
- **Applies to:** synthetic invoice generator v1
- **Series reference:** DR 0005 and the generator spec

## Context

The 20-page clean OCR pilot proves the local path works on the simplest condition. The next generator increment needs realistic but controlled variety for field extraction and deterministic checks, while preserving the modular monolith and Project 06's held-out-template boundary. Jon requested a 24-template catalog, supplier and bill-to addresses, ship-to for physical goods, optional invoice copy/details, and noisier invoices.

## Decision

Represent layout clarity (clean, typical, muddled) and scan quality (none, light, heavy) as separate factors. Build 24 stable template configurations (eight per clarity tier) with eight held-out templates distributed 3 clean, 3 typical, 2 muddled; keep the remaining 16 in dev. The local demonstration batch has ten invoices per clarity × scan cell: six correct and four with one arithmetic error.

Every invoice has a fictional supplier business address and a bill-to address. Ship-to is present only for physical-goods invoices. Payment terms, purchase-order references, remittance contact, legal/return copy, and slogans vary as optional details. Use synthetic/local contacts and never generate bank or card numbers. HTML and PDF represent clean source documents; none/light/heavy scan transforms apply to PNG after rendering. Ground-truth regions describe the resulting PNG.

## Alternatives considered

- **Keep only the 20 clean pilot:** fastest, but gives no coverage of realistic layout or scan variation.
- **Use a 24-template catalog but keep every generated image clean:** supports template diversity, but fails to measure the scan-quality factor in DR 0005.
- **Combine layout clutter and scan damage into one difficulty label:** cheaper to configure, but cannot show whether extraction failures come from content placement or image degradation.
- **Separate clarity and scan factors (chosen):** supports a compact 3 × 3 measurement matrix and clear attribution. The 90-item batch is still a demonstration; it is not the approximately 1,000-invoice acceptance corpus.

## Consequences

- The original 20-invoice clean batch remains a stable OCR regression set.
- Ground truth will contain supplier/customer address and optional-detail fields even where the pilot OCR parser does not yet extract them.
- A 90-page run covers every clarity × scan cell but is not enough to claim real-world accuracy.
- Augmented invoice copy remains synthetic. Real tax/legal compliance and real-address validity are outside this generator's claim.
- Full visual review (20 pages per clarity tier) must precede visual acceptance claims.

## Revisit when

The 90-item batch reveals that conditions are too sparse for the desired comparison, or Project 06 begins and requires a migration to template IDs or split membership.
