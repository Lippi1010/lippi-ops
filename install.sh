#!/usr/bin/env bash
set -euo pipefail

APP_NAME="lippi-ops"
APP_TITLE="Lippi Ops"
APP_USER="lippi-ops"
APP_DIR="/opt/lippi-ops"
CONFIG_DIR="/etc/lippi-ops"
DATA_DIR="/var/lib/lippi-ops"
LOG_DIR="/var/log/lippi-ops"
BACKUP_DIR="/var/backups/lippi-ops"
SERVICE_FILE="/etc/systemd/system/lippi-ops.service"
BACKUP_SERVICE_FILE="/etc/systemd/system/lippi-ops-backup.service"
BACKUP_TIMER_FILE="/etc/systemd/system/lippi-ops-backup.timer"
ALIYUN_SOURCE_FILE="/etc/apt/sources.list.d/lippi-ops-aliyun.sources"
PORT="${LIPPI_OPS_PORT:-8080}"
CONFIGURE_ALIYUN_APT="${LIPPI_CONFIGURE_ALIYUN_APT:-1}"
FORCE_VENV="${LIPPI_FORCE_VENV:-0}"
BACKUP_RETENTION_DAYS="${LIPPI_OPS_BACKUP_RETENTION_DAYS:-30}"

PG_HOST="${LIPPI_POSTGRES_HOST:-127.0.0.1}"
PG_PORT="${LIPPI_POSTGRES_PORT:-5432}"
PG_USER="${LIPPI_POSTGRES_USER:-}"
PG_PASSWORD="${LIPPI_POSTGRES_PASSWORD:-}"
CORE_DB="${LIPPI_POSTGRES_CORE_DB:-lippi_ops_core}"
PULSE_DB="${LIPPI_POSTGRES_PULSE_DB:-lippi_ops_pulse}"
VCHECK_DB="${LIPPI_POSTGRES_VCHECK_DB:-lippi_ops_vcheck}"
CMDB_DB="${LIPPI_POSTGRES_CMDB_DB:-lippi_ops_cmdb}"
IAM_DB="${LIPPI_POSTGRES_IAM_DB:-lippi_ops_iam}"
CORE_URL=""
PULSE_URL=""
VCHECK_URL=""
CMDB_URL=""
IAM_URL=""

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root: sudo bash install.sh"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APT_UPDATED=0

apt_update_once() {
  if [[ "${APT_UPDATED}" == "0" ]]; then
    apt-get update
    APT_UPDATED=1
  fi
}

configure_aliyun_apt() {
  if [[ "${CONFIGURE_ALIYUN_APT}" != "1" ]]; then
    echo "==> Skipping apt source configuration"
    return
  fi
  if [[ -f "${ALIYUN_SOURCE_FILE}" ]] \
    && grep -q "https://mirrors.aliyun.com/ubuntu/" "${ALIYUN_SOURCE_FILE}" \
    && grep -q "noble noble-updates noble-backports noble-security" "${ALIYUN_SOURCE_FILE}"; then
    echo "==> Aliyun apt source already exists, skipping"
    return
  fi

  echo "==> Configuring Ubuntu 24.04 Aliyun apt source"
  mkdir -p /etc/apt/backup-lippi-ops
  cp -a /etc/apt/sources.list /etc/apt/backup-lippi-ops/sources.list.$(date +%Y%m%d%H%M%S) 2>/dev/null || true
  cp -a /etc/apt/sources.list.d /etc/apt/backup-lippi-ops/sources.list.d.$(date +%Y%m%d%H%M%S) 2>/dev/null || true
  find /etc/apt/sources.list.d -maxdepth 1 -type f \( -name "ubuntu.sources" -o -name "*.list" \) -exec mv {} /etc/apt/backup-lippi-ops/ \; 2>/dev/null || true
  if [[ -f /etc/apt/sources.list ]]; then
    mv /etc/apt/sources.list /etc/apt/backup-lippi-ops/sources.list.disabled 2>/dev/null || true
  fi
  cat > "${ALIYUN_SOURCE_FILE}" <<'EOF'
Types: deb
URIs: https://mirrors.aliyun.com/ubuntu/
Suites: noble noble-updates noble-backports noble-security
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
EOF
}

install_apt_packages() {
  echo "==> Checking system packages"
  export DEBIAN_FRONTEND=noninteractive
  local missing_packages=()
  for pkg in \
    python3 python3-venv python3-pip ca-certificates rsync curl unzip iputils-ping bash smbclient \
    postgresql postgresql-client python3-psycopg2 \
    python3-fastapi python3-uvicorn python3-pyvmomi python3-cryptography python3-psutil python3-multipart python3-ldap3 \
    python3-pydantic python3-starlette python3-jinja2 python3-yaml; do
    if ! dpkg-query -W -f='${Status}' "${pkg}" 2>/dev/null | grep -q "install ok installed"; then
      missing_packages+=("${pkg}")
    fi
  done
  if [[ "${#missing_packages[@]}" -eq 0 ]]; then
    echo "==> System packages already satisfy requirements, skipping apt install"
  else
    apt_update_once
    apt-get install -y "${missing_packages[@]}"
  fi

  systemctl enable --now postgresql >/dev/null
}

