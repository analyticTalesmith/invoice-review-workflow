# ADR 0003: Prove the clean path with a small pilot first

- **State:** accepted
- **Date:** 2026-12-12
- **Applies to:** Project 03 generator and classifier learning sequence

## Context

Jon chose to try a small version of the generator spec before spending the time and local usage needed for a larger, more complex build. The project still needs a meaningful exercise of rendering, ground truth, OCR evidence, and deterministic checks.

## Decision

Build a 20-invoice clean pilot across four clearly labeled pilot layouts: 12 arithmetic-consistent invoices (including six exact half-cent tax cases) and eight with one +100-cent total error. Keep pilot artifacts and results distinct from the final generator v1 contract and Project 06 dataset split.

## Alternatives considered

- **Build the full 1,000-invoice, 24-template generator first:** more complete coverage, but higher local time and usage before proving the basic path.
- **Use only static OCR fixtures:** fastest, but would not exercise rendered page images and evidence geometry.
- **Small rendered pilot (chosen):** tests the core end-to-end seams at low local cost; it cannot establish broad OCR performance, template generalization, or throughput.

## Consequences

- A passing pilot is evidence for this small clean path only.
- The pilot split must not be used as the final held-out contract or as evidence of real-invoice accuracy.
- The full generator remains separate work after this pilot is reviewed.

## Revisit when

The clean path is measured, or the pilot reveals that its sample size/layout mix does not answer the learning question.
