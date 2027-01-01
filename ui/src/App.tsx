import { useCallback, useEffect, useState } from "react";
import {
  api,
  type Attention,
  type CleanInvoice,
  type Field,
  type Failure,
  type HeldInvoice,
  type InvoiceStatus,
  type Item,
  type Limits,
  type Metrics,
  type Recovery,
  type ReturnedInvoice,
  type Suspicion,
  type UnreadFile,
} from "./api";
import { LineItems, lineLabel, TAX_CATEGORY_LABELS } from "./LineItems";
import { money, toCents } from "./money";
import { Settings } from "./Settings";

const FIELD_LABELS: Record<string, string> = {
  vendor_name: "Vendor",
  vendor_tax_id: "Tax ID",
  invoice_number: "Invoice number",
  issue_date: "Issue date",
  due_date: "Due date",
  subtotal_cents: "Subtotal",
  total_cents: "Total",
};

const STATUS_LABELS: Record<Field["status"], string> = {
  confirmed: "OCR agrees",
  unconfirmed: "Check this",
  absent: "Not printed",
  corrected: "You corrected",
};

// The approve button names the gated action, so the reviewer knows what they authorize.
const APPROVE_LABELS: Record<string, string> = {
  auto_approve_clean: "Approve for payment",
  approve_for_payment: "Approve for payment",
  approve_large_payment: "Approve large payment",
  resolve_history_flag: "Approve despite the recurring-charge change",
  override_duplicate_flag: "Override the duplicate flag and approve",
};

const VERDICT_LABELS = { accept: "Checks pass", review: "Needs a look", flag: "Flagged" };

// Failures a misread line can cause: the lines are opened for the reviewer to compare.
const AMOUNT_FAILURES = new Set([
  "line_amount_mismatch",
  "line_sum_mismatch",
  "tax_mismatch",
  "tax_category_unclear",
  "total_mismatch",
]);

const fieldLabel = (name: string) => FIELD_LABELS[name] ?? lineLabel(name) ?? name;

function show(name: string, value: Field["value"]): string {
  if (value === null) return "—";
  if (name.endsWith(".tax_category"))
    return TAX_CATEGORY_LABELS[value as keyof typeof TAX_CATEGORY_LABELS];
  return name.endsWith("_cents") && typeof value === "number" ? money(value) : String(value);
}