create_directories() {
  echo "==> Creating runtime user and directories"
  id -u "${APP_USER}" >/dev/null 2>&1 || useradd --system --home "${APP_DIR}" --shell /usr/sbin/nologin "${APP_USER}"
  mkdir -p "${APP_DIR}" "${CONFIG_DIR}" "${DATA_DIR}/core" "${DATA_DIR}/pulse" "${DATA_DIR}/vcheck" "${DATA_DIR}/vcheck/reports" "${DATA_DIR}/cmdb" "${DATA_DIR}/iam" "${LOG_DIR}" "${BACKUP_DIR}"
  chmod 700 "${BACKUP_DIR}"
}

has_existing_database_config() {
  [[ -f "${CONFIG_DIR}/lippi-ops.env" ]] || return 1
  grep -Eq '^LIPPI_OPS_(DB|PULSE_DB|VCHECK_DB|CMDB_DB|IAM_DB)=' "${CONFIG_DIR}/lippi-ops.env"
}

repair_double_encoded_cmdb_config() {
  [[ -f "${CONFIG_DIR}/lippi-ops.env" ]] || return 0
  grep -q '^LIPPI_OPS_DB=postgres' "${CONFIG_DIR}/lippi-ops.env" || return 0
  grep -q '^LIPPI_OPS_CMDB_DB=postgres' "${CONFIG_DIR}/lippi-ops.env" || return 0
  local current_cmdb_url
  current_cmdb_url="$(grep '^LIPPI_OPS_CMDB_DB=' "${CONFIG_DIR}/lippi-ops.env" | tail -n 1 | cut -d= -f2-)"
  [[ "${current_cmdb_url}" == *"%25"* ]] || return 0

  echo "==> Repairing double-encoded CMDB database URL before backup"
  set -a
  source "${CONFIG_DIR}/lippi-ops.env"
  set +a
  local repaired_info
  repaired_info="$(python3 - "${LIPPI_OPS_DB}" "${CMDB_DB}" <<'PY'
from urllib.parse import quote, unquote, urlparse
import sys

raw_url = sys.argv[1]
db_name = sys.argv[2]
url = raw_url
if url.startswith("postgresql+psycopg2://"):
    url = "postgresql://" + url[len("postgresql+psycopg2://"):]
if url.startswith("postgresql+psycopg://"):
    url = "postgresql://" + url[len("postgresql+psycopg://"):]
parsed = urlparse(url)
user = unquote(parsed.username or "lippi")
password = unquote(parsed.password or "")
host = parsed.hostname or "127.0.0.1"
port = parsed.port or 5432
password_part = f":{quote(password, safe='')}" if password else ""
print(f"postgresql+psycopg2://{user}{password_part}@{host}:{port}/{db_name}")
PY
)"
  set_env_key "LIPPI_OPS_CMDB_DB" "${repaired_info}"
}

create_preinstall_backup() {
  if ! has_existing_database_config; then
    echo "==> No existing database config found, skipping pre-install backup"
    return
  fi
  repair_double_encoded_cmdb_config
  echo "==> Creating pre-install database backup"
  local backup_python="python3"
  if [[ -x "${APP_DIR}/venv/bin/python" ]]; then
    backup_python="${APP_DIR}/venv/bin/python"
  fi
  mkdir -p "${BACKUP_DIR}"
  set +e
  PYTHONPATH="${SCRIPT_DIR}:${APP_DIR}:${PYTHONPATH:-}" "${backup_python}" -m lippi_ops.backup create \
    --env-file "${CONFIG_DIR}/lippi-ops.env" \
    --backup-dir "${BACKUP_DIR}" \
    --reason pre-install \
    --retention-days "${BACKUP_RETENTION_DAYS}" \
    --quiet
  local backup_status=$?
  set -e
  if [[ "${backup_status}" -eq 0 ]]; then
    return
  fi
  echo "Error: pre-install backup failed; application files were not overwritten."
  echo "Please check PostgreSQL connectivity and ${BACKUP_DIR}, then run install.sh again."
  exit "${backup_status}"
}

