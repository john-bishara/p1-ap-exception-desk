#!/usr/bin/env bash
# demo-local: no-Docker fallback. Starts the API on :8001 and the UI on :3001 (offline mode by default).
# Usage (from repo root, Git Bash): bash scripts/demo-local.sh
set -euo pipefail
cd "$(dirname "$0")/.."
export APDESK_MODE="${APDESK_MODE:-offline}"
export APDESK_UI_SECRET_FILE="$(pwd)/data/ui_secret"
uv sync --project api >/dev/null  # keep dev tools: recorded test commands share this venv
uv run --project api python -m uvicorn apdesk.api:app --host 127.0.0.1 --port 8001 &
API_PID=$!
trap 'kill $API_PID 2>/dev/null || true' EXIT
if [ ! -d ui/node_modules ]; then npm --prefix ui ci; fi
if [ ! -f ui/.next/BUILD_ID ]; then npm --prefix ui run build; fi
echo "demo-local: API http://localhost:8001  UI http://localhost:3001"
API_URL=http://127.0.0.1:8001 npm --prefix ui run start -- -H 127.0.0.1
