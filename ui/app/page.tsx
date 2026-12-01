"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type DeskException, type Draft, type FileError, type Invoice, type Label, type LineDiff, type Mode, type OutboxItem } from "@/lib/api";
import { draftFingerprint } from "@/lib/fingerprint";
import { diffKindText, fileErrorSummary, modeBadgeText } from "@/lib/labels";
import { ROI_DEFAULTS, formatEur, monthlySaving, type RoiInputs } from "@/lib/roi";

const EXPORT_MONTH = "2026-11";

const STAMP: Record<Label, { text: string; className: string }> = {
  clean: { text: "Geprüft", className: "text-stamp-green" },
  validation_error: { text: "Formfehler", className: "text-stamp-plum" },
  po_variance: { text: "Abweichung", className: "text-stamp-red" },
};

const LABEL_NAME: Record<Label, string> = {
  clean: "Clean",
  validation_error: "Validation error",
  po_variance: "PO variance",
};

function Stamp({ label, large = false, released = false }: { label: Label; large?: boolean; released?: boolean }) {
  const s = released ? { text: "Freigegeben", className: "text-stamp-green" } : STAMP[label];
  return (
    <span className={`stamp ${large ? "stamp-lg stamp-in" : ""} ${s.className}`} aria-label={LABEL_NAME[label]}>
      {s.text}
    </span>
  );
}

// The label comes from the backend: "KI-generiert" only when a model actually wrote the text.
function AiTag({ label, model }: { label: string; model?: string | null }) {
  return (
    <span
      title={model ? `Model: ${model}` : undefined}
      className="inline-flex items-center rounded-sm border border-ink-soft/40 bg-paper px-1.5 py-0.5 text-xs font-bold text-ink-soft"
    >
      {label}
    </span>
  );
}

function diffValue(d: LineDiff, v: string | null) {
  return d.kind === "price" || d.kind === "line_amount" ? eur(v) : (v ?? "–");
}

function diffPct(d: LineDiff) {
  return d.deviation_pct != null
    ? `${Number(d.deviation_pct).toLocaleString("de-DE", { minimumFractionDigits: 2 })} %`
    : "–";
}

function draftStatusText(status: Draft["status"]) {
  if (status === "draft") return "draft, waiting for you";
  if (status === "approved_for_send") return "approved, in outbox";
  return "rejected";
}

function eur(v: string | null | undefined) {
  if (v == null) return "–";
  return new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR" }).format(Number(v));
}

