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
The recording, and screenshots 03 and 04, show the **earlier build**: its offline texts were hand-written
and wrongly labelled KI-generiert. Screenshots 01, 02 and 05 show the current build with recorded model output.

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
    P --> V["EN 16931 rules, BR-DE only for XRechnung (22 rule IDs)"]
    V --> M["PO match: price 2 pct per PO line, qty 0 incl. earlier invoices, unit, currency, line net"]
    V --> S["Master data: supplier known, VAT ID, PO owner, IBAN; duplicate check"]
    M --> C{"classify"}
    S --> C
    C -->|"validation_error or po_variance"| R["Redact IBAN, email, phone, names"]
    R --> L[("request log")]
    R --> LLM["Recorded model output (offline), Claude API (live) or Claude Code CLI (local test)"]
    LLM --> D["Explanation and draft (KI-generiert only if a model wrote it; status draft)"]
    C -->|"clean"| X["EXTF-style export: one row per VAT group (config tables only)"]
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
call is made: explanations and drafts are replayed from `fixtures/llm_recordings/`.

Without Docker: `bash scripts/demo-local.sh` (needs uv and Node 22).

## AI modes

`APDESK_MODE` selects where explanations and supplier drafts come from. Validation, PO matching, labels and
the EXTF export are deterministic code in every mode; the model never touches them.

| Mode | Source of the text | For whom |
|---|---|---|
| `offline` (default) | Recordings in `fixtures/llm_recordings/`. They are **real model output**, recorded once on 2026-12-01 with the Claude Code CLI (`claude-sonnet-5-5`, each file says `model`, `source`, `recorded_at`). Without a recording the desk uses a fixed template, labelled "Textvorlage (nicht KI-generiert)". | demos, tests, CI |
| `live` | Claude API, `claude-sonnet-5-5`, with **the client's own** `ANTHROPIC_API_KEY`. Spend is estimated per call and capped (`APDESK_LIVE_SPEND_CAP_USD`, default USD 5). | client deployments |
| `claude-cli` | The locally installed, logged-in Claude Code CLI, called with `claude -p --output-format json`, no tools, no MCP, a timeout and a per-call budget. Host only (not in Docker; without the CLI the desk falls back to offline). | **local testing on the developer's own subscription only** |

```bash
APDESK_MODE=live ANTHROPIC_API_KEY=... docker compose up --build   # a client's deployment
APDESK_MODE=claude-cli bash scripts/demo-local.sh                     # developer, local test
uv run --project api python -m apdesk.eval.record                     # re-record offline outputs (claude-cli)
```

- In every mode the prompt is redacted (IBAN, email, phone, contact names) and logged locally **before** the
  call, and supplier text sits inside an escaped data block.
- A failed AI step (refusal, cut-off output, timeout, bad JSON, spend cap) leaves the invoice in the queue
  with "KI-Erklärung ausstehend"; the next ingest retries. A template is never presented as AI output.
- `live` mode is covered by unit tests against a mocked SDK client only; it was **not run against the API** in
  this build (no key). `claude-cli` mode was run once to make the recordings (11 calls: 7 demo + 4 held-out
  exceptions).
- `claude-cli` uses the developer's personal Claude subscription. It is not a way to run the desk for a client.

## What is tested

| Check | Result (2026-12-01) |
|---|---|
| Offline suite (`pytest` + UI unit tests) | 244 Python tests (incl. 66 KoSIT cases) + 14 UI tests pass |
| Official **KoSIT XRechnung business cases (v2026-08-31)**, 33 cases / 66 files | all parse; this desk's own rules raise **zero** errors on them |
| Held-out set (6 invoices written by a separate agent that never saw the code) | 6/6 labels, 2/2 failing rule IDs, 2/2 variance lines, see [`docs/eval/baseline.json`](docs/eval/baseline.json) |
| Recorded AI text, held-out exceptions (4) | 4/4 from a model; 4/4 drafts name the invoice; 4/4 name every rule ID / variance line (string heuristics, not a quality score) |
| Docker smoke test (`docker compose`, both healthchecks, API through the UI proxy) | pass |