copy_application_files() {
  echo "==> Copying application files"
  rsync -a --delete \
    --exclude ".git" \
    --exclude "__pycache__" \
    --exclude "*.pyc" \
    --exclude "*.zip" \
    --exclude "dist" \
    --exclude "tests" \
    --exclude "venv" \
    --exclude "tools/build-package.ps1" \
    "${SCRIPT_DIR}/" "${APP_DIR}/"
}

ensure_logo_asset() {
  echo "==> Checking Lippi Ops logo asset"
  local logo_src="${SCRIPT_DIR}/logo.png"
  local logo_dst="${APP_DIR}/lippi_ops/static/img/lippi-ops-logo.png"
  mkdir -p "$(dirname "${logo_dst}")"
  if [[ ! -s "${logo_dst}" && -s "${logo_src}" ]]; then
    cp -f "${logo_src}" "${logo_dst}"
  fi
  if [[ ! -s "${logo_dst}" ]]; then
    echo "Error: Lippi Ops logo asset is missing: ${logo_dst}"
    exit 1
  fi
  chown "${APP_USER}:${APP_USER}" "${logo_dst}" 2>/dev/null || true
  chmod 0644 "${logo_dst}"
  python3 - "${logo_dst}" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
if path.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
    raise SystemExit(f"invalid PNG logo: {path}")
PY
}

create_python_environment() {
  echo "==> Checking Python virtual environment"
  if [[ "${FORCE_VENV}" == "1" && -d "${APP_DIR}/venv" ]]; then
    rm -rf -- "${APP_DIR}/venv"
  fi
  if [[ -x "${APP_DIR}/venv/bin/python" ]]; then
    if "${APP_DIR}/venv/bin/python" - <<'PY' >/dev/null 2>&1
import psycopg2  # noqa: F401
import ldap3  # noqa: F401
PY
    then
      echo "==> Python virtual environment already exists, skipping creation"
      return
    fi
    echo "==> Existing virtual environment cannot import required system packages, recreating it"
    rm -rf -- "${APP_DIR}/venv"
  fi
  python3 -m venv --system-site-packages "${APP_DIR}/venv"
}

check_python_requirements() {
  "${APP_DIR}/venv/bin/python" - "${APP_DIR}/deploy/requirements-local.txt" <<'PY'
import importlib.metadata as metadata
import sys
from pathlib import Path

requirements = Path(sys.argv[1])
missing = []
for raw_line in requirements.read_text(encoding="utf-8").splitlines():
    line = raw_line.strip()
    if not line or line.startswith("#"):
        continue
    if "==" not in line:
        missing.append(f"{line}: requirement is not pinned")
        continue
    name, expected = line.split("==", 1)
    try:
        actual = metadata.version(name)
    except metadata.PackageNotFoundError:
        missing.append(f"{name}: not installed")
        continue
    if actual != expected:
        missing.append(f"{name}: installed {actual}, expected {expected}")
if missing:
    print("\n".join(missing))
    raise SystemExit(1)
PY
}

install_python_wheels() {
  echo "==> Checking offline Python wheels"
  local offline_dir="${APP_DIR}/deploy/offline_packages"
  if [[ ! -d "${offline_dir}" || -z "$(find "${offline_dir}" -maxdepth 1 -name '*.whl' -print -quit)" ]]; then
    echo "==> Offline wheel directory not found, installing Python requirements from PyPI"
    "${APP_DIR}/venv/bin/pip" install -r "${APP_DIR}/deploy/requirements-local.txt"
    return
  fi
  if check_python_requirements >/tmp/lippi-ops-python-check.log 2>&1; then
    echo "==> Python wheel requirements already satisfied, skipping offline install"
    return
  fi
  cat /tmp/lippi-ops-python-check.log || true
  "${APP_DIR}/venv/bin/pip" install --no-index --find-links="${offline_dir}" -r "${APP_DIR}/deploy/requirements-local.txt"
}

env_uses_postgres() {
  [[ -f "${CONFIG_DIR}/lippi-ops.env" ]] || return 1
  grep -q '^LIPPI_OPS_DB=postgres' "${CONFIG_DIR}/lippi-ops.env" \
    && grep -q '^LIPPI_OPS_PULSE_DB=postgres' "${CONFIG_DIR}/lippi-ops.env" \
    && grep -q '^LIPPI_OPS_VCHECK_DB=postgres' "${CONFIG_DIR}/lippi-ops.env"
}

ensure_existing_database_config_supported() {
  if [[ -f "${CONFIG_DIR}/lippi-ops.env" ]] && ! env_uses_postgres; then
    echo "Error: existing database configuration is not PostgreSQL."
    echo "This installer only supports direct PostgreSQL deployments."
    echo "The pre-install backup step has already run when possible; application files were not overwritten."
    exit 1
  fi
}

