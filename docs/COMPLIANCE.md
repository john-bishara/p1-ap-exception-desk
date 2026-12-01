# Compliance — AP Exception Desk

Status: portfolio demo on synthetic data. This is not legal or tax advice. Review with the client's data
protection officer and Steuerberater before any production use.

## 1. Delivery model
- **Client-hosted.** The tool runs on the client's own machine or server (Docker or local).
- **No freelancer data access.** The freelancer installs it and hands it over. Day-to-day operation needs no
  vendor access to invoices, supplier data or outputs.
- No hosted deployment, telemetry or analytics. Next.js telemetry is disabled in the image.

## 2. Data flows
| # | Flow | Data | Where it goes |
|---|---|---|---|
| 1 | E-invoice files (XRechnung/ZUGFeRD XML, PDF extractions) → API | invoice data incl. supplier contact person, email, phone, IBAN | local process; SQLite `data/apdesk.db` on the client's disk |
| 2 | POs, supplier master, Kontierung table → API | business data | local, read-only mount in Docker |
| 3 | Exception facts → **redactor** → LLM request log | IBAN, email, phone, contact names replaced by placeholders | `data/llm_requests.jsonl` (local) |
| 4a | Offline mode: redacted request → recorded output lookup | none leaves the machine | local fixtures |
| 4b | Live mode (opt-in: `APDESK_MODE=live` + the client's key): redacted request → Anthropic Messages API | redacted text only: invoice number, company name, rule IDs, amounts, line descriptions | Anthropic API (USA) |
| 4c | `claude-cli` mode (developer testing only, never on client data): redacted request → local Claude Code CLI → Anthropic | same redacted text as 4b | Anthropic, under the developer's own subscription terms |
| 5 | Placeholders re-inserted locally into the draft | contact name/email | local only |
| 6 | Approved draft → `outbox/` text file | email draft | local folder; **a human sends it** from their own mail client |
| 7 | EXTF export → CSV download | booking lines (amount, accounts, invoice no., date) | the human hands it to the Steuerberater |

No code path sends email, posts to another system or uploads to DATEV. A test asserts there is no
SMTP/IMAP use and no non-loopback network connection in the offline flow.

## 3. GDPR
- **Legal basis.**
  - Art. 6(1)(c): processing invoices is necessary for statutory bookkeeping and retention duties
    (HGB §§ 238, 257; AO § 147; UStG § 14).
  - Art. 6(1)(b): performing the supply contract with the supplier.
  - Supplier contact persons are processed only as far as needed to clarify the invoice.
- **Data minimisation.** A deterministic redactor masks IBAN, email, phone and person names (from the
  supplier contact fields) **before** any LLM request, live or recorded. Only the redacted prompt is logged.
- **Processor.** In live mode Anthropic acts as a processor for the redacted prompt. Conclude Anthropic's
  Data Processing Addendum (commercial terms) before using live mode. Live mode stays off by default.
- **International transfer (live mode).** Anthropic processes data in the USA. Rely on the EU–US Data
  Privacy Framework if Anthropic is certified at the time of use, otherwise on the Standard Contractual
  Clauses in Anthropic's DPA. Verify this at deployment time.
- **Remote support from outside the EU.** The freelancer is based in Egypt, which has **no EU adequacy
  decision**. If remote support with any access to personal data is ever needed (e.g. screen sharing on the
  client's machine), it requires:
  - the EU Standard Contractual Clauses (Commission Implementing Decision (EU) 2021/914, module 2
    controller→processor or module 3 as applicable);
  - a transfer impact assessment;
  - a data processing agreement under Art. 28.
  The default delivery model avoids this: no access to personal data, and support only on synthetic data or
  with data hidden.
- **Retention / deletion.** The SQLite DB, request log and outbox are local files under the client's control.
  Deleting `data/` and `outbox/` removes all tool-side copies. Originals are never modified.
- **Data subject rights.** Handled in the client's existing processes. The tool holds no data beyond copies
  of the invoices.

## 4. EU AI Act
- **Classification:** minimal risk.
  - AI drafts German explanations and supplier emails for AP clerks.
  - No Annex III use (no employment, credit scoring, essential services or biometric decisions).
  - No automated decision with legal effect: classification is rule-based and deterministic, and every
    external action needs a human.
- **Art. 50 transparency.** Text a model wrote is labelled **"KI-generiert"** in the UI and API
  (`ai_label`, `ai_generated`, `ai_model`); the flag comes from the actual source (a model recording, the
  live API or the CLI), not from a constant. Template text is labelled "Textvorlage (nicht KI-generiert)".
  Outbox files carry the same label in their `X-AP-Desk-Content` header.
- **AI literacy (Art. 4).** The handover includes a German one-page SOP explaining what the AI does and
  does not do.

## 5. Human approval
- Every external-facing action defaults to a **draft** and needs a human:
  - approving a supplier email;
  - releasing a PO-variance invoice;
  - exporting EXTF.
- These actions need a short-lived (300 s), single-use approval token bound to the action and target. Only
  the API issues it, after a UI click.
- MCP write tools and the n8n workflow cannot issue tokens. They only pass on a human-issued token.
- Rejected tokens are logged in the audit table.

## 6. Tax and GoBD
- **No tax advice.** Account (Konto/Gegenkonto) assignments come **only** from the client's
  `config/kontierung.csv`, BU-Schlüssel / Automatikkonto per VAT rate only from `config/extf.toml`; both are
  labelled "example — confirm with your Steuerberater", never from the LLM. The posting convention (one
  gross row per VAT group, "H" on the creditor account) must be confirmed by the Steuerberater.
- **GoBD.** This tool is **not an archive**.
  - It never modifies or deletes original files: fixtures are mounted read-only in Docker.
  - Originals stay in the client's existing GoBD-compliant archive / DMS.
  - Festschreibung is exported as 0, so the Steuerberater can still correct postings.

## 7. Third-party terms
| Third party | Use | Terms / constraints |
|---|---|---|
| **DATEV** (EXTF format) | file format built from DATEV's public developer-portal specification; column-heading row copied from DATEV's published example file | Developer Portal Terms of Use (PDF, 13.08.2024): file-format interfaces may be built without registration or partnership. Portal content only for implementing the interface; no republishing of the spec; **no DATEV logo; no claim of certification or partnership**. UI/README say "follows DATEV's published format; not DATEV-certified". |
| **KoSIT** xrechnung-testsuite v2026-08-31 | 33 official sample invoices (66 files) as test data | Apache License 2.0; LICENSE and NOTICE.md kept in `fixtures/kosit/standard/`; files unmodified. No claim of KoSIT certification or full EN 16931 validation. |
| **Anthropic API** | live mode only (opt-in, the client's own key) | Anthropic Commercial Terms of Service, Usage Policy, Data Processing Addendum. Model `claude-sonnet-5-5`; spend capped at USD 5 by config. Not used in the default offline mode. |
| **Claude Code CLI** | `claude-cli` mode, developer testing only (used once to record the offline outputs from synthetic fixtures) | The developer's own subscription terms; not a way to process a client's invoices. |
| **CEN EN 16931 / KoSIT schematron** | rule IDs referenced, rules re-implemented in Python | Rule IDs cited for traceability; no schematron files redistributed. |
| **n8n** | optional workflow export (JSON) | n8n Sustainable Use License applies to the client's own n8n instance; the export contains no n8n code. |
| Open-source dependencies | FastAPI, lxml, pydantic, MCP SDK, httpx, anthropic SDK, Next.js, React, Tailwind | permissive licences (MIT/BSD/Apache-2.0). |

## 8. Fixtures
All demo and held-out fixtures are **synthetic**:
- invented GmbH names, people, addresses, `.example` email domains and `0000` phone numbers;
- IBANs with valid checksums in the unused bank-code range `0000xxxx`.
The KoSIT samples are official public test data.
