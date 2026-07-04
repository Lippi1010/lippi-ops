#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${LIPPI_OPS_APP_DIR:-/opt/lippi-ops}"
CONFIG_FILE="${LIPPI_OPS_ENV_FILE:-/etc/lippi-ops/lippi-ops.env}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root: sudo bash ${0}"
  exit 1
fi

if [[ -f "${CONFIG_FILE}" ]]; then
  set -a
  source "${CONFIG_FILE}"
  set +a
fi

BACKUP_DIR="${LIPPI_OPS_BACKUP_DIR:-/var/backups/lippi-ops}"
RETENTION_DAYS="${LIPPI_OPS_BACKUP_RETENTION_DAYS:-30}"
PYTHON="${APP_DIR}/venv/bin/python"
if [[ ! -x "${PYTHON}" ]]; then
  PYTHON="python3"
fi

SCHEDULED_BACKUP=0
previous_was_reason=0
for arg in "$@"; do
  if [[ "${previous_was_reason}" == "1" ]]; then
    [[ "${arg}" == "scheduled" ]] && SCHEDULED_BACKUP=1
    previous_was_reason=0
    continue
  fi
  if [[ "${arg}" == "--reason" ]]; then
    previous_was_reason=1
    continue
  fi
  [[ "${arg}" == "--reason=scheduled" ]] && SCHEDULED_BACKUP=1
done

should_run_scheduled_backup() {
  LIPPI_OPS_SCHEDULE_STAMP="${LIPPI_OPS_SCHEDULE_STAMP:-${LIPPI_OPS_DATA_DIR:-/var/lib/lippi-ops/core}/scheduled-backup.stamp}" "${PYTHON}" - <<'PY'
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

data_dir = Path(os.getenv("LIPPI_OPS_DATA_DIR", "/var/lib/lippi-ops/core"))
settings_path = data_dir / "platform_settings.json"
schedule = "03:15"
if settings_path.exists():
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
        schedule = str(data.get("smb_schedule") or data.get("backup_schedule") or schedule)
    except Exception:
        schedule = "03:15"
if not re.fullmatch(r"\d{2}:\d{2}", schedule):
    schedule = "03:15"
hour, minute = [int(part) for part in schedule.split(":", 1)]
now = datetime.now()
if now.hour != hour or now.minute != minute:
    sys.exit(1)
stamp_path = Path(os.getenv("LIPPI_OPS_SCHEDULE_STAMP", data_dir / "scheduled-backup.stamp"))
if stamp_path.exists() and stamp_path.read_text(encoding="utf-8").strip() == now.date().isoformat():
    sys.exit(1)
PY
}

mark_scheduled_backup() {
  LIPPI_OPS_SCHEDULE_STAMP="${LIPPI_OPS_SCHEDULE_STAMP:-${LIPPI_OPS_DATA_DIR:-/var/lib/lippi-ops/core}/scheduled-backup.stamp}" "${PYTHON}" - <<'PY'
import os
from datetime import datetime
from pathlib import Path

data_dir = Path(os.getenv("LIPPI_OPS_DATA_DIR", "/var/lib/lippi-ops/core"))
stamp_path = Path(os.getenv("LIPPI_OPS_SCHEDULE_STAMP", data_dir / "scheduled-backup.stamp"))
stamp_path.parent.mkdir(parents=True, exist_ok=True)
stamp_path.write_text(datetime.now().date().isoformat(), encoding="utf-8")
PY
}

if [[ "${SCHEDULED_BACKUP}" == "1" ]]; then
  if ! should_run_scheduled_backup; then
    exit 0
  fi
fi

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

export PYTHONPATH="${SOURCE_DIR}:${APP_DIR}:${PYTHONPATH:-}"
"${PYTHON}" -m lippi_ops.backup create \
  --env-file "${CONFIG_FILE}" \
  --backup-dir "${BACKUP_DIR}" \
  --retention-days "${RETENTION_DAYS}" \
  "$@"
status=$?
if [[ "${SCHEDULED_BACKUP}" == "1" && "${status}" == "0" ]]; then
  mark_scheduled_backup
fi
exit "${status}"
