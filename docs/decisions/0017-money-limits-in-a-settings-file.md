# ADR 0017: The money limits live in a settings file the reviewer cannot change

- **State:** accepted (Jon, 2026-12-15: chose a settings file for both thresholds, shown read-only on the review screen)
- **Date:** 2026-12-15
- **Applies to:** routing, the server's start-up, the review screen, the Helm chart
- **Related:**
  - [ADR 0012](0012-review-workflow-and-autonomy-gate.md) (tiers live in the trusted policy file);
  - [ADR 0016](0016-clean-invoices-in-a-batch-lane.md) (the clean list and its limit)

## Context

Two totals decide how much attention a payment gets:
- **Up to $1,000:** a clean invoice may wait in the clean list and be approved in a batch.
- **From $10,000:** a payment needs the large-payment approval.

Both were constants in code (`WorkflowSettings`). Where they sit is a business choice, not an engineering one: a team paying many small subscriptions wants a different line from one paying few large contracts. Jon wants them configurable, and to show how a system like this treats operator settings.

## Decision

1. **The file:** `config/limits.json` holds both, in whole dollars: `clean_list_max_dollars` and `large_payment_from_dollars`. The server reads it from `LIMITS_FILE` once, at start.
2. **A bad file stops the server.** It must not quietly start with a default. Refused:
   - a missing or unknown key (a misspelt key would otherwise leave the default in force);
   - a value that is not a whole number of dollars, or is negative, and a large-payment threshold of 0;
   - a clean-list limit at or above the large-payment threshold, since a large payment could then be approved in a batch click.
   A clean-list limit of 0 is allowed: every invoice then gets a full review.
3. **Read-only for the reviewer.** The review screen shows the limits in force (`GET /api/limits`) and has no way to change them. Otherwise the person the limit controls could widen their own one-click list.
4. **Waiting invoices keep their list.** A new limit applies to invoices routed after the restart.
5. **On k3d** the limits are Helm values (`limits.cleanListMaxDollars`, `limits.largePaymentFromDollars`) rendered into a ConfigMap. A changed value restarts the API.

## Alternatives considered

- **Editable on the review screen:** looks more like a user setting. But it lets the reviewer change the control on their own work, and a real version needs an admin role and an audit trail of changes, which the project does not have.
- **Environment variables only:** less code, but nothing in the repository shows the values in force or explains them, and an invalid value is easier to miss.

## Consequences

- Changing a limit is a deploy, not a click. Whoever runs the service owns it, and git or Helm history records it.
- The measured results (evidence/batch-50.md, precision-at-5.md) were taken at $1,000 and $10,000. A different limit changes the clean-list counts, not the checks or flags.
- **Revisit:** if limits need to differ by vendor or by reviewer, or once an admin role exists to change them at run time with an audit entry.
