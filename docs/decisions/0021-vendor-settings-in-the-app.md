# ADR 0021: The reviewer edits vendors and billing cycles in the app

- **State:** accepted (Jon, 2026-12-31: chose a settings file that can be edited from a menu in the app)
- **Date:** 2026-12-31
- **Applies to:** the vendor check, the recurring-charge checks, the review screen, the server's start-up
- **Related:** [ADR 0010](0010-ledger-and-history-checks.md) (billing cycles), [ADR 0012](0012-review-workflow-and-autonomy-gate.md) (tiers), [ADR 0017](0017-money-limits-in-a-settings-file.md) (money limits)

## Context

The vendor list and billing cycles were constants taken from the invoice generator. Anyone using the app needs to add a vendor or change a cycle without touching code.

ADR 0017 keeps the money limits away from the reviewer, because the reviewer would be changing a control on their own work. The vendor list is also a control: an invoice from an unlisted vendor is flagged. The difference is how often it changes. New vendors are routine, and with one reviewer there is nobody else to add them.

## Decision

1. **The file:** `config/vendors.json` is the starting list. The first change in the app writes the whole list to `vendors.json` in the working folder, and the server uses that copy from then on.
2. **The screen:** Settings lists every vendor with its billing cycle (not recurring, monthly or quarterly), to add, change or remove.
3. **Every change is recorded.** It goes through the policy gate as `update_vendors` (Tier 1), and the screen lists who changed what and when.
4. **A bad list is refused as a whole:** an empty or repeated name, an unknown cycle, or a name the reader could never match. So is a change made to an older copy of the list.
5. **Nothing is re-decided on its own.** An invoice already waiting keeps its verdict until the reviewer chooses "Check again". It then still needs their approval, even if every check passes.
6. **The money limits stay read-only,** as ADR 0017 decided.

## Alternatives considered

- **A file only, like the money limits:** safer, but adding a vendor would need a restart.
- **Re-checking every waiting invoice after a change:** saves a click, but verdicts would change without anyone looking.

## Consequences

- A reviewer can list a vendor and then approve its invoice. The record shows it, but nothing prevents it. Real use would need a second person to approve new vendors.
- An intake that is already running in another process finishes with the list it started with.
- **Revisit:** when there is more than one reviewer.
