#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${LIPPI_OPS_APP_DIR:-/opt/lippi-ops}"
CONFIG_FILE="${LIPPI_OPS_ENV_FILE:-/etc/lippi-ops/lippi-ops.env}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ -f "${CONFIG_FILE}" ]]; then
  set -a
  source "${CONFIG_FILE}"
  set +a
fi

BACKUP_DIR="${LIPPI_OPS_BACKUP_DIR:-/var/backups/lippi-ops}"
PYTHON="${APP_DIR}/venv/bin/python"
if [[ ! -x "${PYTHON}" ]]; then
  PYTHON="python3"
fi

export PYTHONPATH="${SOURCE_DIR}:${APP_DIR}:${PYTHONPATH:-}"
exec "${PYTHON}" -m lippi_ops.backup list --backup-dir "${BACKUP_DIR}"

