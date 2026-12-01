# TASKS — AP Exception Desk
Tags: `[S<n>]` = step, **R** = required, *O* = optional.

### Step 1: Plan and scaffold
- [x] [S1] R Write ARCHITECTURE.md, TASKS.md, docs/BUDGET.md (start time), docs/STATE.md
- [x] [S1] R git init; api/pyproject.toml (uv, py3.12), ui/ Next.js skeleton, manifests; record Commands
- [x] [S1] R .gitignore (.env, data/, outbox/, node_modules, .next), .env.example (`ANTHROPIC_API_KEY=` only), LICENSE MIT, .github/workflows/ci.yml (lint, typecheck, test-offline; not run)
- [x] [S1] R detect-secrets baseline + .githooks/pre-commit (scan only); run once
- [x] [S1] R .claude/agents/security-auditor.md (Read/Grep/Glob only)
- [x] [S1] R Setup run 1 (claude-automation-recommender) → docs/setup/run-1.diff, apply/reject per rules, log
- [x] [S1] R Commit `chore: scaffold and control plane`

### Step 2: Failing tests first
- [x] [S2] R Fresh subagent (sees only the fixture schema, label vocabulary, acceptance criteria) writes 6 held-out invoices + POs + expected.json into fixtures/heldout/
- [x] [S2] R Demo fixtures: 12 XML + 3 PDF-text/JSON, POs, suppliers, kontierung.csv, extf.toml, llm_recordings, expected.json, injected-instruction fixture
- [x] [S2] R Red tests for AC1–AC10 (+ per-rule unit tests, injection test, no-network-send test); confirm they fail on missing behaviour, not import errors
- [x] [S2] R Secret scan; commit `test: acceptance criteria (red)`

### Step 3: Core backend (one commit per checkbox)
- [x] [S3] R UBL + CII parsers → canonical Invoice
- [x] [S3] R PDF-text recorded-extraction loader
- [x] [S3] R Validation rules (≥12, IDs verified) + per-rule tests green
- [x] [S3] R PO matching with tolerances + line diff
- [x] [S3] R Classifier + SQLite store + ingest endpoint (AC1 green)
- [x] [S3] R Redactor + request log + RecordedProvider; explanations/drafts (AC4, AC5 green)
- [x] [S3] R Approval tokens, approve/reject/release endpoints, outbox writer, audit log
- [x] [S3] R EXTF export (download DATEV example, copy heading row) (AC6 green)
- [x] [S3] R MCP server (AC7 green)
- [x] [S3] R Live mode (AnthropicProvider behind flag, spend tracking); live smoke test, skipped and logged with no key
- [x] [S3] R Offline demo test (demo-local health test)
- [x] [S3] R Eval harness; commit offline baseline docs/eval/baseline.json (AC8)
- [x] [S3] R n8n workflow export + structure test (AC10)
- [x] [S3] R KoSIT official test invoices (xrechnung-testsuite v2026-08-31, standard business cases) in fixtures/kosit/standard/ + LICENSE + NOTICE.md; test: all parse with zero rule errors; eval adds official-sample false-error rate (user scope addition)
- [x] [S3] R Dockerfiles, .dockerignore, compose.yaml, test-docker passes (AC9)

### Step 4: Security check
- [x] [S4] R Run security-auditor; fix each finding (separate commits) or log it in docs/SECURITY.md

### Step 5: Setup run 2 and architecture check
- [x] [S5] R Setup run 2 → docs/setup/run-2.diff; log applied/rejected
- [x] [S5] R Compare code ↔ ARCHITECTURE.md; fix + log; commit `docs: architecture check before UI`

### Step 6: UI
- [x] [S6] R Next.js UI (frontend-design): mode badge, batch load + counts, exception detail (line diff, rule ID, KI-generiert explanation, redaction preview), draft edit + approve/reject, outbox list ("nothing was sent"), release variance, EXTF export with note, ROI panel (editable, estimates labelled)
- [x] [S6] R UI unit tests (ROI formula, proxy) in test-offline; lint + typecheck green
- [x] [S6] R code-simplifier pass; re-run tests; commit
- [ ] [S6] *O* Playwright e2e smoke test in CI — SKIPPED (optional; the Playwright MCP QA covered the demo script, D24)
- [x] [S6] *O* Extra UI polish: phone layout for line diffs + scroll-to-voucher (from QA)

### Step 7: Browser QA and README
- [x] [S7] R Playwright MCP run of DEMO_SCRIPT at 1440 px and 390 px; fix layout bugs (one commit each)
- [x] [S7] R Screenshots to docs/media/
- [ ] [S7] *O* Short GIF — SKIPPED (optional; time budget kept for required items, see Decisions D24)
- [x] [S7] R README (problem, media, ROI, Mermaid, quickstart ≤3 cmds, live mode, compliance, limitations incl. "mechanism demo on synthetic fixtures, not a real-world accuracy claim" and "structure-tested, not import-tested in n8n", Work with me + LinkedIn from PROFILE.md)
- [x] [S7] R docs/COMPLIANCE.md (GDPR basis, data flows, SCC paragraph, AI Act minimal risk + Art. 50, GoBD, DATEV terms, Anthropic terms)
- [ ] [S7] R security-auditor final sign-off in docs/SECURITY.md; commit

### Step 8: Review, DoD, retro
- [ ] [S8] R /code-review or a read-only subagent on `git diff <scaffold>..HEAD`; fix/log
- [ ] [S8] R Check F3 DoD; final docs/BUDGET.md
- [ ] [S8] R docs/RETRO.md + ../program/LESSONS.md; commit; stop
