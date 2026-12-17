#!/usr/bin/env bash
# Single-command local launcher for Variant PDP (FastAPI backend + Vite frontend).
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

cleanup() {
  if [[ -n "${BACKEND_PID:-}" ]]; then
    kill "${BACKEND_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

echo "Starting FastAPI backend on http://127.0.0.1:8000 ..."
(
  cd "${APP_DIR}/backend"
  uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
) &
BACKEND_PID=$!

echo "Starting Vite frontend on http://localhost:5173 ..."
cd "${APP_DIR}/frontend"
npm run dev