validate_pg_identifier() {
  local name="$1"
  local value="$2"
  if [[ ! "${value}" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
    echo "Error: ${name} must match [A-Za-z_][A-Za-z0-9_]*"
    exit 1
  fi
}

sql_quote() {
  printf "%s" "$1" | sed "s/'/''/g"
}

url_quote() {
  "${APP_DIR}/venv/bin/python" - "$1" <<'PY'
from urllib.parse import quote
import sys

print(quote(sys.argv[1], safe=""))
PY
}

postgres_url_connects() {
  local raw_url="$1"
  "${APP_DIR}/venv/bin/python" - "${raw_url}" >/dev/null 2>&1 <<'PY'
from sqlalchemy import create_engine, text
import sys

engine = create_engine(sys.argv[1], pool_pre_ping=True)
with engine.connect() as conn:
    conn.execute(text("SELECT 1"))
PY
}

read_postgres_credentials() {
  validate_pg_identifier "PostgreSQL core database name" "${CORE_DB}"
  validate_pg_identifier "PostgreSQL pulse database name" "${PULSE_DB}"
  validate_pg_identifier "PostgreSQL vCheck database name" "${VCHECK_DB}"
  validate_pg_identifier "PostgreSQL CMDB database name" "${CMDB_DB}"
  validate_pg_identifier "PostgreSQL IAM database name" "${IAM_DB}"

  if [[ -z "${PG_USER}" ]]; then
    if [[ -t 0 ]]; then
      read -r -p "PostgreSQL username [lippi]: " PG_USER
      PG_USER="${PG_USER:-lippi}"
    else
      PG_USER="lippi"
    fi
  fi
  validate_pg_identifier "PostgreSQL username" "${PG_USER}"

  if [[ -z "${PG_PASSWORD}" ]]; then
    if [[ ! -t 0 ]]; then
      echo "Error: set LIPPI_POSTGRES_PASSWORD for non-interactive installation"
      exit 1
    fi
    local password_again=""
    while true; do
      read -r -s -p "PostgreSQL password: " PG_PASSWORD
      echo
      if [[ -z "${PG_PASSWORD}" ]]; then
        echo "Password cannot be empty."
        continue
      fi
      read -r -s -p "Confirm PostgreSQL password: " password_again
      echo
      if [[ "${PG_PASSWORD}" == "${password_again}" ]]; then
        break
      fi
      echo "Passwords do not match, please try again."
    done
  fi
}

configure_postgresql_databases() {
  if env_uses_postgres; then
    echo "==> Existing PostgreSQL database configuration found"
    set -a
    source "${CONFIG_DIR}/lippi-ops.env"
    set +a
    if grep -q '^LIPPI_OPS_CMDB_DB=postgres' "${CONFIG_DIR}/lippi-ops.env"; then
      if postgres_url_connects "${LIPPI_OPS_CMDB_DB}"; then
        echo "==> Existing CMDB database configuration found, keeping it"
        return
      fi
      if [[ "${LIPPI_OPS_CMDB_DB}" != *"%25"* ]]; then
        echo "==> Existing CMDB database configuration found but could not be verified, keeping it"
        return
      fi
      echo "==> Existing CMDB database URL looks double-encoded, refreshing it"
    else
      echo "==> Adding asset center PostgreSQL database to existing configuration"
    fi
    validate_pg_identifier "PostgreSQL CMDB database name" "${CMDB_DB}"
    local cmdb_info
    cmdb_info="$("${APP_DIR}/venv/bin/python" - "${LIPPI_OPS_DB}" "${CMDB_DB}" <<'PY'
from urllib.parse import quote, unquote, urlparse
import sys

raw_url = sys.argv[1]
db_name = sys.argv[2]
url = raw_url
if url.startswith("postgresql+psycopg2://"):
    url = "postgresql://" + url[len("postgresql+psycopg2://"):]
if url.startswith("postgresql+psycopg://"):
    url = "postgresql://" + url[len("postgresql+psycopg://"):]
parsed = urlparse(url)
user = unquote(parsed.username or "lippi")
password = unquote(parsed.password or "")
host = parsed.hostname or "127.0.0.1"
port = parsed.port or 5432
password_part = f":{quote(password, safe='')}" if password else ""
print(user)
print(f"postgresql+psycopg2://{user}{password_part}@{host}:{port}/{db_name}")
PY
)"
    PG_USER="$(printf "%s\n" "${cmdb_info}" | sed -n '1p')"
    CMDB_URL="$(printf "%s\n" "${cmdb_info}" | sed -n '2p')"
    validate_pg_identifier "PostgreSQL username" "${PG_USER}"
    runuser -u postgres -- psql -v ON_ERROR_STOP=1 <<SQL
SELECT 'CREATE DATABASE "${CMDB_DB}" OWNER "${PG_USER}" ENCODING ''UTF8''' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${CMDB_DB}')\gexec
GRANT ALL PRIVILEGES ON DATABASE "${CMDB_DB}" TO "${PG_USER}";
SQL
    runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d "${CMDB_DB}" <<SQL
ALTER SCHEMA public OWNER TO "${PG_USER}";
GRANT ALL ON SCHEMA public TO "${PG_USER}";
SQL
    return
  fi
  if [[ -f "${CONFIG_DIR}/lippi-ops.env" ]]; then
    echo "Error: existing database configuration is not PostgreSQL."
    echo "This installer only supports direct PostgreSQL deployments."
    echo "Please back up the old environment and deploy with PostgreSQL database URLs, or install on a clean server."
    exit 1
  fi

  echo "==> Configuring PostgreSQL databases for a new deployment"
  read_postgres_credentials
  local password_sql
  local password_url
  password_sql="$(sql_quote "${PG_PASSWORD}")"

  runuser -u postgres -- psql -v ON_ERROR_STOP=1 <<SQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${PG_USER}') THEN
    CREATE ROLE "${PG_USER}" LOGIN PASSWORD '${password_sql}';
  ELSE
    ALTER ROLE "${PG_USER}" WITH LOGIN PASSWORD '${password_sql}';
  END IF;
END
\$\$;
SELECT 'CREATE DATABASE "${CORE_DB}" OWNER "${PG_USER}" ENCODING ''UTF8''' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${CORE_DB}')\gexec
SELECT 'CREATE DATABASE "${PULSE_DB}" OWNER "${PG_USER}" ENCODING ''UTF8''' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${PULSE_DB}')\gexec
SELECT 'CREATE DATABASE "${VCHECK_DB}" OWNER "${PG_USER}" ENCODING ''UTF8''' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${VCHECK_DB}')\gexec
SELECT 'CREATE DATABASE "${CMDB_DB}" OWNER "${PG_USER}" ENCODING ''UTF8''' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${CMDB_DB}')\gexec
SELECT 'CREATE DATABASE "${IAM_DB}" OWNER "${PG_USER}" ENCODING ''UTF8''' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${IAM_DB}')\gexec
GRANT ALL PRIVILEGES ON DATABASE "${CORE_DB}" TO "${PG_USER}";
GRANT ALL PRIVILEGES ON DATABASE "${PULSE_DB}" TO "${PG_USER}";
GRANT ALL PRIVILEGES ON DATABASE "${VCHECK_DB}" TO "${PG_USER}";
GRANT ALL PRIVILEGES ON DATABASE "${CMDB_DB}" TO "${PG_USER}";
GRANT ALL PRIVILEGES ON DATABASE "${IAM_DB}" TO "${PG_USER}";
SQL

  for db_name in "${CORE_DB}" "${PULSE_DB}" "${VCHECK_DB}" "${CMDB_DB}" "${IAM_DB}"; do
    runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d "${db_name}" <<SQL
ALTER SCHEMA public OWNER TO "${PG_USER}";
GRANT ALL ON SCHEMA public TO "${PG_USER}";
SQL
  done

  password_url="$(url_quote "${PG_PASSWORD}")"
  CORE_URL="postgresql+psycopg2://${PG_USER}:${password_url}@${PG_HOST}:${PG_PORT}/${CORE_DB}"
  PULSE_URL="postgresql+psycopg2://${PG_USER}:${password_url}@${PG_HOST}:${PG_PORT}/${PULSE_DB}"
  VCHECK_URL="postgresql+psycopg2://${PG_USER}:${password_url}@${PG_HOST}:${PG_PORT}/${VCHECK_DB}"
  CMDB_URL="postgresql+psycopg2://${PG_USER}:${password_url}@${PG_HOST}:${PG_PORT}/${CMDB_DB}"
  IAM_URL="postgresql+psycopg2://${PG_USER}:${password_url}@${PG_HOST}:${PG_PORT}/${IAM_DB}"
}

ensure_iam_postgresql_database() {
  if [[ ! -f "${CONFIG_DIR}/lippi-ops.env" ]]; then
    return
  fi
  set -a
  source "${CONFIG_DIR}/lippi-ops.env"
  set +a
  if grep -q '^LIPPI_OPS_IAM_DB=postgres' "${CONFIG_DIR}/lippi-ops.env"; then
    if postgres_url_connects "${LIPPI_OPS_IAM_DB}"; then
      echo "==> Existing IAM database configuration found, keeping it"
      return
    fi
  fi
  validate_pg_identifier "PostgreSQL IAM database name" "${IAM_DB}"
  local iam_info
  iam_info="$("${APP_DIR}/venv/bin/python" - "${LIPPI_OPS_DB}" "${IAM_DB}" <<'PY'
from urllib.parse import quote, unquote, urlparse
import sys

raw_url = sys.argv[1]
db_name = sys.argv[2]
url = raw_url
if url.startswith("postgresql+psycopg2://"):
    url = "postgresql://" + url[len("postgresql+psycopg2://"):]
if url.startswith("postgresql+psycopg://"):
    url = "postgresql://" + url[len("postgresql+psycopg://"):]
parsed = urlparse(url)
user = unquote(parsed.username or "lippi")
password = unquote(parsed.password or "")
host = parsed.hostname or "127.0.0.1"
port = parsed.port or 5432
password_part = f":{quote(password, safe='')}" if password else ""
print(user)
print(f"postgresql+psycopg2://{user}{password_part}@{host}:{port}/{db_name}")
PY
)"
  PG_USER="$(printf "%s\n" "${iam_info}" | sed -n '1p')"
  IAM_URL="$(printf "%s\n" "${iam_info}" | sed -n '2p')"
  validate_pg_identifier "PostgreSQL username" "${PG_USER}"
  runuser -u postgres -- psql -v ON_ERROR_STOP=1 <<SQL
SELECT 'CREATE DATABASE "${IAM_DB}" OWNER "${PG_USER}" ENCODING ''UTF8''' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${IAM_DB}')\gexec
GRANT ALL PRIVILEGES ON DATABASE "${IAM_DB}" TO "${PG_USER}";
SQL
  runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d "${IAM_DB}" <<SQL
ALTER SCHEMA public OWNER TO "${PG_USER}";
GRANT ALL ON SCHEMA public TO "${PG_USER}";
SQL
  set_env_key "LIPPI_OPS_IAM_DB" "${IAM_URL}"
}

