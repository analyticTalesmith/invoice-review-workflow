import { useEffect, useState } from "react";
import { api, type Limits, type Vendor, type VendorSettings } from "./api";
import { money } from "./money";

const BILLING_LABELS: Record<string, string> = {
  "": "Not recurring",
  monthly: "Monthly",
  quarterly: "Quarterly",
};

/** The vendor list and billing cycles, which the reviewer may change (ADR 0021), and the
 * money limits, which they may only see (ADR 0017). */
export function Settings({ limits, onClose }: { limits: Limits | null; onClose: () => void }) {
  const [saved, setSaved] = useState<VendorSettings | null>(null);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  function show(settings: VendorSettings) {
    setSaved(settings);
    setVendors(settings.vendors);
  }

  useEffect(() => {
    api.vendors().then(show, (e: Error) => setError(`Could not load the vendors: ${e.message}`));
  }, []);

  const dirty = saved !== null && JSON.stringify(vendors) !== JSON.stringify(saved.vendors);

  function change(at: number, update: Partial<Vendor>) {
    setNotice(null);
    setVendors(vendors.map((vendor, i) => (i === at ? { ...vendor, ...update } : vendor)));
  }

  async function save() {
    if (!saved) return;
    setBusy(true);
    try {
      show(await api.saveVendors(vendors, saved.version));
      setNotice(
        "Saved. New invoices use this list. To apply it to one that is already waiting, open it and choose Check again.",
      );
      setError(null);
    } catch (e) {
      setError(`Not saved: ${(e as Error).message}`);
      setNotice(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="settings" aria-label="Settings">
      <header>
        <h2>Settings</h2>
        <button onClick={onClose} disabled={busy}>
          {dirty ? "Close without saving" : "Back to invoices"}
        </button>
      </header>

      <section aria-label="Vendors and billing cycles">
        <h3>Vendors and billing cycles</h3>
        <p className="muted">
          An invoice from a vendor not listed here is flagged. A billing cycle turns on the checks for
          a second charge in one period and for a changed amount.
        </p>
        {error && <p role="alert" className="error">{error}</p>}
        <table className="fields vendors">
          <thead>
            <tr>
              <th scope="col">Vendor name, as printed on its invoices</th>
              <th scope="col">Billing</th>
              <th scope="col"><span className="visually-hidden">Remove</span></th>
            </tr>
          </thead>
          <tbody>
            {vendors.map((vendor, i) => (
              <tr key={i}>
                <td>
                  <input
                    aria-label={`Vendor ${i + 1} name`}
                    value={vendor.name}
                    maxLength={100}
                    autoFocus={vendor.name === ""}
                    onChange={(e) => change(i, { name: e.target.value })}
                    disabled={busy}
                  />
                </td>
                <td>
                  <select
                    aria-label={`Billing for ${vendor.name || `vendor ${i + 1}`}`}
                    value={vendor.billing ?? ""}
                    onChange={(e) => change(i, { billing: (e.target.value || null) as Vendor["billing"] })}
                    disabled={busy}
                  >
                    {Object.entries(BILLING_LABELS).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </select>
                </td>
                <td>
                  <button
                    aria-label={`Remove ${vendor.name || `vendor ${i + 1}`}`}
                    onClick={() => {
                      setNotice(null);
                      setVendors(vendors.filter((_, at) => at !== i));
                    }}
                    disabled={busy}
                  >
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="actions sticky">
          <button className="primary" onClick={() => void save()} disabled={busy || !dirty}>
            Save changes
          </button>
          <button
            onClick={() => setVendors([...vendors, { name: "", billing: null }])}
            disabled={busy || saved === null}
          >
            Add a vendor
          </button>
          {dirty && (
            <button onClick={() => saved && show(saved)} disabled={busy}>Discard changes</button>
          )}
          {notice && <span role="status">{notice}</span>}
        </div>
      </section>

      {saved && saved.changes.length > 0 && (
        <section aria-label="Recent vendor changes">
          <h3>Recent changes</h3>
          <ul className="changes">
            {saved.changes.map((c, i) => (
              <li key={i}>
                <strong>{c.vendor}</strong> {c.change}{" "}
                <span className="muted">
                  {new Date(c.at).toLocaleString()} by {c.reviewer}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {limits && (
        <section aria-label="Money limits">
          <h3>Money limits</h3>
          <p>
            Invoices up to {money(limits.clean_list_max_cents)} can go in the clean list. From{" "}
            {money(limits.large_payment_from_cents)} they need the large-payment approval.
          </p>
          <p className="muted">
            These can't be changed here, because they decide how closely your own approvals are
            checked. Whoever runs the app sets them in config/limits.json.
          </p>
        </section>
      )}
    </article>
  );
}
