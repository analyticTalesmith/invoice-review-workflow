# ADR 0007: Freeze the template split for Project 06

- **State:** accepted (Jon approved freezing on 2026-12-13)
- **Date:** 2026-12-13
- **Applies to:** generator v1 and every dataset generated from it; Project 06 (fine-tune) and 05 (eval platform) consume it
- **Series reference:** DR 0005, generator spec

## Context

Project 06 trains only on dev templates and measures generalization on templates it never saw. If template IDs or split membership change after 06 starts, its training data and held-out results stop being comparable. The handoff requires the split to be frozen before 06 starts, and changed afterwards only with Jon's agreement.

## Decision

The 24 template IDs, their base layouts and their split are frozen as follows:

| Clarity | `dev` templates (layout) | `heldout_template` templates (layout) |
|---|---|---|
| clean | clean-01, clean-02, clean-03 (classic); clean-04, clean-05 (banded) | clean-06, clean-07, clean-08 (ledger) |
| typical | typical-01, typical-02, typical-03 (modern); typical-04, typical-05 (letterhead) | typical-06, typical-07, typical-08 (sidebar) |
| muddled | muddled-01, muddled-02, muddled-03 (dense); muddled-04, muddled-05, muddled-06 (statement) | muddled-07, muddled-08 (carbon) |

Held-out templates use base layouts that no dev template uses (ledger, sidebar, carbon). The held-out count per tier is 3/3/2.

Each invoice's `split` field is:

- `heldout_template` when its template is held out;
- otherwise `test` for every fifth dev-template invoice of each clarity × scan cell (in sequence order), and `dev` for the rest.

So `test` measures unseen invoices on seen layouts, and `heldout_template` measures unseen layouts. Project 06 trains on `dev` only.

`tests/test_template_split.py` pins this table. Changing it is a breaking change to the data contract.

## Alternatives considered

- **Hold out templates that share a base layout with dev templates (differ only in colour, font, labels):** easier to balance, but held-out scores would mostly measure styling, not layout generalization.
- **Random split per invoice:** gives no held-out-layout measurement, which is the point of DR 0005.
- **No `test` split on dev templates:** simpler, but then 06 has no in-distribution test set to compare against held-out results.

## Consequences

- Within a tier, held-out templates carry about 3/8 (clean, typical) or 2/8 (muddled) of the invoices.
- Template styling (colours, fonts, label sets) may still be improved, as long as each ID keeps its layout and split. Base-layout changes that alter structure count as changing the contract.
- The ground-truth JSON schema is **not** frozen by this ADR. It stays open until 06 starts, and freezing it needs its own record.

## Revisit when

Project 06 needs more held-out variety. Add new template IDs (for example clean-09) rather than reassigning existing ones.