ensure_env_key() {
  local key="$1"
  local value="$2"
  if ! grep -q "^${key}=" "${CONFIG_DIR}/lippi-ops.env"; then
    echo "${key}=${value}" >> "${CONFIG_DIR}/lippi-ops.env"
  fi
}

set_env_key() {
  local key="$1"
  local value="$2"
  local tmp_file
  tmp_file="$(mktemp)"
  grep -v "^${key}=" "${CONFIG_DIR}/lippi-ops.env" > "${tmp_file}" || true
  cat "${tmp_file}" > "${CONFIG_DIR}/lippi-ops.env"
  rm -f "${tmp_file}"
  echo "${key}=${value}" >> "${CONFIG_DIR}/lippi-ops.env"
}

create_or_update_env_file() {
  if [[ -f "${CONFIG_DIR}/lippi-ops.env" ]]; then
    echo "==> Existing config file found, preserving secrets and database URLs"
    ensure_env_key "LIPPI_OPS_BACKUP_DIR" "${BACKUP_DIR}"
    ensure_env_key "LIPPI_OPS_BACKUP_RETENTION_DAYS" "${BACKUP_RETENTION_DAYS}"
    ensure_env_key "LIPPI_OPS_PULSE_DATA_DIR" "${DATA_DIR}/pulse"
    ensure_env_key "LIPPI_OPS_PULSE_TIMEZONE" "Asia/Shanghai"
    ensure_env_key "LIPPI_OPS_VCHECK_REPORT_DIR" "${DATA_DIR}/vcheck/reports"
    ensure_env_key "LIPPI_OPS_CMDB_DATA_DIR" "${DATA_DIR}/cmdb"
    ensure_env_key "LIPPI_OPS_IAM_DATA_DIR" "${DATA_DIR}/iam"
    ensure_env_key "LIPPI_OPS_HTTPS" "0"
    ensure_env_key "LIPPI_OPS_SSL_CERTFILE" ""
    ensure_env_key "LIPPI_OPS_SSL_KEYFILE" ""
    if [[ -n "${CMDB_URL}" ]]; then
      set_env_key "LIPPI_OPS_CMDB_DB" "${CMDB_URL}"
    fi
    if [[ -n "${IAM_URL}" ]]; then
      set_env_key "LIPPI_OPS_IAM_DB" "${IAM_URL}"
    fi
    local module_secret
    module_secret="$("${APP_DIR}/venv/bin/python" - <<'PY'
from cryptography.fernet import Fernet

print(Fernet.generate_key().decode())
PY
)"
    ensure_env_key "LIPPI_OPS_MODULE_SECRET_KEY" "${module_secret}"
    return
  fi

  if [[ -z "${CORE_URL}" || -z "${PULSE_URL}" || -z "${VCHECK_URL}" || -z "${CMDB_URL}" || -z "${IAM_URL}" ]]; then
    echo "Error: PostgreSQL URLs were not prepared"
    exit 1
  fi

  echo "==> Creating platform config file"
  local ops_secret
  local module_secret
  ops_secret="$("${APP_DIR}/venv/bin/python" - <<'PY'
