# ADR 0010: A SQLite ledger, history checks, and a separate sequence corpus

- **State:** accepted
- **Date:** 2026-12-14
- **Applies to:** `ledger`, `checks.history_failures`, `verdict.decide`, `generator_v1.build_history_batch`, milestone 4
- **Related:** [ADR 0007](0007-freeze-template-split.md) (frozen template split), the brief's "Duplicates and double billing" table

## Context

Milestone 4 adds checks that compare an invoice with earlier ones: the same file again, a second copy of one invoice, possible double billing, and anomalies in a recurring series. They need a record of what was processed, and a corpus where invoices relate to earlier ones. The v1 corpus (990 invoices) has results already reported against it (milestones 2 and 3). The held-out templates feed project 06 and must not change.

## Decision

1. **Ledger:** a SQLite table, one row per processed page: the file's SHA-256 (unique; the idempotency key), the arrival date, and the values *as read*: vendor, invoice number, issue date, total, line amounts, verdict. Python's built-in `sqlite3`; no new dependency.
2. **Same file again:** a file hash already in the ledger is skipped before reading. Inserting it twice is refused by the unique key, not by a code path that remembers to check.
3. **History checks** take the invoice's record plus the ledger rows, and return each failure with the earlier invoice it relates to:

   | Detail | Rule (same vendor in every case) |
   |---|---|
   | `duplicate_copy` | an earlier row with the same total and issue date, and the same invoice number or the same line amounts |
   | `duplicate_invoice_number` | an earlier row with the same number but other content (moved here from the reference checks) |
   | `recurring_two_in_period` | recurring vendor: an earlier row in the same billing period with another number |
   | `recurring_extra_line` | recurring vendor: the line amounts of the last accepted row, plus more |
   | `recurring_amount_change` | recurring vendor: another total than the last accepted row |
   | `double_billing` | vendor not recurring: same total and line amounts, another number, and issued 1–45 days after an earlier row *or* arriving within 45 days of it |

   Line amounts, not descriptions, decide "same items": two readings of one page agree on numbers more often than on wording. The arrival date is known, never read, so a misread issue date cannot hide a double bill. History checks also run on a page whose arithmetic cannot run, on its key fields and the line amounts that were read.
4. **Recurring vendors** are known from the vendor list (a cadence of monthly or quarterly), as an AP team would keep contract terms, not inferred from history.
5. **Corpus:** a separate sequence corpus (`composition="history"`, about 320 invoices over 2026). The v1 corpus stays byte-identical, so earlier evidence still holds. It uses the same templates and split. A copy or double bill keeps its original's template; a recurring vendor keeps one template for the year.
6. **No tuning on reads:** the rules are built against the corpus truth. The reading run happens once and is reported by split; any fix after it is disclosed. Two were: the arrival-date window and history checks on unreadable pages ([evidence](../../evidence/history-v1.md)).

## Alternatives considered

- **Add history cases to the v1 corpus:** one corpus, but it changes every reported number and the order-dependent cases would reshuffle the frozen test split.
- **Infer recurring vendors from cadence alone:** no vendor setup, but the first months of a series look like double billing, and the brief's subscription false-alarm rate is the one to keep low.
- **Match items by description:** closer to "same items", but OCR wording differs between a scan and a re-scan.
- **An ORM or a migrations tool:** not needed for one table yet.

## Consequences

- An anomaly invoice is never the baseline for the next month, because the baseline is the last *accepted* row. A falsely flagged month falls back to the one before.
- A misread earlier page can hide a later duplicate. The reading run measures that, and the verdict sends a history failure that rests on an unconfirmed field to review.
- `CheckContext` carries ledger rows and cadences instead of earlier invoice numbers.

## Revisit when

- A legitimate price change in a series is common enough that flagging every amount change costs more review than it saves.
- The ledger needs concurrent writers (the milestone 6 workflow), which may call for a migrations tool.

**2026-12-31, as built.** A history match that rests on a value OCR did not confirm is still not a flag, but it is no longer dropped. Until this date the reviewer was not told of it, so a double bill with an unconfirmed issue date looked like an ordinary approval. Now the invoice goes to review with the possible match named, the earlier invoice shown beside it, and Hold as the main button. Approving it needs the same gated action as a certain match (`override_duplicate_flag` or `resolve_history_flag`).
