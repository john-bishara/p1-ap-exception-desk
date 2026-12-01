// Thin client for the desk API (all calls go through the same-origin /api proxy).
export type Mode = "offline" | "live" | "claude-cli";
export type Label = "clean" | "validation_error" | "po_variance";

export type RuleFailure = { rule_id: string; message: string; field: string | null };
export type LineDiff = {
  line_id: string;
  item_id: string | null;
  po_number: string;
  kind: "price" | "quantity" | "unmatched_line" | "line_amount" | "supplier" | "iban" | "unit" | "currency" | "unknown_supplier" | "duplicate";
  ordered: string | null;
  invoiced: string | null;
  deviation_pct: string | null;
  tolerance: string;
};
export type InvoiceLine = { line_id: string; description: string; quantity: string; unit_price: string; net_amount: string };
export type Invoice = {
  invoice_id: string; // surrogate key used in URLs
  invoice_number: string; // BT-1 as printed on the invoice

  label: Label;
  syntax: "ubl" | "cii" | "pdf";
  seller_name: string;
  issue_date: string;
  po_reference: string | null;
  payable: string;
  currency: string;
  lines: InvoiceLine[];
  failures: RuleFailure[];
  diffs: LineDiff[];
  released: boolean;
  export_status: "exportable" | "held: not exported";
  export_hold_reason: string | null; // same rule the EXTF export applies
  exception_id: string | null;
};
export type Draft = {
  id: string;
  status: "draft" | "approved_for_send" | "rejected";
  recipient: string | null;
  subject: string;
  body: string;
  ai_generated: boolean;
  ai_label: string;
};
export type DeskException = {
  id: string;
  invoice_id: string;
  explanation_de: string;
  redaction_preview: string;
  ai_label: string; // "KI-generiert" only when a model wrote the text
  ai_generated: boolean;
  ai_model: string | null;
  ai_source: string;
  ai_status: "done" | "pending";
  draft: Draft | null;
};
export type FileError = { batch: string; file: string; error: string };
export type OutboxItem = { draft_id: string; file: string; recipient: string | null; subject: string; sent: boolean };
export type Action = "approve_draft" | "reject_draft" | "release_invoice" | "export_extf";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { ...init, cache: "no-store" });
  if (!r.ok) {
    let detail = `${r.status}`;
    try {
      detail = (await r.json()).detail ?? detail;
    } catch {}
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return (await r.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "content-type": "application/json" },
  body: JSON.stringify(body),
});

const withApproval = (token: string): RequestInit => ({
  method: "POST",
  headers: { "x-approval-token": token },
});

export const api = {
  health: () => call<{ status: string; mode: Mode }>("/api/health"),
  fileErrors: () => call<FileError[]>("/api/file-errors"),
  ingest: () => call<{ counts: Record<string, number>; file_errors: FileError[] }>("/api/invoices/ingest", json("POST", { batch: "demo" })),
  invoices: () => call<Invoice[]>("/api/invoices"),
  exception: (id: string) => call<DeskException>(`/api/exceptions/${encodeURIComponent(id)}`),
  outbox: () => call<OutboxItem[]>("/api/outbox"),
  editDraft: (id: string, body: string) => call<Draft>(`/api/drafts/${encodeURIComponent(id)}`, json("PUT", { body })),
  // A token is requested only inside a click handler: this is the human-approval step. For approve_draft,
  // contentSha256 is the hash of the draft text on screen (lib/fingerprint.ts); the server refuses if it changed.
  async token(action: Action, targetId: string, contentSha256?: string): Promise<string> {
    const body = { action, target_id: targetId, ...(contentSha256 ? { content_sha256: contentSha256 } : {}) };
    const r = await call<{ token: string }>("/api/approval-tokens", json("POST", body));
    return r.token;
  },
  async approve(id: string, displayedSha256: string) {
    const t = await api.token("approve_draft", id, displayedSha256);
    return call<Draft>(`/api/drafts/${encodeURIComponent(id)}/approve`, withApproval(t));
  },
  async reject(id: string) {
    const t = await api.token("reject_draft", id);
    return call<Draft>(`/api/drafts/${encodeURIComponent(id)}/reject`, withApproval(t));
  },
  async release(invoiceId: string) {
    const t = await api.token("release_invoice", invoiceId);
    return call<Invoice>(`/api/invoices/${encodeURIComponent(invoiceId)}/release`, withApproval(t));
  },
  async exportExtf(month: string): Promise<{ filename: string; text: string; lines: number; blob: Blob }> {
    const t = await api.token("export_extf", month);
    const r = await fetch(`/api/export/extf?month=${encodeURIComponent(month)}`, { headers: { "x-approval-token": t } });
    if (!r.ok) throw new Error((await r.json()).detail ?? `${r.status}`);
    const buf = await r.arrayBuffer();
    const name = /filename="([^"]+)"/.exec(r.headers.get("content-disposition") ?? "")?.[1] ?? "EXTF.csv";
    return {
      filename: name,
      text: new TextDecoder("windows-1252").decode(buf),
      lines: Number(r.headers.get("x-booking-lines") ?? 0),
      blob: new Blob([buf], { type: "text/csv" }),
    };
  },
};
