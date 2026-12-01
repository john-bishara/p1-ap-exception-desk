# AP Exception Desk

**Matches inbound German e-invoices (XRechnung / ZUGFeRD) against purchase orders and flags price and quantity
variances.** EN 16931 validation failures land in the same queue, each explained in plain German.
Clean and approved invoices are exported as a CSV in DATEV's published EXTF format for the Steuerberater.
AI-drafted supplier correction emails are a secondary feature: they always wait for a human to approve them,
and nothing is ever sent automatically.

> Portfolio project on **synthetic data**. Mechanism demo, not a product.

## The problem and who has it

German companies have had to **receive** e-invoices since 2025-01-01. Issuing becomes mandatory on 2027-01-01
for firms above €800k turnover (§27(38) UStG).

About half of firms say receiving and processing e-invoices became *more* work: invoices fail validation, and
data can't be read. Small firms re-key XRechnung data by hand. Sources:
- [ZDH survey of ~2,000 craft firms, 2026-05-18](https://www.zdh.de/presse/veroeffentlichungen/pressemitteilungen/e-rechnung-fuer-betriebe-noch-mehr-aufwand-statt-entlastung/)
- [n8n forum, 2026-10-14](https://community.n8n.io/t/reading-xrechnung-and-zugferd-invoices-from-gmail-into-google-sheets-without-ai/321414)

**Who:** the AP clerk, the Buchhaltung lead or the CFO at a 10–500-person DACH SME. They use Lexware Office,
sevdesk or DATEV Unternehmen online and work with an external Steuerberater.

**The gap is PO matching.** Lexware Office validates e-invoices, but its help page says it does not check
whether the invoice matches your order. sevdesk, BuchhaltungsButler, GetMyInvoices and DATEV showed no PO
matching. PO matching exists in Candis (from €389/month) and Moss (quote only).

This desk does PO price/quantity matching against a plain CSV of purchase orders, then hands an EXTF file to
the Steuerberater.

## Demo

![62-second walkthrough of the demo script](docs/media/demo-960.gif)

Full resolution: [`docs/media/demo-1440.mp4`](docs/media/demo-1440.mp4) (62 s, offline mode, recorded from `docker compose up --build`).

| Desktop (1440 px) | Mobile (390 px) |
|---|---|
| ![PO variance with line diff](docs/media/01-po-variance-1440.png) | ![Queue on mobile](docs/media/05-mobile-390.png) |

More screenshots of the 90-second demo script are in [`docs/media/`](docs/media/):
1. load the batch;
2. open a PO variance;
3. open a validation error with the KI-generiert explanation and redaction preview;
4. approve a draft into the outbox;
5. export EXTF;
6. ROI panel.

## ROI (hypothesis, editable in the UI)

```
monthly_saving_EUR = invoices_per_month × exception_rate × minutes_saved_per_exception / 60 × loaded_hourly_cost
```

| Input | Default | Basis |
|---|---|---|
| invoices_per_month | 100 | ZDH reports ~1,200 invoices/year per firm |
| exception_rate | 0.15 | **estimate, no source** |
| minutes_saved_per_exception | 20 | **estimate, no source** |
| loaded_hourly_cost | €45 | Destatis 2025 labour cost per hour worked (published 2026-04-29) |

With the defaults the result is about **€225/month**. Avoided duplicate payments and late fees are **not**
counted. Two of the four inputs are estimates, so treat the result as a starting point for a conversation,
not a promise.

## Architecture

```mermaid
flowchart LR
  subgraph client["Client machine (Docker or local)"]
    F[("fixtures: XML e-invoices, PDF text, purchase_orders.csv, suppliers.csv")] --> P["Parse UBL + CII (hardened lxml)"]
    P --> V["EN 16931 / XRechnung rules (21 rule IDs)"]
    V --> M["PO match: price 2 pct, qty 0, qty x price, supplier and IBAN vs master data"]
    M --> C{"classify"}
    C -->|"validation_error or po_variance"| R["Redact IBAN, email, phone, names"]
    R --> L[("request log")]
    R --> LLM["Recorded AI outputs, or Claude API in live mode"]
    LLM --> D["Explanation and draft (KI-generiert, status draft)"]
    C -->|"clean"| X["EXTF export (Kontierung table only)"]
    UI["Next.js UI :3001 with runtime proxy"] -->|"human click issues approval token"| API["FastAPI :8001"]
    API --> D
    D -->|"approve"| O[("outbox files, nothing is sent")]
    API --> X
    MCP["MCP server: read tools and token-gated write tools"] --> API
    N8N["n8n workflow: Wait node for the human step"] --> API
  end
```

Module map, data flow, config flags and every build decision are in [`ARCHITECTURE.md`](ARCHITECTURE.md).

## Offline quickstart (no API key)

```bash
docker compose up --build
```

Open http://localhost:3001 and click **Load demo batch**. The `OFFLINE (recorded AI)` badge shows that no AI
call is made.

Without Docker: `bash scripts/demo-local.sh` (needs uv and Node 22).

## Live mode

Set `APDESK_MODE=live` and `ANTHROPIC_API_KEY` in your shell, then start as usual:

```bash
APDESK_MODE=live ANTHROPIC_API_KEY=... docker compose up --build
```

- Explanations and drafts then come from `claude-sonnet-5-5`. The prompt is redacted first and logged locally.
- Spend is estimated per call and capped at USD 5 (`APDESK_LIVE_SPEND_CAP_USD`). At the cap the desk refuses
  further live calls.
- Live mode was **not tested** in this build (no key available). The live smoke test is skipped with a logged
  reason.

## What is tested

| Check | Result (2026-12-01) |
|---|---|
| Offline suite (`pytest` + UI unit tests) | 172 Python tests (incl. 66 KoSIT cases) + 6 UI tests pass |
| Official **KoSIT XRechnung business cases (v2026-08-31)**, 33 cases / 66 files | all parse with **zero** rule errors from this desk |
| Held-out set (6 invoices written by a separate agent that never saw the code) | 6/6 labels, 2/2 failing rule IDs, see [`docs/eval/baseline.json`](docs/eval/baseline.json) |
| Docker smoke test (`docker compose`, both healthchecks, API through the UI proxy) | pass |

These results are a **mechanism demo on synthetic fixtures, not a real-world accuracy claim**. "Tested against
the official KoSIT XRechnung business cases" means our own rules raise no false errors on them. It is **not**
KoSIT certification, and this is **not** a full EN 16931 validator: there is no schematron and no KoSIT Java
validator.

Other parts of the desk:
- **EXTF export.** Follows DATEV's published format (header 700 / category 21 / version 13). The column-heading
  row is copied from DATEV's example file. **Not DATEV-certified**, and not test-imported into DATEV.
- **MCP server.** `uv run --project api python -m apdesk.mcp_server` provides:
  - read tools `list_exceptions` and `get_exception`;
  - write tools `approve_draft`, `reject_draft` and `export_extf`. These need a short-lived, single-use
    approval token that the UI issues on a click ("Issue approve/reject token" on a draft, or "Issue
    one-time export token"). The UI sends the hash of the draft text it displays; the API issues an approve
    token only if the stored draft still matches, and the token is void if the text changes afterwards.
  - This keeps automations behind a human click **in a local demo**. It is not authentication: the UI proxy
    recognises a "click" by browser headers that any local process can forge, and any process running as
    the same OS user can read the per-install secret and mint tokens itself (docs/SECURITY.md).
- **n8n.** [`integrations/n8n/ap_exception_desk.workflow.json`](integrations/n8n/ap_exception_desk.workflow.json)
  runs ingest, then a Wait node (the human approval step), then the export. It is **structure-tested, not
  import-tested in n8n**.

## Compliance summary

Full text: [`docs/COMPLIANCE.md`](docs/COMPLIANCE.md). Security review: [`docs/SECURITY.md`](docs/SECURITY.md).

- **GDPR.** Legal basis is Art. 6(1)(c) (bookkeeping duties) and 6(1)(b) (the contract). Supplier contact data
  is redacted before any AI request. The tool is client-hosted, and the freelancer has no data access.
  Remote support from outside the EU (Egypt has no adequacy decision) would require the EU Standard
  Contractual Clauses.
- **EU AI Act.** Minimal risk, with no Annex III use. All AI text is labelled **KI-generiert** (Art. 50).
- **Human approval.** No email is ever sent. Approved drafts go to an outbox folder for a person to send.
- **No tax advice.** Accounts and BU keys come only from your own `config/kontierung.csv`, labelled
  "example — confirm with your Steuerberater".
- **GoBD.** This is not an archive. Originals are never modified; fixtures are mounted read-only.
- **Third parties.**
  - DATEV: format built from the public spec; no logo, no certification claim.
  - KoSIT samples: Apache-2.0, kept unmodified with LICENSE and NOTICE.
  - Anthropic: terms apply in live mode only.

## Limitations

- Not a full EN 16931 / XRechnung validator: 21 Python rules, not the official schematron.
- PDF invoices use a **recorded** text extraction. There is no OCR and no live PDF extraction.
- PO matching needs a BT-13 order reference and seller item IDs that match the PO CSV. Invoices without an
  order reference skip matching.
- The EXTF posting convention needs confirmation by the client's Steuerberater: gross amount, "H" on the
  creditor account, BU key only from the table. Beraternummer, Mandantennummer and SKR in `config/extf.toml`
  are synthetic.
- The UI exports the demo month (Nov 2026) only, and there is no export ledger: exporting the same month twice duplicates bookings in DATEV. Fiscal-year start is client config.
- Credit notes (type 381) and non-EUR invoices are held from the export for the Steuerberater to book by hand.
- Single-user, local tool with no login. The approval tokens and the per-install UI secret are a local-demo
  guard, not authentication: anything running as the same OS user can read the secret, forge the browser
  headers the proxy checks, and mint tokens (docs/SECURITY.md). Put it behind your SSO before shared use.
- Not included: IMAP/SMTP, DATEV API upload, payments, GoBD archiving, multi-user auth, hosted deployment.
- The UI is in English; the AI explanations and supplier drafts are in German.

## Work with me

**E-Rechnung Exception Desk: Pilot**, €450 fixed (≈ $500; the price is an estimate).

- **Scope:**
  - one company's inbound supplier invoices, up to 300 a month;
  - the 12+ validation rules plus PO tolerance;
  - German supplier-email templates;
  - an EXTF export mapped to your Steuerberater's account rules.
- **Deliverables:**
  - the running tool on your machine (Docker or local);
  - a German one-page SOP;
  - a 60-minute handover call.
- **Timeline:** 5 working days.
- **Optional retainer:** €250/month for rule updates, new supplier formats and a monthly exception review.

Contact: [LinkedIn](https://www.linkedin.com/in/john-bishara-00243a284/)

## License

MIT, see [LICENSE](LICENSE). KoSIT test files under `fixtures/kosit/standard/` are Apache-2.0 (see their
LICENSE and NOTICE.md).
