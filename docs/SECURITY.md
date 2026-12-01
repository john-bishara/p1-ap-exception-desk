# SECURITY

## Step 4 — security-auditor review (2026-12-01)
The project's `security-auditor` agent definition (kept with the build logs, not in this repo) was created during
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
   the `Sec-Fetch-Site` / `Origin` headers against the UI proxy, and so edit drafts and mint tokens. The
   secret and the header check are a guard for a local demo (they keep MCP/n8n automations behind a human
   click), not authentication.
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
Run by the project `security-auditor` agent (registered by then), read-only, on the code at b2bc078.
- It verified that the Step-4 fixes H1, H2, M1, M3, M4, L1, L3 and L4 are present.
- M2 and L2 were partly fixed; it raised 6 notes.

| # | Sev | Finding | Status | Commit |
|---|---|---|---|---|
| N1 | med | no anti-framing headers → a remote page could frame the desk and trick a click (clickjacking) | **Fixed.** `Content-Security-Policy: frame-ancestors 'none'`, `X-Frame-Options: DENY`. | 0bed515 |
| N2 | med | invoice line id / rule messages with invoice values outside the data block | **Fixed.** Outside the block only rule IDs and diff kinds remain; all messages and values are inside, escaped. | 0dd52ca |
| N3 | low | body limit trusted Content-Length; proxy unbounded | **Fixed.** POST/PUT need a numeric Content-Length (411/400); the proxy caps bodies at 1 MB. | 0bed515 |
| N4 | low | `testserver` in the production host allowlist | **Fixed.** Added only by the test settings. | 0bed515 |
| N5 | low | UI secret world-readable (0644) | **Fixed.** 0600; in compose the UI container runs as the API's uid. The whole data volume is still mounted read-only into the UI (accepted: same trust domain, documented). | 0bed515 |
| N6 | note | draft could change between review and approve | **Fixed.** Approve tokens are bound to a hash of recipient + subject + body. Since the second review the hash comes from the text the UI *displayed* (sent with the click); the API refuses to issue a token if the stored draft differs, and draft edits (`PUT /api/drafts/{id}`) need the UI secret too. | 0dd52ca, second review |

The Step-8 code review (D26) also raised security-relevant items, all fixed in 0dd52ca:
- IBAN and supplier cross-check against master data (payment-diversion signal);
- the token flow for n8n/MCP (a UI action issues a one-time token);
- finding 9: forgeable `Sec-Fetch-Site`/`Origin` from non-browser local clients. This is covered by accepted residual risk 1, and the docs are reworded so they no longer overstate it.

**Sign-off: SIGN-OFF WITH NOTES** (auditor verdict). All notes above are fixed. The accepted residual risks 1–3 remain:
- a single-user local tool with the OS account as the trust boundary;
- sole-trader names in company names;
- no placeholder-provenance flag.
Re-tested after the fixes: 172 offline tests passed at the time, and the compose smoke test was re-run.

## Second independent review (2026-12-01)
Findings relevant to security, all with regression tests (`api/tests/test_review2.py`):
- approve tokens are now bound to the hash of the draft text the UI displayed (the server refuses to issue a token if the stored draft differs), and `PUT /api/drafts/{id}` needs the UI secret (it was unauthenticated);
- the docs no longer present the proxy header check or the UI secret as authentication: both are a local-demo guard (residual risk 1);
- a failed AI step can no longer leave a half-ingested invoice (one transaction per invoice);
- template text is no longer labelled KI-generiert.
