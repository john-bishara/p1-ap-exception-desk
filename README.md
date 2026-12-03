# AP Exception Desk

![Demo walkthrough: load batch, PO variance, validation error, approve draft, DATEV export, ROI](docs/media/demo-960.gif)

For AP clerks and Buchhaltung leads at 10–500-person German SMEs. The desk checks incoming e-invoices
(XRechnung / ZUGFeRD) against your purchase orders and flags price and quantity differences. It puts
EN 16931 validation failures in the same queue, each with an explanation in plain German, and hands clean
invoices to the Steuerberater as a DATEV EXTF CSV. AI-drafted correction emails to suppliers wait for a person
to approve them; nothing is ever sent. Full-resolution video: [`docs/media/demo-1440.mp4`](docs/media/demo-1440.mp4).

> Portfolio project on **synthetic data**. Mechanism demo, not a product.

## Quickstart

```bash
docker compose up --build        # then open http://localhost:3001 and click "Load demo batch"
bash scripts/demo-local.sh       # without Docker (needs uv and Node 22)
```

AI modes (`APDESK_MODE`): `offline` (default) replays recorded model output, `live` uses the client's own
Claude API key, and `claude-cli` is only for local testing on the developer's own Claude subscription.

## How it works

```mermaid
flowchart LR
  subgraph client["Client machine (Docker or local)"]
    F[("fixtures: XML e-invoices, PDF text, purchase_orders.csv, suppliers.csv")] --> P["Parse UBL + CII (hardened lxml)"]
    P --> V["EN 16931 rules, BR-DE only for XRechnung (22 rule IDs)"]
    V --> M["PO match: price 2 pct per PO line, qty 0 incl. earlier invoices, unit, currency, line net"]
    V --> S["Master data: supplier known, VAT ID, PO owner, IBAN, duplicate check"]
    M --> C{"classify"}
    S --> C
    C -->|"validation_error or po_variance"| R["Redact IBAN, email, phone, names"]
    R --> L[("request log")]
    R --> LLM["Recorded model output (offline), Claude API (live) or Claude Code CLI (local test)"]
    LLM --> D["Explanation and draft (KI-generiert only if a model wrote it, status draft)"]
    C -->|"clean"| X["EXTF-style export: one row per VAT group (config tables only)"]
    UI["Next.js UI :3001 with runtime proxy"] -->|"human click issues approval token"| API["FastAPI :8001"]
    API --> D
    D -->|"approve"| O[("outbox files, nothing is sent")]
    API --> X
    MCP["MCP server: read tools and token-gated write tools"] --> API
    N8N["n8n workflow: Wait node for the human step"] --> API
  end
```

- Parses UBL and CII XRechnung / ZUGFeRD; PDF invoices use a recorded text extraction.
- 22 EN 16931 / XRechnung rules, reported by rule ID.
- PO matching per line: price (2 % tolerance), quantity including earlier invoices, unit, currency.
- Master-data checks: known supplier, VAT ID, PO owner, payee IBAN, exact duplicates.
- Supplier contact data is redacted before any AI call. The model writes only explanations and drafts; labels and the export are deterministic code.
- Approved drafts go to an outbox folder. Nothing is sent.
- The DATEV export is EXTF-style, one row per VAT group. It follows DATEV's published format; not DATEV-certified. Confirm the posting convention with your Steuerberater.
- An MCP server and an n8n workflow can trigger writes only with a one-time token from a click in the UI.

## Results

| Check | Result |
|---|---|
| Held-out invoices, labels (written independently of the code) | 6/6 (n=6) |
| Held-out failing rule IDs found | 2/2 |
| Held-out variance lines flagged | 2/2 |
| Official KoSIT XRechnung business cases v2026-08-31 | 0 false errors on 66 files (33 cases) |
| Offline test suite | 245 Python + 14 UI tests pass |

Synthetic fixtures, not a real-world accuracy claim. The KoSIT check shows only that the desk raises no false
errors on valid samples; it is not KoSIT certification.

## Limitations

- Not a full EN 16931 validator: 22 Python rules, no official schematron.
- No OCR and no live PDF extraction.
- PO matching needs an order reference (BT-13) and item IDs that match the PO CSV.
- Credit notes, non-EUR and unmapped VAT categories are held for manual booking.
- Single-user local tool with no login. Put it behind your SSO before shared use.
- No email sending, DATEV upload, payments or GoBD archive.

Built with Claude Code under my direction: I set the requirements and reviewed the spec, tests and results.

## Work with me

Questions or a pilot idea? Contact: [LinkedIn](https://www.linkedin.com/in/john-bishara-00243a284/)

**More detail:** [architecture](ARCHITECTURE.md) · [evaluation](docs/EVAL.md) · [security](docs/SECURITY.md) ·
[compliance](docs/COMPLIANCE.md) · [screenshots](docs/media/). MIT [license](LICENSE); KoSIT samples in `fixtures/kosit/standard/` are Apache-2.0.
