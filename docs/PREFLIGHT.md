# Preflight (Step 0) — 2026-12-01 02:00 +02:00

| Check | Result |
|---|---|
| Free space on E: | 63 GB (min 20 GB) — OK |
| Python (system) | 3.13.17 — project pins 3.12 via uv (uv fetches it) |
| uv / uvx | 0.13.9 |
| Node / npm | v22.23.2 / 10.9.8 |
| Docker Engine | 29.10.1 (Docker Desktop), `docker version` OK |
| Docker Compose | v5.8.1 |
| git | 2.56.1.windows.1 |
| Playwright MCP (`@playwright/mcp@latest`) | resolves to 0.0.86 on npm today |
| PLAYWRIGHT_BROWSERS_PATH | G:\AI_CACHE\ms-playwright |
| gitleaks / detect-secrets / pre-commit | none installed globally → detect-secrets added as a uv dev dependency, run from a plain git hook |
| ANTHROPIC_API_KEY | expected unset (user has no API key) → offline mode |
| ../program/LESSONS.md | does not exist (first project) — nothing to apply |

Lessons applied from ../program/IMPROVEMENTS.md (proposals, not rules): held-out set via separate subagent (#1), n8n export (#2),
SCC paragraph (#3), evaluation-honesty line (#5), tsc+eslint inside the recorded `typecheck`/`lint` (#7),
an injected-instruction fixture tested against the approval gate (#8).
