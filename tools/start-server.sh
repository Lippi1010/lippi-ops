#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${LIPPI_OPS_APP_DIR:-/opt/lippi-ops}"
PYTHON="${APP_DIR}/venv/bin/python"
PORT="${LIPPI_OPS_PORT:-8080}"

args=(
  "${PYTHON}"
  -m uvicorn
  lippi_ops.main:app
  --host 0.0.0.0
  --port "${PORT}"
)

if [[ -n "${LIPPI_OPS_SSL_CERTFILE:-}" && -n "${LIPPI_OPS_SSL_KEYFILE:-}" ]]; then
  args+=(--ssl-certfile "${LIPPI_OPS_SSL_CERTFILE}" --ssl-keyfile "${LIPPI_OPS_SSL_KEYFILE}")
fi

exec "${args[@]}"