import secrets

print(secrets.token_hex(32))
PY
)"
  module_secret="$("${APP_DIR}/venv/bin/python" - <<'PY'
from cryptography.fernet import Fernet

print(Fernet.generate_key().decode())
PY
)"
  cat > "${CONFIG_DIR}/lippi-ops.env" <<EOF
LIPPI_OPS_PORT=${PORT}
LIPPI_OPS_DATA_DIR=${DATA_DIR}/core
LIPPI_OPS_DB=${CORE_URL}
LIPPI_OPS_SECRET_KEY=${ops_secret}
LIPPI_OPS_HTTPS=0
LIPPI_OPS_SSL_CERTFILE=
LIPPI_OPS_SSL_KEYFILE=
LIPPI_OPS_BACKUP_DIR=${BACKUP_DIR}
LIPPI_OPS_BACKUP_RETENTION_DAYS=${BACKUP_RETENTION_DAYS}
LIPPI_OPS_PULSE_DATA_DIR=${DATA_DIR}/pulse
LIPPI_OPS_PULSE_DB=${PULSE_URL}
LIPPI_OPS_PULSE_TIMEZONE=Asia/Shanghai
LIPPI_OPS_VCHECK_DB=${VCHECK_URL}
LIPPI_OPS_MODULE_SECRET_KEY=${module_secret}
LIPPI_OPS_VCHECK_REPORT_DIR=${DATA_DIR}/vcheck/reports
LIPPI_OPS_CMDB_DATA_DIR=${DATA_DIR}/cmdb
LIPPI_OPS_CMDB_DB=${CMDB_URL}
LIPPI_OPS_IAM_DATA_DIR=${DATA_DIR}/iam
LIPPI_OPS_IAM_DB=${IAM_URL}
EOF
}