export function App() {
  const [queue, setQueue] = useState<InvoiceStatus[]>([]);
  const [returned, setReturned] = useState<ReturnedInvoice[]>([]);
  const [clean, setClean] = useState<CleanInvoice[]>([]);
  const [attention, setAttention] = useState<Attention[]>([]);
  const [held, setHeld] = useState<HeldInvoice[]>([]);
  const [unread, setUnread] = useState<UnreadFile[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [limits, setLimits] = useState<Limits | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [settings, setSettings] = useState(false);
  const [reopened, setReopened] = useState(0); // reloads the open invoice after it is put back

  const refresh = useCallback(async (keep?: string | null) => {
    try {
      const [rows, disputes, ready, unfinished, onHold, files, measured] = await Promise.all([
        api.queue(),
        api.returned(),
        api.clean(),
        api.attention(),
        api.held(),
        api.unread(),
        api.metrics(),
      ]);
      setQueue(rows);
      setReturned(disputes);
      setClean(ready);
      setAttention(unfinished);
      setHeld(onHold);
      setUnread(files);
      setMetrics(measured);
      // A stopped run may have no reading to show yet; a blocked invoice always has one.
      const blocked = unfinished.filter((r) => r.status === "blocked");
      const known = [...rows, ...disputes, ...ready, ...blocked, ...onHold];
      setSelected((current) => {
        const want = keep === undefined ? current : keep;
        if (known.some((r) => r.invoice_id === want)) return want;
        return rows[0]?.invoice_id ?? ready[0]?.invoice_id ?? null;
      });
      setError(null);
    } catch (e) {
      setError(`Could not load the queue: ${(e as Error).message}`);
    }
  }, []);

  useEffect(() => {
    // Fixed while the server runs, so read once.
    api.limits().then(setLimits, () => setLimits(null));
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  function open(id: string) {
    setSettings(false);
    setSelected(id);
  }

  /** Approve the clean list exactly as it is on screen; the API refuses it if it changed. */
  async function approveClean() {
    setBusy(true);
    try {
      const shown = Object.fromEntries(clean.map((row) => [row.invoice_id, row.request_id]));
      const results = await api.approveClean(shown);
      const missed = results.filter((r) => r.status === "seeded").length;
      setNotice(
        missed > 0
          ? `${missed} of the ${results.length} approved ${missed === 1 ? "was a planted test invoice" : "were planted test invoices"} with a known error. Nothing was paid for ${missed === 1 ? "it" : "them"}. Open each invoice before approving the list.`
          : `${results.length} approved: ready to process.`,
      );
      setError(null);
    } catch (e) {
      // A changed list approves nothing; an error partway leaves earlier approvals standing.
      setError(`Could not approve the list: ${(e as Error).message}. It is reloaded; check it again.`);
    } finally {
      setBusy(false);
      await refresh(null);
    }
  }

  /** Carry on an invoice whose run stopped partway. */
  async function resume(id: string) {
    setBusy(true);
    let failure: string | null = null;
    try {
      const result = await api.resume(id);
      setNotice(`${id} finished: ${result.status.replaceAll("_", " ")}.`);
    } catch (e) {
      failure = `Could not finish ${id}: ${(e as Error).message}`;
    }
    setBusy(false);
    await refresh();
    if (failure) setError(failure); // refresh clears the last error, so this comes after it
  }

  /** Check and route a held or blocked invoice again, then show it if it needs a review. */
  async function reopen(id: string) {
    setBusy(true);
    let failure: string | null = null;
    try {
      const result = await api.reopen(id);
      setNotice(
        result.status === "awaiting_review"
          ? `${id} is waiting for your decision again.`
          : `${id}: ${result.status.replaceAll("_", " ")}.`,
      );
    } catch (e) {
      failure = `Could not put ${id} back: ${(e as Error).message}`;
    }
    setBusy(false);
    setSettings(false);
    await refresh(id);
    setReopened((count) => count + 1);
    if (failure) setError(failure);
  }

  // Pages an intake has yet to reach are one line; every other file needs someone to act.
  const waiting = unread.filter((file) => file.reason === "waiting");
  const notRead = unread.filter((file) => file.reason !== "waiting");

  return (
    <div className="layout">
      <aside className="queue" aria-label="Invoices waiting for review">
        <button className="open-settings" aria-pressed={settings} onClick={() => setSettings(!settings)}>
          Settings
        </button>
        <h1>Review queue</h1>
        <p className="muted">{queue.length} waiting</p>
        {error && <p role="alert" className="error">{error}</p>}
        <ul>
          {queue.map((row) => (
            <li key={row.invoice_id}>
              <button
                className={row.invoice_id === selected ? "row selected" : "row"}
                aria-current={row.invoice_id === selected}
                onClick={() => open(row.invoice_id)}
              >
                <span className="row-top">
                  <span>{row.vendor_name ?? "Unread vendor"}</span>
                  <span className="amount">{money(row.total_cents)}</span>
                </span>
                <span className="row-bottom">
                  <span className={`badge ${row.verdict ?? ""}`}>
                    {row.verdict ? VERDICT_LABELS[row.verdict] : "—"}
                  </span>
                  <span className="muted">{row.invoice_id}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
        {attention.length + unread.length > 0 && (
          <section aria-label="Needs attention" className="attention-list">
            <h2>Needs attention</h2>
            <p className="muted">{attention.length + notRead.length} not finished</p>
            <ul>
              {attention.map((row) => (
                <li key={row.invoice_id} className="attention">
                  <strong>{row.invoice_id}</strong>
                  <span>{row.explanation}</span>
                  {row.can_resume && (
                    <button onClick={() => void resume(row.invoice_id)} disabled={busy}>
                      {row.status === "awaiting_review" ? "Finish saving it" : "Try again"}
                    </button>
                  )}
                  {row.can_reopen && (
                    <button onClick={() => void reopen(row.invoice_id)} disabled={busy}>
                      Send it again
                    </button>
                  )}
                  {row.status === "blocked" && (
                    <button onClick={() => open(row.invoice_id)}>Open the invoice</button>
                  )}
                </li>
              ))}
              {notRead.map((file) => (
                <li key={`${file.folder}/${file.name}`} className="attention">
                  <strong>{file.name}</strong>
                  <span>{file.explanation}</span>
                </li>
              ))}
              {waiting.length > 0 && (
                <li className="attention">
                  <strong>
                    {waiting.length} {waiting.length === 1 ? "page" : "pages"} not reached yet
                  </strong>
                  <span>{waiting[0]?.explanation}</span>
                </li>
              )}
            </ul>
          </section>
        )}
        <section aria-label="Clean, ready to approve" className="clean-list">
          <h2>Clean, ready to approve</h2>
          {limits && (
            <p className="muted limits">
              Up to {money(limits.clean_list_max_cents)} each; larger invoices get a full
              review, and from {money(limits.large_payment_from_cents)} the large-payment
              approval.
            </p>
          )}
          <p className="muted">
            {clean.length === 0
              ? "None waiting"
              : `${clean.length} passed every check. Open any that look wrong and take them out first.`}
          </p>
          <ul>
            {clean.map((row) => (
              <li key={row.invoice_id}>
                <button
                  className={row.invoice_id === selected ? "row selected" : "row"}
                  aria-current={row.invoice_id === selected}
                  onClick={() => open(row.invoice_id)}
                >
                  <span className="row-top">
                    <span>{row.vendor_name ?? "Unread vendor"}</span>
                    <span className="amount">{money(row.total_cents)}</span>
                  </span>
                  <span className="row-bottom">
                    <span className="muted">{row.invoice_number ?? "no number"}</span>
                    <span className="muted">{row.invoice_id}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {clean.length > 0 && (
            <button className="primary" onClick={() => void approveClean()} disabled={busy}>
              Approve these {clean.length}
            </button>
          )}
          {notice && <p role="status" className="notice">{notice}</p>}
        </section>
        {held.length > 0 && (
          <section aria-label="On hold" className="returned-list">
            <h2>On hold</h2>
            <p className="muted">{held.length} not approved and not returned</p>
            <ul>
              {held.map((row) => (
                <li key={row.invoice_id} className="held">
                  <button
                    className={row.invoice_id === selected ? "row selected" : "row"}
                    aria-current={row.invoice_id === selected}
                    onClick={() => open(row.invoice_id)}
                  >
                    <span className="row-top">
                      <span>{row.vendor_name ?? "Unread vendor"}</span>
                      <span className="amount">{money(row.total_cents)}</span>
                    </span>
                    <span className="row-bottom">
                      <span className="muted">{row.invoice_number ?? "no number"}</span>
                      <span className="muted">{row.invoice_id}</span>
                    </span>
                  </button>
                  <span className="muted">{row.explanation}</span>
                  <button
                    className="put-back"
                    onClick={() => void reopen(row.invoice_id)}
                    disabled={busy}
                  >
                    Put back in review
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {returned.length > 0 && (
          <section aria-label="Returned to vendor" className="returned-list">
            <h2>Returned to vendor</h2>
            <p className="muted">{returned.length} waiting for a corrected invoice</p>
            <ul>
              {returned.map((row) => (
                <li key={row.invoice_id}>
                  <button
                    className={row.invoice_id === selected ? "row selected" : "row"}
                    aria-current={row.invoice_id === selected}
                    onClick={() => open(row.invoice_id)}
                  >
                    <span className="row-top">
                      <span>{row.vendor_name ?? "Unread vendor"}</span>
                      <span className="amount">{money(row.total_cents)}</span>
                    </span>
                    <span className="row-bottom">
                      <span className="reason-preview">{row.return_reason}</span>
                      <span className="muted">{row.invoice_id}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {metrics && metrics.seeded_decided > 0 && (
          <p className="muted seeded-score">
            Planted test invoices caught: {Math.round((metrics.seeded_catch_rate ?? 0) * metrics.seeded_decided)} of{" "}
            {metrics.seeded_decided}
          </p>
        )}
      </aside>
      <main>
        {settings ? (
          <Settings limits={limits} onClose={() => setSettings(false)} />
        ) : selected ? (
          <ItemView
            key={`${selected} ${reopened}`}
            id={selected}
            inClean={clean.some((row) => row.invoice_id === selected)}
            onDone={(next, message) => {
              setNotice(message ?? null); // an earlier notice may no longer be true
              void refresh(next);
            }}
            onFailed={() => void refresh()}
          />
        ) : (
          <p className="empty">Nothing is waiting for review.</p>
        )}
      </main>
    </div>
  );
}

function ItemView(props: {
  id: string;
  inClean: boolean;
  /** next: the invoice to show after this one; message: a notice for the sidebar. */
  onDone: (next: string | null, message?: string) => void;
  /** A decision failed: the invoice may have moved to another list. */
  onFailed: () => void;
}) {
  const { id, inClean, onDone, onFailed } = props;
  const [item, setItem] = useState<Item | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [focus, setFocus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [returning, setReturning] = useState<string | null>(null); // the reason being written

  useEffect(() => {
    api.item(id).then(setItem, (e: Error) => setError(e.message));
  }, [id]);

  if (error && !item) return <p role="alert" className="error">{error}</p>;
  if (!item) return <p className="muted">Loading…</p>;
  const status = item.status;

  async function saveCorrections() {
    const corrections: Record<string, string | number | null> = {};
    for (const [name, text] of Object.entries(edits)) {
      if (name.endsWith("_cents")) {
        const cents = toCents(text);
        if (cents === null) {
          setError(`${fieldLabel(name)}: enter an amount such as 1,130.16`);
          return;
        }
        corrections[name] = cents;
      } else if (name.endsWith(".qty")) {
        if (!/^\s*-?\d+\s*$/.test(text)) {
          setError(`${fieldLabel(name)}: enter a whole number`);
          return;
        }
        corrections[name] = Number(text);
      } else {
        corrections[name] = text.trim() || null;
      }
    }
    setBusy(true);
    try {
      setItem(await api.correct(id, status.request_id ?? "", corrections));
      setEdits({});
      onDone(id); // the queue shows the rechecked verdict too
      setError(null);
    } catch (e) {
      setError((e as Error).message);
      onFailed();
    } finally {
      setBusy(false);
    }
  }

  /** Check the invoice again as it is, with the vendor settings now in force. */
  async function checkAgain() {
    setBusy(true);
    try {
      setItem(await api.correct(id, status.request_id ?? "", {}));
      setError(null);
      onDone(id);
    } catch (e) {
      setError((e as Error).message);
      onFailed();
    } finally {
      setBusy(false);
    }
  }

  async function decide(approve: boolean) {
    setBusy(true);
    try {
      const result = await api.decide(id, status.request_id ?? "", approve);
      setError(null);
      onDone(result.status === "awaiting_review" ? id : null, seededMessage(result));
    } catch (e) {
      setError((e as Error).message);
      onFailed();
      // The invoice may have changed since it was shown: show its current state.
      setItem(await api.item(id).catch(() => item));
      setBusy(false);
    }
  }

  async function takeOut() {
    setBusy(true);
    try {
      setItem(await api.takeOut(id, status.request_id ?? ""));
      setError(null);
      onDone(id); // stays selected, now in the review queue
    } catch (e) {
      setError((e as Error).message);
      onFailed();
      setItem(await api.item(id).catch(() => item));
    } finally {
      setBusy(false);
    }
  }

  async function returnToVendor(reason: string) {
    setBusy(true);
    try {
      const returned = await api.returnToVendor(id, status.request_id ?? "", reason);
      setItem(returned);
      setError(null);
      setReturning(null);
      onDone(id, seededMessage(returned.status)); // stays selected, under "Returned to vendor"
    } catch (e) {
      setError((e as Error).message);
      onFailed();
      setItem(await api.item(id).catch(() => item));
    } finally {
      setBusy(false);
    }
  }

  const awaiting = status.status === "awaiting_review";
  const dirty = Object.keys(edits).length > 0;
  const related = [...item.failures, ...item.suspected].find((f) => f.related)?.related ?? null;
  const suspected = item.suspected.length > 0;
  const unused = item.unused_amounts.length > 0;
  // The checks the vendor settings decide: after changing those, the invoice can be checked again.
  const usesVendorSettings = item.failures.some(
    (f) => f.detail === "unknown_vendor" || f.detail.startsWith("recurring_"),
  );
  const aboutAmounts = item.failures.some((f) => AMOUNT_FAILURES.has(f.detail));
  return (
    <article className="item">
      <header>
        <div>
          <h2>
            {status.vendor_name ?? "Unread vendor"} · {status.invoice_number ?? "no number"}
          </h2>
          <p className="muted">
            {id} · total {money(status.total_cents)} · confidence all key fields are right:{" "}
            {status.confidence === null ? "—" : `${(status.confidence * 100).toFixed(1)}%`}
          </p>
        </div>
        <span className={`badge large ${status.verdict ?? ""}`}>
          {status.verdict ? VERDICT_LABELS[status.verdict] : "—"}
        </span>
      </header>

      {status.status === "seeded" && (
        <section aria-label="Planted test invoice" className="seeded-note">
          <p>
            <strong>This was a planted test invoice</strong>: a page with a known error, put in the
            clean list to check that the list is looked at before it is approved. It is not a real
            invoice and was never paid.
          </p>
          <p>{status.reason === "caught" ? "You caught it." : "It was approved with the list."}</p>
        </section>
      )}
      {item.returned && (
        <section aria-label="Returned to vendor" className="returned-note">
          <p>
            <strong>Returned to the vendor. No payment will be made from this invoice.</strong>
          </p>
          <p>Reason: {item.returned.reason}</p>
        </section>
      )}
      {item.replaces && (
        <section aria-label="Reissue of a returned invoice" className="reissue-note">
          <p>
            <strong>This replaces {item.replaces.invoice_id}, which was returned to the vendor.</strong>{" "}
            Check that this fixes it{item.replaces.reason ? `: ${item.replaces.reason}` : "."}
          </p>
        </section>
      )}
      {item.failures.length > 0 && (
        <section aria-label="Why this was flagged" className="failures">
          {item.failures.map((f) => (
            <FailureNote key={f.detail} failure={f} />
          ))}
        </section>
      )}
      {suspected && (
        <section aria-label="Possible matches with an earlier invoice" className="failures">
          {item.suspected.map((s) => (
            <SuspicionNote key={s.detail} suspicion={s} />
          ))}
        </section>
      )}
      {unused && <UnusedAmountsNote amounts={item.unused_amounts} total={status.total_cents} />}
      {item.recovery && item.recovery.steps.length > 0 && <RecoveryNote recovery={item.recovery} />}
      <Disagreements fields={item.fields} />

      <div className={related ? "pages two" : "pages"}>
        <PageView
          title="This invoice"
          url={item.page_url}
          fields={item.fields}
          focus={focus}
        />
        {related && (
          <PageView
            title={`Earlier: ${related.invoice_id} (${related.status.replaceAll("_", " ")})`}
            url={related.page_url}
            fields={related.fields}
            focus={focus}
          />
        )}
      </div>

      <section aria-label="Key fields">
        <table className="fields">
          <thead>
            <tr>
              <th scope="col">Field</th>
              <th scope="col">Read</th>
              <th scope="col">Check</th>
              {related && <th scope="col">Earlier invoice</th>}
              <th scope="col">Correct to</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(item.fields).map(([name, field]) => (
              <tr
                key={name}
                className={focus === name ? "focused" : undefined}
                onMouseEnter={() => setFocus(name)}
                onMouseLeave={() => setFocus(null)}
              >
                <th scope="row">{FIELD_LABELS[name] ?? name}</th>
                <td className="value">{show(name, field.value)}</td>
                <td>
                  <span className={`status ${field.status}`}>{STATUS_LABELS[field.status]}</span>
                  {field.reason && <span className="muted reason"> {field.reason}</span>}
                </td>
                {related && <td className="value">{show(name, related.fields[name]?.value ?? null)}</td>}
                <td>
                  <input
                    aria-label={`Correct ${FIELD_LABELS[name] ?? name}`}
                    value={edits[name] ?? ""}
                    placeholder={name.endsWith("_cents") ? "e.g. 1,130.16" : ""}
                    onFocus={() => setFocus(name)}
                    onChange={(e) => {
                      const text = e.target.value;
                      setEdits(({ [name]: _, ...rest }) => (text ? { ...rest, [name]: text } : rest));
                    }}
                    disabled={busy}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <LineItems
        reading={item.reading}
        corrected={item.corrected}
        edits={edits}
        onEdit={(name, text) =>
          setEdits(({ [name]: _, ...rest }) => (text === null ? rest : { ...rest, [name]: text }))
        }
        editable={awaiting && !busy}
        open={aboutAmounts || unused}
      />

      {error && <p role="alert" className="error">{error}</p>}
      {awaiting && returning !== null && (
        <section aria-label="Return to vendor" className="return-form">
          <label htmlFor="return-reason">
            What is wrong with this invoice? The vendor should correct it before it is paid.
          </label>
          <textarea
            id="return-reason"
            value={returning}
            maxLength={500}
            rows={3}
            onChange={(e) => setReturning(e.target.value)}
            disabled={busy}
          />
          <div className="actions">
            <button
              className="primary"
              onClick={() => void returnToVendor(returning)}
              disabled={busy || !returning.trim()}
            >
              Record the return to the vendor
            </button>
            <button onClick={() => setReturning(null)} disabled={busy}>Cancel</button>
          </div>
        </section>
      )}
      {awaiting && returning === null && (
      <footer className="actions">
        {dirty ? (
          <>
            <button className="primary" onClick={() => void saveCorrections()} disabled={busy}>
              Save corrections and check again
            </button>
            <button onClick={() => setEdits({})} disabled={busy}>Discard</button>
            <span className="muted">Save corrections before deciding.</span>
          </>
        ) : (
          <DecisionButtons
            flagged={status.verdict === "flag" || suspected}
            approveLabel={
              suspected && item.failures.length === 0
                ? "Approve despite the possible match"
                : unused && item.failures.length === 0 && status.total_cents !== null
                  ? `Approve paying ${money(status.total_cents)}`
                  : (APPROVE_LABELS[status.tool ?? ""] ?? "Approve")
            }
            busy={busy}
            decide={(approve) => void decide(approve)}
          />
        )}
        {!dirty && usesVendorSettings && (
          <button onClick={() => void checkAgain()} disabled={busy}>
            Check again with the current vendor settings
          </button>
        )}
        {!dirty && inClean && (
          <button onClick={() => void takeOut()} disabled={busy}>
            Take out of the clean list for full review
          </button>
        )}
        {!dirty && (
          <button
            onClick={() => setReturning(item.failures.map((f) => f.explanation).join(" "))}
            disabled={busy}
          >
            Return to vendor: the invoice is wrong
          </button>
        )}
      </footer>
      )}
      {item.labels.length > 0 && (
        <p className="muted">
          Corrections recorded:{" "}
          {item.labels.map((l) => `${fieldLabel(l.field)} ${show(l.field, l.read as Field["value"])} → ${show(l.field, l.corrected as Field["value"])}`).join("; ")}
        </p>
      )}
    </article>
  );
}

/** Amounts on the page that the reading does not account for, such as a deposit already paid. */
function UnusedAmountsNote({ amounts, total }: { amounts: Item["unused_amounts"]; total: number | null }) {
  return (
    <section aria-label="Amounts not accounted for" className="failures">
      <div className="failure disagree" role="note">
        <p>
          <strong>
            {amounts.length === 1
              ? "The page shows an amount the checks did not use."
              : "The page shows amounts the checks did not use."}
          </strong>{" "}
          The total read is {total === null ? "missing" : money(total)}. Check on the page what is
          owed for this invoice: a deposit, a payment or an earlier balance can change it.
        </p>
        <ul>
          {amounts.map((a) => (
            <li key={a.cents}>{a.text}</li>
          ))}
        </ul>
      </div>
    </section>
  );
}

/** After a decision: say so when the invoice was a planted test (ADR 0016). */
function seededMessage(result: InvoiceStatus): string | undefined {
  if (result.status !== "seeded") return undefined;
  return result.reason === "caught"
    ? `${result.invoice_id} was a planted test invoice with a known error. You caught it.`
    : `${result.invoice_id} was a planted test invoice with a known error. It was not paid.`;
}

/** The checks' recommendation is the prominent button: hold a flagged invoice, approve
 * the rest. Overriding a flag is possible but never the easy default. */
function DecisionButtons(props: {
  flagged: boolean;
  approveLabel: string;
  busy: boolean;
  decide: (approve: boolean) => void;
}) {
  const hold = (
    <button
      className={props.flagged ? "primary danger-fill" : "danger"}
      onClick={() => props.decide(false)}
      disabled={props.busy}
    >
      Hold: don't pay
    </button>
  );
  const approve = (
    <button
      className={props.flagged ? "quiet" : "primary"}
      onClick={() => props.decide(true)}
      disabled={props.busy}
    >
      {props.approveLabel}
    </button>
  );
  return props.flagged ? <>{hold}{approve}</> : <>{approve}{hold}</>;
}

const TOOL_LABELS: Record<string, string> = {
  vendor_lookup: "Vendor lookup",
  reread_field: "Enlarged re-read",
  reread_amounts: "Second reading of the amounts",
};

const sentenceCase = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The machine re-read this page before it reached you: say so, and what it found. */
function RecoveryNote({ recovery }: { recovery: Recovery }) {
  return (
    <section aria-label="Re-read before review" className={`recovery ${recovery.resolved ? "resolved" : ""}`}>
      <p>
        <strong>
          {recovery.resolved
            ? "Re-read by the checker: every check now passes. Check the values below before approving."
            : recovery.printed_error
              ? "The checker read the amounts again and OCR agrees with them, but they do not add up: the invoice itself looks wrong. Consider returning it to the vendor."
              : "The checker re-read this page but could not settle it."}
        </strong>
      </p>
      {recovery.resolved && recovery.before && recovery.before.verdict !== "accept" && (
        <p>
          Before re-reading it was {recovery.before.verdict === "flag" ? "flagged" : "sent to review"}
          {recovery.before.explanations?.length ? `: ${recovery.before.explanations.join(" ")}` : "."}
        </p>
      )}
      {recovery.changes && recovery.changes.length > 0 && (
        <table className="recovery-changes">
          <caption>What the re-read changed</caption>
          <thead>
            <tr>
              <th scope="col">Value</th>
              <th scope="col">First read</th>
              <th scope="col">Re-read</th>
            </tr>
          </thead>
          <tbody>
            {recovery.changes.map((change) => (
              <tr key={change.field}>
                <th scope="row">{FIELD_LABELS[change.field] ?? sentenceCase(change.field)}</th>
                <td>{change.before ?? "none"}</td>
                <td>{change.after ?? "none"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ol>
        {recovery.steps.map((step, i) => (
          <li key={i}>
            {TOOL_LABELS[step.tool] ?? step.tool}
            {step.field ? ` (${FIELD_LABELS[step.field] ?? step.field})` : ""}: {step.outcome}
          </li>
        ))}
      </ol>
    </section>
  );
}

function FailureNote({ failure }: { failure: Failure }) {
  return (
    <p className="failure" role="note">
      <strong>{failure.explanation}</strong>
      {failure.related && <> Compare with {failure.related.invoice_id}, shown beside this one.</>}
    </p>
  );
}

/** The match rests on a value OCR could not find, so it may be a misread: say which. */
function SuspicionNote({ suspicion }: { suspicion: Suspicion }) {
  const fields = suspicion.unconfirmed.map((name) => (FIELD_LABELS[name] ?? name).toLowerCase());
  return (
    <p className="failure disagree" role="note">
      <strong>Possible match: {suspicion.explanation}</strong> This isn't certain, because OCR
      could not confirm the {fields.join(" and ")}. Check the page
      {suspicion.related && <> and compare with {suspicion.related.invoice_id}</>}.
    </p>
  );
}

function Disagreements({ fields }: { fields: Record<string, Field> }) {
  const disputed = Object.entries(fields).filter(([, f]) => f.ocr_value !== null);
  if (disputed.length === 0) return null;
  return (
    <section className="failures" aria-label="Where the readers disagree">
      {disputed.map(([name, f]) => (
        <p key={name} className="failure disagree" role="note">
          <strong>The two readers disagree on the {FIELD_LABELS[name]?.toLowerCase()}:</strong>{" "}
          vision model {show(name, f.value)}, OCR {money(f.ocr_value)}. Check the page.
        </p>
      ))}
    </section>
  );
}

function PageView(props: {
  title: string;
  url: string;
  fields: Record<string, Field>;
  focus: string | null;
}) {
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  return (
    <figure className="page">
      <figcaption>{props.title}</figcaption>
      <div className="page-frame">
        <img
          src={props.url}
          alt={props.title}
          onLoad={(e) => setSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
        />
        {size && (
          <svg viewBox={`0 0 ${size.w} ${size.h}`} aria-hidden="true">
            {Object.entries(props.fields).map(([name, f]) =>
              f.bbox ? (
                <rect
                  key={name}
                  className={`box ${f.status}${props.focus === name ? " focused" : ""}`}
                  x={f.bbox[0] - 4}
                  y={f.bbox[1] - 4}
                  width={f.bbox[2] - f.bbox[0] + 8}
                  height={f.bbox[3] - f.bbox[1] + 8}
                  rx={4}
                >
                  <title>{FIELD_LABELS[name]}</title>
                </rect>
              ) : null,
            )}
          </svg>
        )}
      </div>
    </figure>
  );
}
