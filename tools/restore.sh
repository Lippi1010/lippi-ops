#!/usr/bin/env bash
set -euo pipefail

APP_NAME="${LIPPI_OPS_SERVICE:-lippi-ops}"
APP_DIR="${LIPPI_OPS_APP_DIR:-/opt/lippi-ops}"
CONFIG_FILE="${LIPPI_OPS_ENV_FILE:-/etc/lippi-ops/lippi-ops.env}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root: sudo bash ${0} <backup.tar.gz> --yes"
  exit 1
fi

if [[ "${#}" -lt 1 ]]; then
  echo "Usage: sudo bash ${0} /var/backups/lippi-ops/lippi-ops-backup-xxxx.tar.gz --yes"
  exit 1
fi

BACKUP_FILE="${1}"
shift

if [[ ! -f "${BACKUP_FILE}" ]]; then
  echo "Backup file not found: ${BACKUP_FILE}"
  exit 1
fi

ASSUME_YES=0
for arg in "$@"; do
  if [[ "${arg}" == "--yes" ]]; then
    ASSUME_YES=1
  fi
done
if [[ "${ASSUME_YES}" != "1" ]]; then
  read -r -p "Restore will overwrite current Lippi Ops databases. Type yes to continue: " answer
  if [[ "${answer}" != "yes" ]]; then
    echo "Restore cancelled"
    exit 2
  fi
  set -- "$@" --yes
fi

PYTHON="${APP_DIR}/venv/bin/python"
if [[ ! -x "${PYTHON}" ]]; then
  PYTHON="python3"
fi

WAS_ACTIVE=0
if systemctl is-active --quiet "${APP_NAME}"; then
  WAS_ACTIVE=1
  systemctl stop "${APP_NAME}"
fi

restore_service() {
  if [[ "${WAS_ACTIVE}" == "1" ]]; then
    systemctl start "${APP_NAME}" || true
  fi
}
trap restore_service EXIT

export PYTHONPATH="${SOURCE_DIR}:${APP_DIR}:${PYTHONPATH:-}"
"${PYTHON}" -m lippi_ops.backup restore "${BACKUP_FILE}" --env-file "${CONFIG_FILE}" "$@"

if [[ -d /var/lib/lippi-ops ]]; then
  chown -R lippi-ops:lippi-ops /var/lib/lippi-ops 2>/dev/null || true
fi
if [[ -f "${CONFIG_FILE}" ]]; then
  chown root:lippi-ops "${CONFIG_FILE}" 2>/dev/null || true
  chmod 640 "${CONFIG_FILE}" 2>/dev/null || true
  chown root:lippi-ops "$(dirname "${CONFIG_FILE}")" 2>/dev/null || true
  chmod 750 "$(dirname "${CONFIG_FILE}")" 2>/dev/null || true
fi

if [[ "${WAS_ACTIVE}" == "1" ]]; then
  systemctl start "${APP_NAME}"
  WAS_ACTIVE=0
  systemctl is-active --quiet "${APP_NAME}"
fi

echo "Restore completed"