export default function Desk() {
  const [mode, setMode] = useState<Mode | null>(null);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [exc, setExc] = useState<DeskException | null>(null);
  const [draftBody, setDraftBody] = useState("");
  const [outbox, setOutbox] = useState<OutboxItem[]>([]);
  const [fileErrors, setFileErrors] = useState<FileError[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string>("");
  const [automationToken, setAutomationToken] = useState<string | null>(null);
  const [exported, setExported] = useState<{ filename: string; text: string; lines: number } | null>(null);

  const refresh = useCallback(async () => {
    const [inv, out, errs] = await Promise.all([api.invoices(), api.outbox(), api.fileErrors()]);
    setInvoices(inv);
    setOutbox(out);
    setFileErrors(errs);
  }, []);

  useEffect(() => {
    api.health().then((h) => setMode(h.mode)).catch(() => setNotice("The desk API is not reachable. Start it, then reload."));
    refresh().catch(() => undefined);
  }, [refresh]);

  const current = invoices.find((i) => i.invoice_id === selected) ?? null;

  useEffect(() => {
    setExc(null);
    const id = current?.exception_id;
    if (!id) return;
    let stale = false; // a slower response for a previously selected invoice must never be shown
    api
      .exception(id)
      .then((e) => {
        if (stale) return;
        setExc(e);
        setDraftBody(e.draft?.body ?? "");
      })
      .catch((e: Error) => !stale && setNotice(`Could not load the exception: ${e.message}`));
    return () => {
      stale = true;
    };
  }, [current?.exception_id, current?.label]);

  const counts = useMemo(() => {
    const c = { clean: 0, validation_error: 0, po_variance: 0 };
    for (const i of invoices) c[i.label] += 1;
    return c;
  }, [invoices]);

  // Exceptions first, the differentiator (PO variance) on top.
  const ordered = useMemo(() => {
    const rank: Record<Label, number> = { po_variance: 0, validation_error: 1, clean: 2 };
    return [...invoices].sort((a, b) => rank[a.label] - rank[b.label] || a.invoice_id.localeCompare(b.invoice_id));
  }, [invoices]);

  async function run(fn: () => Promise<string | void>) {
    setBusy(true);
    setNotice("");
    try {
      const msg = await fn();
      if (msg) setNotice(msg);
    } catch (e) {
      setNotice(`Not done: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  const loadBatch = () =>
    run(async () => {
      const r = await api.ingest();
      await refresh();
      const loaded = `Loaded ${r.counts.total} invoices: ${r.counts.clean} clean, ${r.counts.total - r.counts.clean} exceptions.`;
      return [loaded, fileErrorSummary(r.file_errors)].filter(Boolean).join(" ");
    });

  const approve = () =>
    run(async () => {
      if (!exc?.draft) return;
      if (draftBody !== exc.draft.body) await api.editDraft(exc.draft.id, draftBody);
      // Bind the approval to exactly what is on screen: recipient, subject and the text in the editor.
      await api.approve(exc.draft.id, await draftFingerprint(exc.draft.recipient, exc.draft.subject, draftBody));
      setExc(await api.exception(exc.id));
      await refresh();
      return "Draft approved and placed in the outbox. Nothing was sent.";
    });

  const reject = () =>
    run(async () => {
      if (!exc?.draft) return;
      await api.reject(exc.draft.id);
      setExc(await api.exception(exc.id));
      return "Draft rejected.";
    });

  const release = () =>
    run(async () => {
      if (!current) return;
      await api.release(current.invoice_id);
      await refresh();
      return `${current.invoice_number} released for export.`;
    });

  // For n8n / MCP: a human click issues a one-time export token (5 min) to paste into the automation.
  const issueDraftToken = (action: "approve_draft" | "reject_draft") =>
    run(async () => {
      if (!exc?.draft) return;
      if (draftBody !== exc.draft.body) await api.editDraft(exc.draft.id, draftBody); // token covers this exact text
      const shown = action === "approve_draft" ? await draftFingerprint(exc.draft.recipient, exc.draft.subject, draftBody) : undefined;
      setAutomationToken(await api.token(action, exc.draft.id, shown));
      return `One-time ${action === "approve_draft" ? "approve" : "reject"} token for ${exc.draft.id} issued (5 minutes).`;
    });

  const issueAutomationToken = () =>
    run(async () => {
      const t = await api.token("export_extf", EXPORT_MONTH);
      setAutomationToken(t);
      return "One-time export token issued. It works once and expires in 5 minutes.";
    });

  const doExport = () =>
    run(async () => {
      const r = await api.exportExtf(EXPORT_MONTH);
      setExported(r);
      const url = URL.createObjectURL(r.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = r.filename;
      a.click();
      URL.revokeObjectURL(url);
      return `Exported ${r.lines} booking lines to ${r.filename}.`;
    });

  return (
    <div className="mx-auto max-w-[1360px] px-4 pb-16 sm:px-6">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b-2 border-ink py-5">
        <div>
          <h1 className="text-3xl font-bold leading-none sm:text-4xl">AP Exception Desk</h1>
          <p className="mt-1 text-ink-soft">Incoming e-invoices, checked against EN 16931 and your purchase orders.</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {mode && (
            <span
              data-testid="mode-badge"
              className={`figures rounded-sm px-2 py-1 text-sm font-bold text-sheet ${mode === "live" ? "bg-stamp-red" : "bg-ink"}`}
            >
              {modeBadgeText(mode)}
            </span>
          )}
          <button
            onClick={loadBatch}
            disabled={busy}
            className="rounded-sm border-2 border-ink bg-ink px-4 py-2 font-bold text-sheet hover:bg-ink-soft disabled:opacity-50"
          >
            Load demo batch
          </button>
        </div>
      </header>

      <p role="status" aria-live="polite" className="min-h-8 py-2 text-sm font-bold">
        {notice}
      </p>

      {invoices.length > 0 && (
        <dl className="figures mb-4 flex flex-wrap gap-x-8 gap-y-1 text-lg" aria-label="Counts per type">
          <div className="flex gap-2"><dt>Invoices</dt><dd className="font-bold">{invoices.length}</dd></div>
          <div className="flex gap-2 text-stamp-green"><dt>Clean</dt><dd className="font-bold">{counts.clean}</dd></div>
          <div className="flex gap-2 text-stamp-red"><dt>PO variance</dt><dd className="font-bold">{counts.po_variance}</dd></div>
          <div className="flex gap-2 text-stamp-plum"><dt>Validation error</dt><dd className="font-bold">{counts.validation_error}</dd></div>
        </dl>
      )}

      {fileErrors.length > 0 && (
        <section data-testid="file-errors" aria-label="Files not processed" className="sheet mb-4 border-l-4 border-stamp-red p-4">
          <h2 className="font-bold text-stamp-red">{fileErrorSummary(fileErrors)}</h2>
          <ul className="mt-2 space-y-1 text-sm">
            {fileErrors.map((e) => (
              <li key={`${e.batch}-${e.file}`} className="break-words">
                <span className="figures font-semibold">{e.file}</span> <span className="text-ink-soft">{e.error}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="grid gap-6 lg:grid-cols-[400px_1fr]">
        {/* Queue */}
        <section aria-label="Invoice queue">
          <h2 className="mb-2 text-xl font-semibold">Queue</h2>
          {invoices.length === 0 ? (
            <div className="sheet p-5 text-ink-soft">
              The queue is empty. Load the demo batch to check 15 synthetic supplier invoices.
            </div>
          ) : (
            <ul className="sheet divide-y divide-rule">
              {ordered.map((i) => (
                <li key={i.invoice_id}>
                  <button
                    onClick={() => {
                      setSelected(i.invoice_id);
                      // Single-column layout: the voucher sits below the queue, so bring it into view.
                      if (window.matchMedia("(max-width: 1023px)").matches) {
                        const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
                        requestAnimationFrame(() =>
                          document.getElementById("voucher")?.scrollIntoView({ behavior: reduce ? "auto" : "smooth" }),
                        );
                      }
                    }}
                    aria-current={selected === i.invoice_id}
                    className={`grid w-full grid-cols-[1fr_auto] items-center gap-2 px-4 py-3 text-left hover:bg-paper ${selected === i.invoice_id ? "bg-paper shadow-[inset_4px_0_0_var(--color-ink)]" : ""}`}
                  >
                    <span>
                      <span className="figures block font-semibold">{i.invoice_number}</span>
                      <span className="block truncate text-sm text-ink-soft">{i.seller_name}</span>
                    </span>
                    <span className="flex flex-col items-end gap-1">
                      <span className="figures text-sm">{eur(i.payable)}</span>
                      <Stamp label={i.label} released={i.released} />
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* Voucher */}
        <section id="voucher" aria-label="Invoice detail" className="min-w-0 scroll-mt-4">
          <h2 className="mb-2 text-xl font-semibold">Voucher</h2>
          {!current ? (
            <div className="sheet p-5 text-ink-soft">Select an invoice from the queue. Exceptions are listed first.</div>
          ) : (
            <article className="sheet relative p-5 sm:p-7">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <h3 className="figures text-2xl font-bold">{current.invoice_number}</h3>
                  {current.invoice_number !== current.invoice_id && (
                    <p className="figures text-xs text-ink-soft">Desk id {current.invoice_id}</p>
                  )}
                  <p className="text-ink-soft">
                    {current.seller_name}, {current.issue_date}, {current.syntax.toUpperCase()}
                    {current.po_reference ? `, order ${current.po_reference}` : ", no order reference"}
                  </p>
                  <p className="figures mt-1 text-lg">Payable {eur(current.payable)}</p>
                </div>
                <div className="flex flex-col items-end gap-3">
                  <Stamp key={current.invoice_id} label={current.label} released={current.released} large />
                  <span
                    data-testid="export-status"
                    className={`text-sm font-bold ${current.export_status === "exportable" ? "text-stamp-green" : "text-stamp-red"}`}
                  >
                    {current.export_status === "exportable" ? "Exportable" : "Held: not exported"}
                  </span>
                  {current.export_hold_reason && (
                    <span lang="de" className="max-w-[28ch] text-right text-xs text-ink-soft">{current.export_hold_reason}</span>
                  )}
                </div>
              </div>

              {current.diffs.length > 0 && (
                <div className="mt-6">
                  <h4 className="font-bold">Line differences against the purchase order</h4>
                  {/* Phones: one block per difference, so deviation and tolerance stay visible. */}
                  <ul className="figures mt-2 space-y-2 sm:hidden">
                    {current.diffs.map((d) => (
                      <li key={`m-${d.line_id}-${d.kind}`} className="border-b border-rule pb-2 text-sm">
                        <p className="font-semibold">
                          Line {d.line_id}, {diffKindText(d.kind)} <span className="font-normal text-ink-soft">{d.item_id}</span>
                        </p>
                        <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3">
                          <dt>Ordered</dt>
                          <dd>{diffValue(d, d.ordered)}</dd>
                          <dt>Invoiced</dt>
                          <dd className="font-bold text-stamp-red">{diffValue(d, d.invoiced)}</dd>
                          <dt>Deviation</dt>
                          <dd>{diffPct(d)}</dd>
                          <dt>Tolerance</dt>
                          <dd>{d.tolerance}</dd>
                        </dl>
                      </li>
                    ))}
                  </ul>
                  <div className="mt-2 hidden overflow-x-auto sm:block">
                    <table className="figures w-full min-w-[520px] text-left text-sm">
                      <thead className="border-b-2 border-ink">
                        <tr>
                          <th className="py-1 pr-3">Line</th>
                          <th className="py-1 pr-3">Check</th>
                          <th className="py-1 pr-3 text-right">Ordered</th>
                          <th className="py-1 pr-3 text-right">Invoiced</th>
                          <th className="py-1 pr-3 text-right">Deviation</th>
                          <th className="py-1">Tolerance</th>
                        </tr>
                      </thead>
                      <tbody>
                        {current.diffs.map((d) => (
                          <tr key={`${d.line_id}-${d.kind}`} className="border-b border-rule">
                            <td className="py-1.5 pr-3">{d.line_id} <span className="text-ink-soft">{d.item_id}</span></td>
                            <td className="py-1.5 pr-3">{diffKindText(d.kind)}</td>
                            <td className="py-1.5 pr-3 text-right">{diffValue(d, d.ordered)}</td>
                            <td className="py-1.5 pr-3 text-right font-bold text-stamp-red">{diffValue(d, d.invoiced)}</td>
                            <td className="py-1.5 pr-3 text-right">{diffPct(d)}</td>
                            <td className="py-1.5">{d.tolerance}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {current.label === "po_variance" && !current.released && (
                    <button onClick={release} disabled={busy} className="mt-3 rounded-sm border-2 border-ink px-3 py-1.5 text-sm font-bold hover:bg-paper disabled:opacity-50">
                      Accept variance and release for export
                    </button>
                  )}
                </div>
              )}

              {current.failures.length > 0 && (
                <div className="mt-6">
                  <h4 className="font-bold">Failed rules</h4>
                  <ul className="mt-2 space-y-1">
                    {current.failures.map((f) => (
                      <li key={f.rule_id} className="grid grid-cols-[auto_1fr] gap-3">
                        <span className="figures font-bold text-stamp-plum">{f.rule_id}</span>
                        <span>{f.message}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {current.label === "clean" && (
                <p className="mt-6 text-ink-soft">All rules passed and every line is within tolerance of the order. Nothing to do.</p>
              )}

              {exc && (
                <>
                  <div className="mt-6 border-l-4 border-ink-soft/50 pl-4">
                    <div className="flex items-center gap-2">
                      <h4 className="font-bold">Erklärung</h4>
                      <AiTag label={exc.ai_label} model={exc.ai_model} />
                    </div>
                    <p lang="de" className="mt-1 max-w-[70ch]">{exc.explanation_de}</p>
                  </div>

                  <details className="mt-4">
                    <summary className="cursor-pointer font-bold">What the AI saw (redacted)</summary>
                    <pre data-testid="redaction-preview" className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap bg-paper p-3 text-xs">{exc.redaction_preview}</pre>
                    <p className="mt-1 text-xs text-ink-soft">IBAN, email, phone and contact names are masked before any AI request.</p>
                  </details>

                  {exc.draft && (
                    <div className="mt-6">
                      <div className="flex flex-wrap items-center gap-2">
                        <h4 className="font-bold">Draft to supplier</h4>
                        <AiTag label={exc.draft.ai_label} model={exc.ai_model} />
                        <span className="text-sm text-ink-soft">Status: {draftStatusText(exc.draft.status)}</span>
                      </div>
                      <p className="mt-1 text-sm text-ink-soft">To: {exc.draft.recipient ?? "add the recipient by hand"}<br />Subject: {exc.draft.subject}</p>
                      <label htmlFor="draft" className="sr-only">Draft text</label>
                      <textarea
                        id="draft"
                        lang="de"
                        value={draftBody}
                        onChange={(e) => setDraftBody(e.target.value)}
                        disabled={exc.draft.status !== "draft"}
                        rows={9}
                        className="mt-2 w-full border border-rule bg-sheet p-3 font-[inherit] disabled:bg-paper"
                      />
                      {exc.draft.status === "draft" && (
                        <div className="mt-2 flex flex-wrap gap-3">
                          <button onClick={approve} disabled={busy} className="rounded-sm bg-stamp-green px-4 py-2 font-bold text-sheet disabled:opacity-50">
                            Approve
                          </button>
                          <button onClick={reject} disabled={busy} className="rounded-sm border-2 border-ink px-4 py-2 font-bold disabled:opacity-50">
                            Reject
                          </button>
                          <span className="self-center text-sm text-ink-soft">Approving writes the email to the outbox. It is never sent automatically.</span>
                        </div>
                      )}
                      {exc.draft.status === "draft" && (
                        <details className="mt-3 text-sm">
                          <summary className="cursor-pointer font-bold">Approve or reject from an MCP client</summary>
                          <p className="mt-1 text-ink-soft">
                            Issue a one-time token for this draft. It is valid for 5 minutes and only for the text shown above.
                          </p>
                          <div className="mt-2 flex flex-wrap gap-2">
                            <button onClick={() => issueDraftToken("approve_draft")} disabled={busy} className="rounded-sm border-2 border-ink px-3 py-1.5 font-bold disabled:opacity-50">
                              Issue approve token
                            </button>
                            <button onClick={() => issueDraftToken("reject_draft")} disabled={busy} className="rounded-sm border-2 border-ink px-3 py-1.5 font-bold disabled:opacity-50">
                              Issue reject token
                            </button>
                          </div>
                          {automationToken && (
                            <code className="mt-2 block break-all bg-paper p-2 text-xs">{automationToken}</code>
                          )}
                        </details>
                      )}
                    </div>
                  )}
                </>
              )}
            </article>
          )}
        </section>
      </div>

      <div className="mt-8 grid gap-6 lg:grid-cols-3">
        <section aria-label="Outbox" className="sheet p-5">
          <h2 className="text-xl font-semibold">Outbox</h2>
          <p className="text-sm text-ink-soft">Approved drafts. Nothing was sent: a person sends them from their own mail client.</p>
          {outbox.length === 0 ? (
            <p className="mt-3 text-ink-soft">No approved drafts yet.</p>
          ) : (
            <ul className="mt-3 space-y-2">
              {outbox.map((o) => (
                <li key={o.draft_id} className="border-b border-rule pb-2">
                  <span className="figures block font-semibold">{o.file}</span>
                  <span className="block text-sm">{o.subject}</span>
                  <span className="text-sm font-bold text-stamp-green">Nothing was sent</span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section aria-label="DATEV export" className="sheet p-5">
          <h2 className="text-xl font-semibold">Hand-off to the Steuerberater</h2>
          <p className="text-sm text-ink-soft">Only clean and released invoices are included. Accounts come from your Kontierung table.</p>
          <button onClick={doExport} disabled={busy || invoices.length === 0} className="mt-3 rounded-sm border-2 border-ink bg-ink px-4 py-2 font-bold text-sheet disabled:opacity-50">
            Export DATEV EXTF (Nov 2026)
          </button>
          <p className="mt-2 text-sm">Follows DATEV&apos;s published format; not DATEV-certified.</p>
          <details className="mt-3 text-sm">
            <summary className="cursor-pointer font-bold">Approve the export for n8n or an MCP client</summary>
            <p className="mt-1 text-ink-soft">
              Automations cannot approve on their own. Issue a one-time token for the Nov 2026 export and paste it
              into the waiting n8n run or the MCP tool call.
            </p>
            <button onClick={issueAutomationToken} disabled={busy} className="mt-2 rounded-sm border-2 border-ink px-3 py-1.5 font-bold disabled:opacity-50">
              Issue one-time export token
            </button>
            {automationToken && (
              <code data-testid="automation-token" className="mt-2 block break-all bg-paper p-2 text-xs">{automationToken}</code>
            )}
          </details>
          {exported && (
            <div className="mt-3">
              <p className="figures text-sm font-bold">{exported.filename}: {exported.lines} booking lines</p>
              <pre data-testid="extf-preview" className="mt-1 max-h-48 overflow-auto bg-paper p-2 text-[11px] leading-snug">
                {exported.text.split("\r\n").slice(0, 4).map((l) => (l.length > 160 ? `${l.slice(0, 160)}…` : l)).join("\n")}
              </pre>
            </div>
          )}
        </section>

        <RoiPanel />
      </div>
    </div>
  );
}

function RoiPanel() {
  const [v, setV] = useState<RoiInputs>(ROI_DEFAULTS);
  const field = (key: keyof RoiInputs, label: string, note: string, step: string) => (
    <label className="grid grid-cols-[1fr_96px] items-center gap-2 text-sm">
      <span>
        {label}
        <span className="block text-xs text-ink-soft">{note}</span>
      </span>
      <input
        type="number"
        min="0"
        step={step}
        value={v[key]}
        onChange={(e) => setV({ ...v, [key]: Number(e.target.value) })}
        className="figures border border-rule bg-sheet px-2 py-1 text-right"
      />
    </label>
  );
  return (
    <section aria-label="ROI" className="sheet p-5">
      <h2 className="text-xl font-semibold">What it saves</h2>
      <p data-testid="roi-saving" className="figures mt-1 text-3xl font-bold">{formatEur(monthlySaving(v))}<span className="text-base font-semibold text-ink-soft"> per month</span></p>
      <div className="mt-3 space-y-2">
        {field("invoicesPerMonth", "Invoices per month", "ZDH survey: ~1,200 a year per firm", "1")}
        {field("exceptionRate", "Exception rate", "Estimate, no source", "0.01")}
        {field("minutesSavedPerException", "Minutes saved per exception", "Estimate, no source", "1")}
        {field("loadedHourlyCost", "Hourly labour cost (EUR)", "Destatis 2025", "1")}
      </div>
      <p className="mt-3 text-xs text-ink-soft">Avoided duplicate payments and late fees are not counted.</p>
    </section>
  );
}
