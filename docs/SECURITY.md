# Security review

Scope: the FastAPI backend, the Next.js UI proxy, the MCP server, the n8n workflow and the Docker setup.
The code was reviewed three times (2026-12-01). Each finding below has a regression test
(`api/tests/test_security.py`, `test_review_fixes.py`, `test_review2.py`). Secrets handling and the XML
parser had no findings.

## Findings and fixes

| # | Sev | Finding | Fix | Commit |
|---|---|---|---|---|
| H1 | high | `POST /api/approval-tokens` unauthenticated: any local process / n8n / MCP client could mint a token and approve, release or export | Issuance needs a per-install UI secret (`data/ui_secret`, random, never in git or images). Only the UI proxy reads it and adds it only for same-origin browser POSTs (`Sec-Fetch-Site: same-origin` + allowed `Origin`). The API logs `token_issue_denied`. | b7876e1 |
| H2 | high | compose published 8001/3001 on all interfaces → LAN access | Both ports bound to `127.0.0.1`. | b7876e1 |
| M1 | med | re-ingest of a changed invoice kept `released=1` → exported without new approval; stale drafts | A content change revokes the release and regenerates unapproved drafts. Export needs `released AND label='po_variance'`. | 40cc611 |
| M2 | med | prompt data block could be closed by supplier text; supplier fields outside the block | All supplier-controlled values, invoice line ids and rule messages sit inside `<rechnungsdaten>`, with `<`/`>` escaped; outside it only rule IDs and diff kinds remain. The model output only fills text fields. | 486c8e9, 0dd52ca |
| M3 | med | no Host/Origin checks → DNS rebinding | API `TrustedHostMiddleware` (localhost, 127.0.0.1, ::1, api) plus a Host allowlist in the UI proxy. `testserver` is added only by the test settings. | b7876e1, 0bed515 |
| M4 | med | redaction gaps (hyphenated/lowercase IBAN, `(0221) 123456`, `0221-123456`, non-IBAN account ids) | Broader patterns, plus literal masking of the invoice's own IBAN/email/phone and all supplier-master values. | 486c8e9 |
| M5 | med | no anti-framing headers → clickjacking | `Content-Security-Policy: frame-ancestors 'none'`, `X-Frame-Options: DENY`. | 0bed515 |
| M6 | med | a draft could change between review and approve; `PUT /api/drafts/{id}` was unauthenticated | Approve tokens are bound to a hash of recipient + subject + the body the UI displayed; the API refuses to issue a token if the stored draft differs. Draft edits need the UI secret. | 0dd52ca, third review |
| M7 | med | payee IBAN and supplier not checked against master data (payment-diversion signal) | Unknown supplier, VAT-ID mismatch and IBAN mismatch are exceptions. | 0dd52ca |
| L1 | low | one bad file / unusable invoice id aborted the whole ingest | Per-file errors are returned in `file_errors` and shown in the UI. | 40cc611 |
| L2 | low | no request body limit; limit trusted Content-Length; proxy unbounded | Requests over 1 MB get 413; POST/PUT need a numeric Content-Length (411/400); the proxy caps bodies at 1 MB. | b7876e1, 0bed515 |
| L3 | low | n8n month interpolated into URL | Sent via `queryParameters`. | c457e89 |
| L4 | low | outbox header injection via subject/recipient; recipient taken from invoice | CR/LF stripped, subject edits reject newlines, recipient only from `suppliers.csv`. | efe131a |
| L5 | low | UI secret world-readable (0644) | 0600; in compose the UI container runs as the API's uid. The data volume is mounted read-only into the UI (same trust domain). | 0bed515 |
| L6 | low | a failed AI step could leave a half-ingested invoice; template text was labelled KI-generiert | One transaction per invoice, AI step first; templates are labelled "Textvorlage (nicht KI-generiert)". | third review |

## Accepted residual risks
1. **Same-machine processes.** A process running as the same OS user can read `data/ui_secret` or forge
   the `Sec-Fetch-Site` / `Origin` headers against the UI proxy, and so edit drafts and mint tokens. The
   secret and the header check are a guard for a local demo (they keep MCP/n8n automations behind a human
   click), not authentication.
   - *Reason:* this is a single-user, client-hosted desktop tool; multi-user authentication is out of scope.
     The OS account is the trust boundary.
   - *Recommendation for production:* put the UI behind the company SSO / reverse-proxy login.
2. **Person names inside company names** (sole traders, e.g. "Malerei Hans Müller") are not redacted.
   - *Reason:* the company name is needed for a useful draft. Supplier contact persons are redacted.
   - Documented in COMPLIANCE.md as a limitation.
3. **No flag for drafts whose placeholders were not in the prompt.**
   - *Reason:* re-identification only substitutes placeholders from this invoice's own redaction mapping, so
     invented placeholders stay literal and visible to the reviewing human.