install_systemd_units() {
  echo "==> Installing systemd units"
  cat > "${SERVICE_FILE}" <<EOF
[Unit]
Description=${APP_TITLE}
After=network-online.target postgresql.service
Wants=network-online.target

[Service]
Type=simple
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${APP_DIR}
EnvironmentFile=${CONFIG_DIR}/lippi-ops.env
Environment=TZ=Asia/Shanghai
CapabilityBoundingSet=CAP_NET_BIND_SERVICE CAP_NET_RAW
AmbientCapabilities=CAP_NET_BIND_SERVICE CAP_NET_RAW
ExecStart=/usr/bin/bash ${APP_DIR}/tools/start-server.sh
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

  cat > "${BACKUP_SERVICE_FILE}" <<EOF
[Unit]
Description=Lippi Ops database backup

[Service]
Type=oneshot
ExecStart=/usr/bin/bash ${APP_DIR}/tools/backup.sh --reason scheduled --quiet
EOF

  cat > "${BACKUP_TIMER_FILE}" <<'EOF'
[Unit]
Description=Run Lippi Ops database backup scheduler

[Timer]
OnCalendar=*-*-* *:*:00
Persistent=true
RandomizedDelaySec=10

[Install]
WantedBy=timers.target
EOF
}

fix_permissions() {
  chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}" "${DATA_DIR}" "${LOG_DIR}"
  chown "${APP_USER}:${APP_USER}" "${BACKUP_DIR}"
  chmod 700 "${BACKUP_DIR}"
  chown root:"${APP_USER}" "${CONFIG_DIR}"
  chown root:"${APP_USER}" "${CONFIG_DIR}/lippi-ops.env"
  chmod 750 "${CONFIG_DIR}"
  chmod 640 "${CONFIG_DIR}/lippi-ops.env"
}

