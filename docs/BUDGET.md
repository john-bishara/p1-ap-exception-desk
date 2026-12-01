# BUDGET

- Budget: 270 min or 500 tool calls, whichever first. Live API cap: USD 5.
- Start (plan approved): 2026-12-01 02:03:50 +0200
- Tool calls are counted by the builder (estimate, counted from approval).

| Checkpoint | Elapsed (min) | Tool calls | Live spend (USD) |
|---|---|---|---|
| start | 0 | 0 | 0.00 |
| Step 1 scaffold commit | 13 | ~24 | 0.00 |
| Step 2 red tests | 32 | ~54 | 0.00 |
| Step 3 backend (pre-docker) | 45 | ~112 | 0.00 |
| Step 4 security fixes | 51 | ~150 | 0.00 |
| Step 7 QA + README | 73 | ~225 | 0.00 |
| Step 8 review fixes + final checks | 88 | ~300 | 0.00 |
| Step 8 advisor fixes + re-walk + final verification | 100 | ~395 | 0.00 |

## Final figures
- Elapsed: **100 min** of 270 (system clock, from plan approval 02:03:50 +0200).
- Tool calls: **~395** of 500 (builder's own count, approximate).
- Live API spend: **USD 0.00** (no key). Live tests skipped; reason logged (D16).
- Test runs: test-docker passed four times (7m53s, 2m45s, 2m47s, and a final run after the advisor-driven fixes). Final verification: 172 pytest + 6 UI tests, ruff, mypy, eslint, tsc, eval, secret scan, all fresh.

## Definition of done (F3), checked 2026-12-01
| Item | Status | Evidence |
|---|---|---|
| `test-offline` passes; `test-live` passes or every skip is logged | ✅ | 172 pytest + 6 UI tests pass. `test-live`: 1 skipped, "ANTHROPIC_API_KEY not set" (D16). |
| Offline demo runs with no key via the recorded `demo` command | ✅ | `docker compose up --build`, DEMO_SCRIPT walked with the Playwright MCP at 1440/390 px (D24), screenshots in docs/media. `test-docker` passes. |
| Every acceptance criterion has a passing test | ✅ | AC1 test_ac1, AC2 test_ac2 (+KoSIT), AC3 test_ac3, AC4 test_ac4, AC5 test_ac5, AC6 test_ac6 (+umlaut golden), AC7 test_ac7, AC8 test_ac8 + `eval`, AC9 test_ac9 (+docker), AC10 test_ac10. |
| ARCHITECTURE.md matches the code; every decision logged | ✅ | Arch check (D20), review corrections (D26–D28); Decisions D1–D28. |
| Both setup diffs saved, applied/rejected logged | ✅ | docs/setup/run-1.diff, run-2.diff; "Setup run 1/2" in ARCHITECTURE.md. |
| docs/SECURITY.md sign-off, every finding fixed or logged | ✅ | Step 4 (10 findings) + final sign-off (N1–N6), 3 accepted residual risks with reasons. |
| docs/COMPLIANCE.md complete; fixtures synthetic; external actions need approval | ✅ | COMPLIANCE.md §1–8; synthetic fixtures (KoSIT samples are official public test data); approval tokens + outbox, no send path (tested). |
| Secret scan clean; `.env` ignored | ✅ | detect-secrets on all tracked files: clean. `git check-ignore .env` → .gitignore:1. |
| README, screenshots, LICENSE, CI workflow exist | ✅ | README.md, docs/media/*.png (5), LICENSE (MIT), .github/workflows/ci.yml (not run, per rules). |
| BUDGET.md, RETRO.md, LESSONS.md updated | ✅ | this file, docs/RETRO.md, ../program/LESSONS.md (created). |
