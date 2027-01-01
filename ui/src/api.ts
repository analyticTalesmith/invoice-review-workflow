// The review API's shapes (src/invoice_processing/review_api.py). The screen shows only
// what the API confirms: every change re-renders from the server's answer.

export type Status =
  | "received" // being read, or stopped before it was routed
  | "allowed"
  | "awaiting_review"
  | "approved_for_payment"
  | "held"
  | "returned_to_vendor"
  | "seeded" // a planted test invoice, once decided; reason is "caught" or "missed"
  | "blocked";

export interface InvoiceStatus {
  invoice_id: string;
  status: Status;
  verdict: "accept" | "flag" | "review" | null;
  tool: string | null;
  request_id: string | null;
  reason: string | null;
  failures: string[];
  related: Record<string, string>;
  confidence: number | null;
  vendor_name: string | null;
  invoice_number: string | null;
  total_cents: number | null;
}

export interface Field {
  value: string | number | null;
  status: "confirmed" | "unconfirmed" | "absent" | "corrected";
  reason: string | null;
  bbox: [number, number, number, number] | null;
  ocr_value: number | null;
}

export interface Related {
  invoice_id: string;
  status: Status;
  fields: Record<string, Field>;
  page_url: string;
}

export interface Failure {
  detail: string;
  explanation: string;
  related: Related | null;
}

/** A history match on a value OCR did not confirm: possible, not a flag. */
export interface Suspicion extends Failure {
  unconfirmed: string[];
}

export interface Reading {
  line_items: {
    description: string | null;
    qty: number | null;
    unit_price: number | null;
    amount: number | null;
    tax_category: "standard" | "reduced" | "exempt";
  }[];
  taxes: { label: string | null; rate_percent: number | null; amount: number | null }[];
  subtotal: number | null;
  shipping: number | null;
  discount: number | null;
  total: number | null;
}

export interface Item {
  status: InvoiceStatus;
  reading: Reading;
  fields: Record<string, Field>;
  failures: Failure[];
  suspected: Suspicion[];
  /** Amounts printed on the page that nothing in the reading accounts for (ADR 0020). */
  unused_amounts: { cents: number; text: string }[];
  labels: { field: string; read: unknown; corrected: unknown }[];
  /** The names of every value the reviewer corrected, such as "line_items.0.qty". */
  corrected: string[];
  recovery: Recovery | null;
  /** Set once the reviewer returned the invoice to its vendor (ADR 0015). */
  returned: { reason: string; request_id: string } | null;
  /** The returned invoice this one reissues, and why it was returned. */
  replaces: { invoice_id: string; reason: string | null } | null;
  page_url: string;
}

/** A row of the clean list: only what identifies the invoice (ADR 0016). */
export interface CleanInvoice {
  invoice_id: string;
  request_id: string;
  vendor_name: string | null;
  invoice_number: string | null;
  total_cents: number | null;
}

/** An invoice in no other list: its run stopped partway, or the approval policy blocked it. */
export interface Attention {
  invoice_id: string;
  status: Status;
  explanation: string;
  can_resume: boolean;
  /** Blocked by the approval policy: it can be sent again once the policy is fixed. */
  can_reopen: boolean;
}

/** An invoice the reviewer held instead of approving, with why in words. */
export interface HeldInvoice extends InvoiceStatus {
  explanation: string;
}

/** A file in an intake folder that is not an invoice. */
export interface UnreadFile {
  folder: string;
  name: string;
  reason: string;
  explanation: string;
}

export interface Metrics {
  decided: number;
  seeded_decided: number;
  seeded_catch_rate: number | null;
}

/** The money limits in force, set by whoever runs the service (ADR 0017). */
export interface Limits {
  clean_list_max_cents: number;
  large_payment_from_cents: number;
}

export interface Vendor {
  name: string;
  /** How often a recurring vendor bills; null when it does not. */
  billing: "monthly" | "quarterly" | null;
}

/** The vendor list, which the reviewer may change (ADR 0021). */
export interface VendorSettings {
  vendors: Vendor[];
  /** Names this list: the API refuses a change made to an older one. */
  version: string;
  changes: { at: string; reviewer: string; vendor: string; change: string }[];
}

export interface ReturnedInvoice extends InvoiceStatus {
  return_reason: string;
}

/** What the recovery step tried before the page reached a person (ADR 0014). */
export interface Recovery {
  resolved: boolean;
  steps: { tool: "vendor_lookup" | "reread_field" | "reread_amounts"; field: string | null; outcome: string }[];
  /** The verdict the page had before recovery, with its failures in words. */
  before?: { verdict: "accept" | "flag" | "review"; failures: string[]; explanations?: string[] };
  /** Each value the recovery changed in the reading, when it resolved the page. */
  changes?: { field: string; before: string | null; after: string | null }[];
  /** OCR agrees with the second reading, and it still does not add up: the invoice is wrong. */
  printed_error?: boolean;
  /** Why the gate refused to record the recovery, when it did. */
  blocked?: string;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: unknown };
    throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`);
  }
  return (await response.json()) as T;
}

const post = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  queue: () => call<InvoiceStatus[]>("/api/queue"),
  item: (id: string) => call<Item>(`/api/invoices/${encodeURIComponent(id)}`),
  // request_id names the request on screen; the API refuses a decision on a newer one.
  correct: (id: string, request_id: string, corrections: Record<string, string | number | null>) =>
    call<Item>(`/api/invoices/${encodeURIComponent(id)}/corrections`, post({ corrections, request_id })),
  decide: (id: string, request_id: string, approve: boolean) =>
    call<InvoiceStatus>(`/api/invoices/${encodeURIComponent(id)}/decision`, post({ approve, request_id })),
  returnToVendor: (id: string, request_id: string, reason: string) =>
    call<Item>(`/api/invoices/${encodeURIComponent(id)}/return`, post({ reason, request_id })),
  returned: () => call<ReturnedInvoice[]>("/api/returned"),
  clean: () => call<CleanInvoice[]>("/api/clean"),
  // shown: each invoice in the clean list as it is on screen, with its request.
  approveClean: (shown: Record<string, string>) =>
    call<InvoiceStatus[]>("/api/clean/approve", post({ shown })),
  takeOut: (id: string, request_id: string) =>
    call<Item>(`/api/invoices/${encodeURIComponent(id)}/take-out`, post({ request_id })),
  attention: () => call<Attention[]>("/api/attention"),
  resume: (id: string) => call<InvoiceStatus>(`/api/invoices/${encodeURIComponent(id)}/resume`, post({})),
  held: () => call<HeldInvoice[]>("/api/held"),
  reopen: (id: string) => call<InvoiceStatus>(`/api/invoices/${encodeURIComponent(id)}/reopen`, post({})),
  unread: () => call<UnreadFile[]>("/api/unread"),
  metrics: () => call<Metrics>("/api/metrics"),
  limits: () => call<Limits>("/api/limits"),
  vendors: () => call<VendorSettings>("/api/vendors"),
  saveVendors: (vendors: Vendor[], version: string) =>
    call<VendorSettings>("/api/vendors", post({ vendors, version })),
};