initialize_and_check() {
  echo "==> Initializing databases and checking imports"
  set -a
  source "${CONFIG_DIR}/lippi-ops.env"
  set +a
  cd "${APP_DIR}"
  runuser -u "${APP_USER}" -- env \
    LIPPI_OPS_DATA_DIR="${LIPPI_OPS_DATA_DIR}" \
    LIPPI_OPS_DB="${LIPPI_OPS_DB}" \
    LIPPI_OPS_SECRET_KEY="${LIPPI_OPS_SECRET_KEY}" \
    LIPPI_OPS_BACKUP_DIR="${LIPPI_OPS_BACKUP_DIR}" \
    LIPPI_OPS_PULSE_DATA_DIR="${LIPPI_OPS_PULSE_DATA_DIR}" \
    LIPPI_OPS_PULSE_DB="${LIPPI_OPS_PULSE_DB}" \
    LIPPI_OPS_PULSE_TIMEZONE="${LIPPI_OPS_PULSE_TIMEZONE}" \
    LIPPI_OPS_VCHECK_DB="${LIPPI_OPS_VCHECK_DB}" \
    LIPPI_OPS_MODULE_SECRET_KEY="${LIPPI_OPS_MODULE_SECRET_KEY}" \
    LIPPI_OPS_VCHECK_REPORT_DIR="${LIPPI_OPS_VCHECK_REPORT_DIR}" \
    LIPPI_OPS_CMDB_DATA_DIR="${LIPPI_OPS_CMDB_DATA_DIR}" \
    LIPPI_OPS_CMDB_DB="${LIPPI_OPS_CMDB_DB}" \
    LIPPI_OPS_IAM_DATA_DIR="${LIPPI_OPS_IAM_DATA_DIR}" \
    LIPPI_OPS_IAM_DB="${LIPPI_OPS_IAM_DB}" \
    LIPPI_OPS_SKIP_BACKGROUND_STARTUP=1 \
    "${APP_DIR}/venv/bin/python" - <<'PY'
import importlib

from lippi_ops.ssl_compat import ensure_legacy_wrap_socket

ensure_legacy_wrap_socket()

mods = [
    "fastapi", "uvicorn", "flask", "flask_sqlalchemy", "sqlalchemy",
    "apscheduler", "pysnmp", "pyVim", "pyVmomi", "openpyxl",
    "cryptography", "psutil", "multipart", "psycopg2", "ldap3", "lippi_ops.backup",
    "lippi_ops.main", "lippi_ops.modules.pulse.router", "lippi_ops.modules.vcheck.main",
    "lippi_ops.modules.cmdb.router", "lippi_ops.modules.iam.router",
]
missing = []
for name in mods:
    try:
        importlib.import_module(name)
    except Exception as exc:
        missing.append(f"{name}: {exc}")
if missing:
    raise SystemExit("dependency check failed\n" + "\n".join(missing))

from lippi_ops.db import init_db
init_db()
from lippi_ops.modules.vcheck.db import init_db as init_vcheck_db
init_vcheck_db()
from lippi_ops.modules.cmdb.db import init_cmdb_db
init_cmdb_db()
from lippi_ops.modules.iam.db import init_iam_db
init_iam_db()
print("dependency check and database initialization completed")
PY
}

start_services() {
  echo "==> Restarting lippi-ops service"
  systemctl daemon-reload
  systemctl enable "${APP_NAME}" >/dev/null
  if ! timeout 60s systemctl restart "${APP_NAME}"; then
    echo "Error: ${APP_NAME} service restart timed out or failed"
    journalctl -u "${APP_NAME}" -n 120 --no-pager || true
    exit 1
  fi
  systemctl enable --now "${APP_NAME}-backup.timer" >/dev/null
  echo "==> Waiting for lippi-ops service to become healthy"
  sleep 3

  if ! systemctl is-active --quiet "${APP_NAME}"; then
    echo "Error: ${APP_NAME} service failed to start"
    journalctl -u "${APP_NAME}" -n 120 --no-pager || true
    exit 1
  fi

  if command -v curl >/dev/null 2>&1; then
    if ! curl -fsS --max-time 8 "http://127.0.0.1:${PORT}/login" >/dev/null; then
      echo "Error: local HTTP health check failed"
      journalctl -u "${APP_NAME}" -n 120 --no-pager || true
      exit 1
    fi
    local logo_check="/tmp/lippi-ops-logo-check.png"
    if ! curl -fsS --max-time 8 "http://127.0.0.1:${PORT}/ops-assets/img/lippi-ops-logo.png?v=install-check" -o "${logo_check}"; then
      echo "Error: logo HTTP check failed"
      journalctl -u "${APP_NAME}" -n 120 --no-pager || true
      exit 1
    fi
    if ! python3 - "${logo_check}" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
if path.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
    raise SystemExit("logo response is not PNG")
PY
    then
      echo "Error: logo HTTP check failed"
      journalctl -u "${APP_NAME}" -n 120 --no-pager || true
      exit 1
    fi
    rm -f "${logo_check}"
  fi
}

configure_aliyun_apt
install_apt_packages
create_directories
create_preinstall_backup
ensure_existing_database_config_supported
copy_application_files
ensure_logo_asset
create_python_environment
install_python_wheels
configure_postgresql_databases
ensure_iam_postgresql_database
create_or_update_env_file
install_systemd_units
fix_permissions
initialize_and_check
start_services

echo
echo "${APP_TITLE} installation completed"
echo "URL: http://<server-ip>:${PORT}"
echo "Default account: admin / admin123"
echo "Manual backup: sudo bash ${APP_DIR}/tools/backup.sh --reason manual"
echo "Restore backup: sudo bash ${APP_DIR}/tools/restore.sh ${BACKUP_DIR}/<backup-file>.tar.gz --yes"
echo "Service status: systemctl status ${APP_NAME} --no-pager"
