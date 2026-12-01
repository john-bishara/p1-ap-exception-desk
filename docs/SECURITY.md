# SECURITY

## Step 4 — security-auditor review (2026-12-01)
The project's `security-auditor` agent definition (`.claude/agents/security-auditor.md`) was created during
this session, so the session could not load it as a typed subagent. Its exact brief ran on a read-only
general-purpose subagent (Read/Grep/Glob only, no edits). Decision D17 in ARCHITECTURE.md.

Result: 2 high, 3 medium and 4 low findings. Secrets handling and the XML parser had no findings.

| # | Sev | Finding | Status | Commit |
|---|---|---|---|---|
| H1 | high | `POST /api/approval-tokens` unauthenticated: any local process / n8n / MCP client could mint a token and approve, release or export | **Fixed.** Issuance needs a per-install UI secret (`data/ui_secret`, random, never in git or images). Only the UI proxy reads it and adds it only for same-origin browser POSTs (`Sec-Fetch-Site: same-origin` + allowed `Origin`). The API logs `token_issue_denied`. | b7876e1 |
| H2 | high | compose published 8001/3001 on all interfaces → LAN access | **Fixed.** Both ports bound to `127.0.0.1`. | b7876e1 |
| M1 | med | re-ingest of a changed invoice kept `released=1` → exported without new approval; stale drafts | **Fixed.** A content change revokes the release and regenerates unapproved drafts. Export needs `released AND label='po_variance'`. | 40cc611 |
| M2 | med | prompt data block could be closed by supplier text; supplier fields outside the block | **Fixed.** All supplier-controlled values sit inside `<rechnungsdaten>`, and `<`/`>` are escaped. The LLM output still only fills text fields. | 486c8e9 |
| M3 | med | no Host/Origin checks → DNS rebinding | **Fixed.** API `TrustedHostMiddleware` (localhost, 127.0.0.1, ::1, api) plus a Host allowlist in the UI proxy. | b7876e1 |
| M4 | med | redaction gaps (hyphenated/lowercase IBAN, `(0221) 123456`, `0221-123456`, non-IBAN account ids) | **Fixed.** Broader patterns, plus literal masking of the invoice's own IBAN/email/phone and all supplier-master values. | 486c8e9 |
| L1 | low | one bad file / unusable invoice id aborted the whole ingest | **Fixed.** Per-file errors are returned in `file_errors`. | 40cc611 |
| L2 | low | no request body limit | **Fixed.** Requests over 1 MB get 413. | b7876e1 |
| L3 | low | n8n month interpolated into URL | **Fixed.** Sent via `queryParameters`. | c457e89 |
| L4 | low | outbox header injection via subject/recipient; recipient taken from invoice | **Fixed.** CR/LF stripped, subject edits reject newlines, recipient only from `suppliers.csv`. | efe131a |

### Accepted residual risks (logged, not fixed)
1. **Same-machine processes.** A process running as the same OS user can read `data/ui_secret` or forge
   browser headers against the UI proxy, and so mint a token.
   - *Reason:* this is a single-user, client-hosted desktop tool. Multi-user authentication is explicitly out
     of scope (OUT_OF_SCOPE: "multi-user auth"). The OS account is the trust boundary.
   - *Recommendation for production:* put the UI behind the company SSO / reverse-proxy login.
2. **Person names inside company names** (sole traders, e.g. "Malerei Hans Müller") are not redacted.
   - *Reason:* the company name is needed for a useful draft. Supplier contact persons are redacted.
   - Documented in COMPLIANCE.md as a limitation.
3. **"Flag drafts whose placeholders were not in the prompt."** Not added.
   - *Reason:* `reidentify` only substitutes placeholders from this invoice's own redaction mapping, so
     invented placeholders stay literal and visible to the reviewing human.

## Final sign-off (Step 7)
(pending)