These results are a **mechanism demo on synthetic fixtures, not a real-world accuracy claim**. The held-out
labels are deterministic code, so the AI mode does not change them. "Tested against the official KoSIT
XRechnung business cases" means only that this desk's 22 rules raise no false errors on those valid samples;
it says nothing about catching every error. It is **not** KoSIT certification and **not** KoSIT validation,
and this is **not** a full EN 16931 validator: there is no schematron and no KoSIT Java validator.

Other parts of the desk:
- **EXTF export.** EXTF-style CSV following DATEV's published format (header 700 / category 21 / version 13).
  The column-heading row is copied from DATEV's example file. One booking row per VAT group of the invoice,
  with the BU key or automatic account for that rate from `config/extf.toml` (example values). **Not
  DATEV-certified**, not test-imported into DATEV; confirm the posting convention with your Steuerberater.
- **Checks against master data.** Every invoice is checked against `suppliers.csv`: the seller must be known,
  its VAT ID must match, the PO must belong to it, and the payee IBAN (any credit-transfer code) must be the
  master-data IBAN. A second document with the same supplier, invoice number and gross amount is flagged as a
  possible duplicate, and the quantity check includes what earlier invoices already billed on the PO.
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
- **EU AI Act.** Minimal risk, with no Annex III use. Text a model wrote is labelled **KI-generiert**
  (Art. 50); template text is labelled as a template, not as AI output.
- **Human approval.** No email is ever sent. Approved drafts go to an outbox folder for a person to send.
- **No tax advice.** Accounts come only from your own `config/kontierung.csv`, BU keys / automatic accounts
  per VAT rate only from `config/extf.toml`; both are labelled "example — confirm with your Steuerberater".
- **GoBD.** This is not an archive. Originals are never modified; fixtures are mounted read-only.
- **Third parties.**
  - DATEV: format built from the public spec; no logo, no certification claim.
  - KoSIT samples: Apache-2.0, kept unmodified with LICENSE and NOTICE.
  - Anthropic: terms apply in `live` mode (the client's API account) and `claude-cli` mode (the developer's
    own subscription, local testing only).

## Limitations

- Not a full EN 16931 / XRechnung validator: 22 Python rules, not the official schematron. BR-DE-* rules run
  only when BT-24 names XRechnung; the IBAN checksum for other invoices is the local rule `AP-IBAN-01`.
- PDF invoices use a **recorded** text extraction. There is no OCR and no live PDF extraction.
- PO matching needs a BT-13 order reference and seller item IDs that match the PO CSV. Invoices without an
  order reference skip matching (they still get the master-data checks).
- The PO ledger only knows invoices ingested into this desk, in ingest order; partial deliveries are flagged
  until the PO is billed in full, and credit notes do not reduce the ledger. The duplicate check is exact
  (same supplier, invoice number and gross amount); near-duplicates are not detected.
- The EXTF posting convention needs confirmation by the client's Steuerberater: one gross row per VAT group,
  "H" on the creditor account ("S" for a negative group), BU keys only from the table. An invoice with a VAT
  category the table does not map (e.g. reverse charge) is held with a reason. Beraternummer,
  Mandantennummer and SKR in `config/extf.toml` are synthetic.
- The UI exports the demo month (Nov 2026) only, and there is no export ledger: exporting the same month twice duplicates bookings in DATEV. Fiscal-year start is client config.
- Credit notes (type 381) and non-EUR invoices are held from the export for the Steuerberater to book by hand.
- Single-user, local tool with no login. The approval tokens and the per-install UI secret are a local-demo
  guard, not authentication: anything running as the same OS user can read the secret, forge the browser
  headers the proxy checks, and mint tokens (docs/SECURITY.md). Put it behind your SSO before shared use.
- Not included: IMAP/SMTP, DATEV API upload, payments, GoBD archiving, multi-user auth, hosted deployment.
- The UI is in English; the AI explanations and supplier drafts are in German.
- The recorded AI texts were produced once and are replayed; their checks in the eval are string heuristics.
  `live` mode has only been tested against a mocked SDK.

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
