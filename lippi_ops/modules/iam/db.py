from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from threading import RLock
from typing import Any, Iterable, Mapping

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool

from lippi_ops.auth import get_secret_key
from lippi_ops.platform_settings import PASSWORD_MASK


DEFAULT_THRESHOLDS = {
    "normal_inactive_days": 90,
    "privileged_inactive_days": 30,
    "password_expiring_days": 7,
    "account_expiring_days": 14,
    "stale_password_days": 180,
}
DEFAULT_CONFIG = {
    "domain_host": "",
    "port": 636,
    "use_ssl": True,
    "bind_dn": "",
    "base_dn": "",
    "timeout_seconds": 8,
    "schedule_cron": "0 2 * * *",
    "sync_enabled": True,
}
RISK_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
RISK_DESCRIPTIONS = {
    "account_expired_enabled": "账号已过期但仍处于启用状态",
    "password_expired_enabled": "密码已过期但账号仍处于启用状态",
    "privileged_password_never_expires": "高权限账号设置了密码永不过期",
    "privileged_inactive": "高权限账号长期未登录",
    "normal_inactive": "普通账号长期未登录",
    "password_expiring": "密码即将到期",
    "account_expiring": "账号即将到期",
    "stale_password": "账号长期未修改密码",
}

_ENGINE: Engine | None = None
_ENGINE_URL = ""
_INIT_LOCK = RLock()
_INITIALIZED_URLS: set[str] = set()


def iam_data_dir() -> Path:
    configured = os.getenv("LIPPI_OPS_IAM_DATA_DIR", "").strip()
    if configured:
        root = Path(configured)
    else:
        core_dir = Path(os.getenv("LIPPI_OPS_DATA_DIR", Path(__file__).resolve().parents[3] / "data" / "core"))
        root = core_dir.parent / "iam"
    root.mkdir(parents=True, exist_ok=True)
    return root


def database_url() -> str:
    configured = os.getenv("LIPPI_OPS_IAM_DB", "").strip()
    if configured:
        if configured.startswith("postgres://"):
            return "postgresql+psycopg2://" + configured[len("postgres://") :]
        if configured.startswith("postgresql://"):
            return "postgresql+psycopg2://" + configured[len("postgresql://") :]
        return configured
    return f"sqlite:///{iam_data_dir() / 'lippi-iam.db'}"


def db_path() -> Path:
    configured = database_url()
    if configured.startswith("sqlite:///"):
        return Path(configured[len("sqlite:///") :])
    raise ValueError("LIPPI_OPS_IAM_DB is not a sqlite database")


def engine() -> Engine:
    global _ENGINE, _ENGINE_URL
    url = database_url()
    if _ENGINE is not None and _ENGINE_URL == url:
        return _ENGINE
    options: dict[str, Any] = {"pool_pre_ping": True, "future": True}
    if url.startswith("sqlite"):
        path = db_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        options["connect_args"] = {"timeout": 5}
        options["poolclass"] = NullPool
    _ENGINE = create_engine(url, **options)
    _ENGINE_URL = url
    return _ENGINE


def is_postgres() -> bool:
    return engine().dialect.name == "postgresql"


def _ensure_column(conn, table: str, column: str, definition: str) -> None:
    if conn.engine.dialect.name == "postgresql":
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}"))
        return
    columns = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).all()}
    if column not in columns:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}"))


def init_iam_db(force: bool = False) -> None:
    url = database_url()
    if not force and url in _INITIALIZED_URLS:
        return
    with _INIT_LOCK:
        if not force and url in _INITIALIZED_URLS:
            return
        db = engine()
        with db.begin() as conn:
            if db.dialect.name == "sqlite":
                conn.execute(text("PRAGMA busy_timeout=5000"))
                conn.execute(text("PRAGMA foreign_keys=ON"))
            id_type = "SERIAL PRIMARY KEY" if db.dialect.name == "postgresql" else "INTEGER PRIMARY KEY AUTOINCREMENT"
            conn.execute(
                text(
                    f"""
                    CREATE TABLE IF NOT EXISTS iam_config (
                        id {id_type},
                        domain_host TEXT NOT NULL DEFAULT '',
                        port INTEGER NOT NULL DEFAULT 636,
                        use_ssl INTEGER NOT NULL DEFAULT 1,
                        bind_dn TEXT NOT NULL DEFAULT '',
                        bind_password_secret TEXT NOT NULL DEFAULT '',
                        base_dn TEXT NOT NULL DEFAULT '',
                        timeout_seconds INTEGER NOT NULL DEFAULT 8,
                        schedule_cron TEXT NOT NULL DEFAULT '0 2 * * *',
                        sync_enabled INTEGER NOT NULL DEFAULT 1,
                        last_test_at TEXT NOT NULL DEFAULT '',
                        last_test_status TEXT NOT NULL DEFAULT '',
                        last_test_error TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    f"""
                    CREATE TABLE IF NOT EXISTS iam_thresholds (
                        id {id_type},
                        key TEXT NOT NULL UNIQUE,
                        value INTEGER NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    f"""
                    CREATE TABLE IF NOT EXISTS iam_sync_logs (
                        id {id_type},
                        sync_type TEXT NOT NULL DEFAULT 'manual',
                        status TEXT NOT NULL DEFAULT 'running',
                        started_at TEXT NOT NULL,
                        finished_at TEXT NOT NULL DEFAULT '',
                        account_count INTEGER NOT NULL DEFAULT 0,
                        group_count INTEGER NOT NULL DEFAULT 0,
                        risk_count INTEGER NOT NULL DEFAULT 0,
                        error TEXT NOT NULL DEFAULT '',
                        triggered_by TEXT NOT NULL DEFAULT ''
                    )
                    """
                )
            )
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_iam_sync_logs_started ON iam_sync_logs(started_at)"))
            conn.execute(
                text(
                    f"""
                    CREATE TABLE IF NOT EXISTS iam_ad_accounts (
                        id {id_type},
                        object_guid TEXT NOT NULL UNIQUE,
                        sid TEXT NOT NULL DEFAULT '',
                        dn TEXT NOT NULL DEFAULT '',
                        sam_account_name TEXT NOT NULL DEFAULT '',
                        user_principal_name TEXT NOT NULL DEFAULT '',
                        display_name TEXT NOT NULL DEFAULT '',
                        cn TEXT NOT NULL DEFAULT '',
                        description TEXT NOT NULL DEFAULT '',
                        mail TEXT NOT NULL DEFAULT '',
                        mobile TEXT NOT NULL DEFAULT '',
                        department TEXT NOT NULL DEFAULT '',
                        title TEXT NOT NULL DEFAULT '',
                        company TEXT NOT NULL DEFAULT '',
                        ou_path TEXT NOT NULL DEFAULT '',
                        enabled INTEGER NOT NULL DEFAULT 0,
                        locked INTEGER NOT NULL DEFAULT 0,
                        account_expires_at TEXT NOT NULL DEFAULT '',
                        last_logon_at TEXT NOT NULL DEFAULT '',
                        pwd_last_set_at TEXT NOT NULL DEFAULT '',
                        password_never_expires INTEGER NOT NULL DEFAULT 0,
                        password_expired INTEGER NOT NULL DEFAULT 0,
                        password_expires_at TEXT NOT NULL DEFAULT '',
                        member_of_json TEXT NOT NULL DEFAULT '[]',
                        primary_group_id TEXT NOT NULL DEFAULT '',
                        user_account_control INTEGER NOT NULL DEFAULT 0,
                        is_privileged INTEGER NOT NULL DEFAULT 0,
                        privileged_via_json TEXT NOT NULL DEFAULT '[]',
                        raw_json TEXT NOT NULL DEFAULT '{{}}',
                        last_synced_at TEXT NOT NULL
                    )
                    """
                )
            )
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_iam_accounts_name ON iam_ad_accounts(sam_account_name)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_iam_accounts_department ON iam_ad_accounts(department)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_iam_accounts_ou ON iam_ad_accounts(ou_path)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_iam_accounts_privileged ON iam_ad_accounts(is_privileged)"))
            _ensure_column(conn, "iam_ad_accounts", "cn", "TEXT NOT NULL DEFAULT ''")
            _ensure_column(conn, "iam_ad_accounts", "description", "TEXT NOT NULL DEFAULT ''")
            conn.execute(
                text(
                    f"""
                    CREATE TABLE IF NOT EXISTS iam_ad_groups (
                        id {id_type},
                        object_guid TEXT NOT NULL UNIQUE,
                        sid TEXT NOT NULL DEFAULT '',
                        dn TEXT NOT NULL DEFAULT '',
                        name TEXT NOT NULL DEFAULT '',
                        sam_account_name TEXT NOT NULL DEFAULT '',
                        description TEXT NOT NULL DEFAULT '',
                        group_type TEXT NOT NULL DEFAULT '',
                        scope TEXT NOT NULL DEFAULT '',
                        ou_path TEXT NOT NULL DEFAULT '',
                        member_count INTEGER NOT NULL DEFAULT 0,
                        is_privileged_group INTEGER NOT NULL DEFAULT 0,
                        member_of_json TEXT NOT NULL DEFAULT '[]',
                        members_json TEXT NOT NULL DEFAULT '[]',
                        raw_json TEXT NOT NULL DEFAULT '{{}}',
                        last_synced_at TEXT NOT NULL
                    )
                    """
                )
            )
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_iam_groups_name ON iam_ad_groups(name)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_iam_groups_privileged ON iam_ad_groups(is_privileged_group)"))
            _ensure_column(conn, "iam_ad_groups", "description", "TEXT NOT NULL DEFAULT ''")
            conn.execute(
                text(
                    f"""
                    CREATE TABLE IF NOT EXISTS iam_risks (
                        id {id_type},
                        account_guid TEXT NOT NULL DEFAULT '',
                        sam_account_name TEXT NOT NULL DEFAULT '',
                        display_name TEXT NOT NULL DEFAULT '',
                        department TEXT NOT NULL DEFAULT '',
                        ou_path TEXT NOT NULL DEFAULT '',
                        is_privileged INTEGER NOT NULL DEFAULT 0,
                        enabled INTEGER NOT NULL DEFAULT 0,
                        risk_type TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        description TEXT NOT NULL DEFAULT '',
                        evidence_json TEXT NOT NULL DEFAULT '{{}}',
                        last_logon_at TEXT NOT NULL DEFAULT '',
                        password_expires_at TEXT NOT NULL DEFAULT '',
                        account_expires_at TEXT NOT NULL DEFAULT '',
                        detected_at TEXT NOT NULL,
                        last_synced_at TEXT NOT NULL
                    )
                    """
                )
            )
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_iam_risks_type ON iam_risks(risk_type)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_iam_risks_severity ON iam_risks(severity)"))
            _seed_defaults(conn)
        _INITIALIZED_URLS.add(url)


def get_config(mask_secret: bool = True) -> dict:
    init_iam_db()
    with engine().connect() as conn:
        row = conn.execute(text("SELECT * FROM iam_config ORDER BY id ASC LIMIT 1")).mappings().first()
    if not row:
        return {
            **DEFAULT_CONFIG,
            "bind_password": "",
            "has_bind_password": False,
            "last_test_at": "",
            "last_test_status": "",
            "last_test_error": "",
        }
    item = config_to_dict(row)
    secret = decrypt_secret(row["bind_password_secret"])
    item["bind_password"] = PASSWORD_MASK if mask_secret and secret else secret
    item["has_bind_password"] = bool(secret)
    return item


def save_config(payload: Mapping[str, Any]) -> dict:
    init_iam_db()
    current = get_config(mask_secret=False)
    values = {
        "domain_host": _clean(payload.get("domain_host", current.get("domain_host"))),
        "port": _bounded_int(payload.get("port", current.get("port", 636)), 1, 65535, 636),
        "use_ssl": 1 if _bool(payload.get("use_ssl", current.get("use_ssl", True))) else 0,
        "bind_dn": _clean(payload.get("bind_dn", current.get("bind_dn"))),
        "base_dn": _clean(payload.get("base_dn", current.get("base_dn"))),
        "timeout_seconds": _bounded_int(payload.get("timeout_seconds", current.get("timeout_seconds", 8)), 1, 120, 8),
        "schedule_cron": _clean(payload.get("schedule_cron", current.get("schedule_cron") or "0 2 * * *")) or "0 2 * * *",
        "sync_enabled": 1 if _bool(payload.get("sync_enabled", current.get("sync_enabled", True))) else 0,
        "updated_at": _now(),
    }
    incoming_password = str(payload.get("bind_password", ""))
    if incoming_password and incoming_password != PASSWORD_MASK:
        password_secret = encrypt_secret(incoming_password)
    else:
        password_secret = encrypt_secret(current.get("bind_password", ""))
    with engine().begin() as conn:
        existing = conn.execute(text("SELECT id FROM iam_config ORDER BY id ASC LIMIT 1")).mappings().first()
        if existing:
            conn.execute(
                text(
                    """
                    UPDATE iam_config
                    SET domain_host = :domain_host,
                        port = :port,
                        use_ssl = :use_ssl,
                        bind_dn = :bind_dn,
                        bind_password_secret = :bind_password_secret,
                        base_dn = :base_dn,
                        timeout_seconds = :timeout_seconds,
                        schedule_cron = :schedule_cron,
                        sync_enabled = :sync_enabled,
                        updated_at = :updated_at
                    WHERE id = :id
                    """
                ),
                {**values, "bind_password_secret": password_secret, "id": existing["id"]},
            )
        else:
            conn.execute(
                text(
                    """
                    INSERT INTO iam_config
                        (domain_host, port, use_ssl, bind_dn, bind_password_secret, base_dn,
                         timeout_seconds, schedule_cron, sync_enabled, created_at, updated_at)
                    VALUES
                        (:domain_host, :port, :use_ssl, :bind_dn, :bind_password_secret, :base_dn,
                         :timeout_seconds, :schedule_cron, :sync_enabled, :created_at, :updated_at)
                    """
                ),
                {**values, "bind_password_secret": password_secret, "created_at": _now()},
            )
    return get_config(mask_secret=True)


def record_connection_test(status: str, error: str = "") -> None:
    init_iam_db()
    with engine().begin() as conn:
        row = conn.execute(text("SELECT id FROM iam_config ORDER BY id ASC LIMIT 1")).mappings().first()
        if not row:
            return
        conn.execute(
            text(
                """
                UPDATE iam_config
                SET last_test_at = :last_test_at,
                    last_test_status = :last_test_status,
                    last_test_error = :last_test_error,
                    updated_at = :updated_at
                WHERE id = :id
                """
            ),
            {
                "last_test_at": _now(),
                "last_test_status": status,
                "last_test_error": _compact(error, 1000),
                "updated_at": _now(),
                "id": row["id"],
            },
        )


def get_thresholds() -> dict[str, int]:
    init_iam_db()
    with engine().connect() as conn:
        rows = conn.execute(text("SELECT key, value FROM iam_thresholds")).mappings().all()
    values = dict(DEFAULT_THRESHOLDS)
    values.update({str(row["key"]): int(row["value"]) for row in rows if str(row["key"]) in DEFAULT_THRESHOLDS})
    return values


def save_thresholds(payload: Mapping[str, Any]) -> dict[str, int]:
    init_iam_db()
    values = {}
    for key, default in DEFAULT_THRESHOLDS.items():
        values[key] = _bounded_int(payload.get(key, default), 1, 3650, default)
    now = _now()
    with engine().begin() as conn:
        for key, value in values.items():
            conn.execute(
                text(
                    """
                    INSERT INTO iam_thresholds (key, value, updated_at)
                    VALUES (:key, :value, :updated_at)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                    """
                ),
                {"key": key, "value": value, "updated_at": now},
            )
        risks = recalculate_risks_in_conn(conn, values)
    return {**values, "risk_count": risks}


def create_sync_log(sync_type: str, triggered_by: str) -> int:
    init_iam_db()
    with engine().begin() as conn:
        if conn.engine.dialect.name == "postgresql":
            row = conn.execute(
                text(
                    """
                    INSERT INTO iam_sync_logs (sync_type, status, started_at, triggered_by)
                    VALUES (:sync_type, 'running', :started_at, :triggered_by)
                    RETURNING id
                    """
                ),
                {"sync_type": sync_type, "started_at": _now(), "triggered_by": triggered_by or "system"},
            ).mappings().first()
            if row is None:
                raise RuntimeError("failed to create IAM sync log")
            return int(row["id"])
        result = conn.execute(
            text(
                """
                INSERT INTO iam_sync_logs (sync_type, status, started_at, triggered_by)
                VALUES (:sync_type, 'running', :started_at, :triggered_by)
                """
            ),
            {"sync_type": sync_type, "started_at": _now(), "triggered_by": triggered_by or "system"},
        )
        return int(result.lastrowid)


def finish_sync_log(log_id: int, status: str, account_count: int = 0, group_count: int = 0, risk_count: int = 0, error: str = "") -> None:
    init_iam_db()
    with engine().begin() as conn:
        conn.execute(
            text(
                """
                UPDATE iam_sync_logs
                SET status = :status,
                    finished_at = :finished_at,
                    account_count = :account_count,
                    group_count = :group_count,
                    risk_count = :risk_count,
                    error = :error
                WHERE id = :id
                """
            ),
            {
                "id": log_id,
                "status": status,
                "finished_at": _now(),
                "account_count": int(account_count or 0),
                "group_count": int(group_count or 0),
                "risk_count": int(risk_count or 0),
                "error": _compact(error, 2000),
            },
        )


def replace_inventory(accounts: Iterable[Mapping[str, Any]], groups: Iterable[Mapping[str, Any]]) -> dict:
    init_iam_db()
    account_rows = list(accounts or [])
    group_rows = list(groups or [])
    synced_at = _now()
    thresholds = get_thresholds()
    with engine().begin() as conn:
        conn.execute(text("DELETE FROM iam_risks"))
        conn.execute(text("DELETE FROM iam_ad_accounts"))
        conn.execute(text("DELETE FROM iam_ad_groups"))
        for group in group_rows:
            conn.execute(
                text(
                    """
                    INSERT INTO iam_ad_groups
                        (object_guid, sid, dn, name, sam_account_name, description, group_type, scope, ou_path,
                         member_count, is_privileged_group, member_of_json, members_json, raw_json, last_synced_at)
                    VALUES
                        (:object_guid, :sid, :dn, :name, :sam_account_name, :description, :group_type, :scope, :ou_path,
                         :member_count, :is_privileged_group, :member_of_json, :members_json, :raw_json, :last_synced_at)
                    """
                ),
                {
                    "object_guid": _clean(group.get("object_guid")) or stable_guid(group.get("dn"), group.get("name")),
                    "sid": _clean(group.get("sid")),
                    "dn": _clean(group.get("dn")),
                    "name": _clean(group.get("name")),
                    "sam_account_name": _clean(group.get("sam_account_name")),
                    "description": _clean(group.get("description")),
                    "group_type": _clean(group.get("group_type")),
                    "scope": _clean(group.get("scope")),
                    "ou_path": _clean(group.get("ou_path")),
                    "member_count": int(group.get("member_count") or 0),
                    "is_privileged_group": 1 if group.get("is_privileged_group") else 0,
                    "member_of_json": json_dumps(group.get("member_of") or []),
                    "members_json": json_dumps(group.get("members") or []),
                    "raw_json": json_dumps(group.get("raw") or {}),
                    "last_synced_at": synced_at,
                },
            )
        for account in account_rows:
            conn.execute(
                text(
                    """
                    INSERT INTO iam_ad_accounts
                        (object_guid, sid, dn, sam_account_name, user_principal_name, display_name, cn, description, mail,
                         mobile, department, title, company, ou_path, enabled, locked, account_expires_at,
                         last_logon_at, pwd_last_set_at, password_never_expires, password_expired,
                         password_expires_at, member_of_json, primary_group_id, user_account_control,
                         is_privileged, privileged_via_json, raw_json, last_synced_at)
                    VALUES
                        (:object_guid, :sid, :dn, :sam_account_name, :user_principal_name, :display_name, :cn, :description, :mail,
                         :mobile, :department, :title, :company, :ou_path, :enabled, :locked, :account_expires_at,
                         :last_logon_at, :pwd_last_set_at, :password_never_expires, :password_expired,
                         :password_expires_at, :member_of_json, :primary_group_id, :user_account_control,
                         :is_privileged, :privileged_via_json, :raw_json, :last_synced_at)
                    """
                ),
                {
                    "object_guid": _clean(account.get("object_guid")) or stable_guid(account.get("dn"), account.get("sam_account_name")),
                    "sid": _clean(account.get("sid")),
                    "dn": _clean(account.get("dn")),
                    "sam_account_name": _clean(account.get("sam_account_name")),
                    "user_principal_name": _clean(account.get("user_principal_name")),
                    "display_name": _clean(account.get("display_name")),
                    "cn": _clean(account.get("cn")),
                    "description": _clean(account.get("description")),
                    "mail": _clean(account.get("mail")),
                    "mobile": _clean(account.get("mobile")),
                    "department": _clean(account.get("department")),
                    "title": _clean(account.get("title")),
                    "company": _clean(account.get("company")),
                    "ou_path": _clean(account.get("ou_path")),
                    "enabled": 1 if account.get("enabled") else 0,
                    "locked": 1 if account.get("locked") else 0,
                    "account_expires_at": _clean(account.get("account_expires_at")),
                    "last_logon_at": _clean(account.get("last_logon_at")),
                    "pwd_last_set_at": _clean(account.get("pwd_last_set_at")),
                    "password_never_expires": 1 if account.get("password_never_expires") else 0,
                    "password_expired": 1 if account.get("password_expired") else 0,
                    "password_expires_at": _clean(account.get("password_expires_at")),
                    "member_of_json": json_dumps(account.get("member_of") or []),
                    "primary_group_id": _clean(account.get("primary_group_id")),
                    "user_account_control": int(account.get("user_account_control") or 0),
                    "is_privileged": 1 if account.get("is_privileged") else 0,
                    "privileged_via_json": json_dumps(account.get("privileged_via") or []),
                    "raw_json": json_dumps(account.get("raw") or {}),
                    "last_synced_at": synced_at,
                },
            )
        risk_count = recalculate_risks_in_conn(conn, thresholds)
    return {"account_count": len(account_rows), "group_count": len(group_rows), "risk_count": risk_count, "synced_at": synced_at}


def summary() -> dict:
    init_iam_db()
    with engine().connect() as conn:
        accounts = int(conn.execute(text("SELECT COUNT(*) FROM iam_ad_accounts")).scalar() or 0)
        enabled = int(conn.execute(text("SELECT COUNT(*) FROM iam_ad_accounts WHERE enabled = 1")).scalar() or 0)
        groups = int(conn.execute(text("SELECT COUNT(*) FROM iam_ad_groups")).scalar() or 0)
        privileged = int(conn.execute(text("SELECT COUNT(*) FROM iam_ad_accounts WHERE is_privileged = 1")).scalar() or 0)
        risks = int(conn.execute(text("SELECT COUNT(*) FROM iam_risks")).scalar() or 0)
        last_sync = conn.execute(text("SELECT * FROM iam_sync_logs ORDER BY id DESC LIMIT 1")).mappings().first()
        risk_rows = conn.execute(text("SELECT severity, COUNT(*) AS total FROM iam_risks GROUP BY severity")).mappings().all()
    risk_counts = {row["severity"]: int(row["total"]) for row in risk_rows}
    return {
        "accounts": accounts,
        "enabled_accounts": enabled,
        "disabled_accounts": max(accounts - enabled, 0),
        "groups": groups,
        "privileged_accounts": privileged,
        "risks": risks,
        "risk_counts": risk_counts,
        "last_sync": sync_log_to_dict(last_sync) if last_sync else None,
        "thresholds": get_thresholds(),
    }


def list_accounts(filters: Mapping[str, Any]) -> dict:
    rows = _filtered_accounts(filters)
    return _paged_response("accounts", rows, filters)


def list_groups(filters: Mapping[str, Any]) -> dict:
    init_iam_db()
    q = _clean(filters.get("q")).lower()
    ou = _clean(filters.get("ou")).lower()
    privileged = _clean(filters.get("privileged"))
    scope = _clean(filters.get("scope"))
    member_bucket = _clean(filters.get("member_bucket"))
    with engine().connect() as conn:
        rows = [group_to_dict(row) for row in conn.execute(text("SELECT * FROM iam_ad_groups ORDER BY is_privileged_group DESC, name ASC")).mappings().all()]
    result = []
    for row in rows:
        haystack = " ".join([row["name"], row["sam_account_name"], row["description"], row["dn"], row["ou_path"]]).lower()
        if q and q not in haystack:
            continue
        if ou and ou not in row["ou_path"].lower():
            continue
        if privileged == "true" and not row["is_privileged_group"]:
            continue
        if privileged == "false" and row["is_privileged_group"]:
            continue
        if scope and row["scope"] != scope:
            continue
        if member_bucket == "empty" and row["member_count"] != 0:
            continue
        if member_bucket == "small" and not (1 <= row["member_count"] <= 10):
            continue
        if member_bucket == "medium" and not (11 <= row["member_count"] <= 100):
            continue
        if member_bucket == "large" and row["member_count"] <= 100:
            continue
        result.append(row)
    return _paged_response("groups", result, filters)


def list_risks(filters: Mapping[str, Any]) -> dict:
    init_iam_db()
    q = _clean(filters.get("q")).lower()
    severity = _clean(filters.get("severity"))
    risk_type = _clean(filters.get("risk_type"))
    privileged = _clean(filters.get("privileged"))
    enabled = _clean(filters.get("enabled"))
    due = _clean(filters.get("due"))
    with engine().connect() as conn:
        rows = [risk_to_dict(row) for row in conn.execute(text("SELECT * FROM iam_risks")).mappings().all()]
    result = []
    for row in rows:
        haystack = " ".join([row["sam_account_name"], row["display_name"], row["department"], row["ou_path"], row["description"]]).lower()
        if q and q not in haystack:
            continue
        if severity and row["severity"] != severity:
            continue
        if risk_type and row["risk_type"] != risk_type:
            continue
        if privileged == "true" and not row["is_privileged"]:
            continue
        if privileged == "false" and row["is_privileged"]:
            continue
        if enabled == "true" and not row["enabled"]:
            continue
        if enabled == "false" and row["enabled"]:
            continue
        if due == "password" and not row["password_expires_at"]:
            continue
        if due == "account" and not row["account_expires_at"]:
            continue
        if due == "login" and row["risk_type"] not in {"privileged_inactive", "normal_inactive"}:
            continue
        result.append(row)
    result.sort(key=lambda item: (RISK_ORDER.get(item["severity"], 9), item["risk_type"], item["sam_account_name"]))
    return _paged_response("risks", result, filters)


def _paged_response(key: str, rows: list[dict], filters: Mapping[str, Any]) -> dict:
    total = len(rows)
    page = max(1, int(filters.get("page") or 1))
    page_size = max(1, min(int(filters.get("page_size") or 100), 500))
    start = (page - 1) * page_size
    return {key: rows[start : start + page_size], "total": total, "page": page, "page_size": page_size}


def list_sync_logs(limit: int = 200, status: str = "") -> list[dict]:
    init_iam_db()
    limit = max(1, min(int(limit or 200), 1000))
    with engine().connect() as conn:
        rows = conn.execute(text("SELECT * FROM iam_sync_logs ORDER BY id DESC LIMIT :limit"), {"limit": limit}).mappings().all()
    items = [sync_log_to_dict(row) for row in rows]
    if status:
        items = [item for item in items if item["status"] == status]
    return items


def options() -> dict:
    init_iam_db()
    with engine().connect() as conn:
        departments = [row["department"] for row in conn.execute(text("SELECT DISTINCT department FROM iam_ad_accounts WHERE department != '' ORDER BY department ASC")).mappings().all()]
        ous = [row["ou_path"] for row in conn.execute(text("SELECT DISTINCT ou_path FROM iam_ad_accounts WHERE ou_path != '' ORDER BY ou_path ASC")).mappings().all()]
        groups = [row["name"] for row in conn.execute(text("SELECT DISTINCT name FROM iam_ad_groups WHERE name != '' ORDER BY name ASC")).mappings().all()]
        risk_types = [row["risk_type"] for row in conn.execute(text("SELECT DISTINCT risk_type FROM iam_risks ORDER BY risk_type ASC")).mappings().all()]
    return {"departments": departments, "ous": ous, "groups": groups, "risk_types": risk_types}


def export_rows(kind: str) -> list[dict]:
    if kind == "accounts":
        return _filtered_accounts({})
    if kind == "privileged":
        return _filtered_accounts({"privileged": "true"})
    if kind == "groups":
        return list_groups({})["groups"]
    if kind == "risks":
        return list_risks({})["risks"]
    if kind == "sync-logs":
        return list_sync_logs(limit=1000)
    raise ValueError("unsupported export kind")


def latest_sync_time() -> str:
    init_iam_db()
    with engine().connect() as conn:
        row = conn.execute(text("SELECT finished_at, started_at FROM iam_sync_logs WHERE status = 'success' ORDER BY id DESC LIMIT 1")).mappings().first()
    return (row["finished_at"] or row["started_at"]) if row else ""


def recalculate_risks_in_conn(conn, thresholds: Mapping[str, int]) -> int:
    conn.execute(text("DELETE FROM iam_risks"))
    accounts = [account_to_dict(row) for row in conn.execute(text("SELECT * FROM iam_ad_accounts")).mappings().all()]
    now = datetime.now(timezone.utc)
    detected_at = _now()
    risks: list[dict] = []
    for account in accounts:
        enabled = bool(account["enabled"])
        privileged = bool(account["is_privileged"])
        last_logon = _parse_dt(account.get("last_logon_at"))
        account_expires = _parse_dt(account.get("account_expires_at"))
        password_expires = _parse_dt(account.get("password_expires_at"))
        pwd_last_set = _parse_dt(account.get("pwd_last_set_at"))

        if enabled and account_expires and account_expires < now:
            risks.append(_risk(account, "account_expired_enabled", "high", "账号已过期但仍处于启用状态", {"account_expires_at": account["account_expires_at"]}))
        if enabled and account.get("password_expired"):
            risks.append(_risk(account, "password_expired_enabled", "medium", "密码已过期但账号仍处于启用状态", {"password_expires_at": account.get("password_expires_at", "")}))
        if enabled and privileged and account.get("password_never_expires"):
            risks.append(_risk(account, "privileged_password_never_expires", "high", "高权限账号设置了密码永不过期", {"user_account_control": account.get("user_account_control", 0)}))
        if enabled and last_logon:
            inactive_days = (now - last_logon).days
            if privileged and inactive_days > int(thresholds["privileged_inactive_days"]):
                risks.append(_risk(account, "privileged_inactive", "high", f"高权限账号超过 {thresholds['privileged_inactive_days']} 天未登录", {"inactive_days": inactive_days}))
            elif not privileged and inactive_days > int(thresholds["normal_inactive_days"]):
                risks.append(_risk(account, "normal_inactive", "medium", f"普通账号超过 {thresholds['normal_inactive_days']} 天未登录", {"inactive_days": inactive_days}))
        if enabled and password_expires:
            days = (password_expires - now).days
            if 0 <= days <= int(thresholds["password_expiring_days"]):
                risks.append(_risk(account, "password_expiring", "medium", f"密码将在 {thresholds['password_expiring_days']} 天内到期", {"days_left": days}))
        if enabled and account_expires:
            days = (account_expires - now).days
            if 0 <= days <= int(thresholds["account_expiring_days"]):
                risks.append(_risk(account, "account_expiring", "medium", f"账号将在 {thresholds['account_expiring_days']} 天内到期", {"days_left": days}))
        if enabled and pwd_last_set:
            stale_days = (now - pwd_last_set).days
            if stale_days > int(thresholds["stale_password_days"]):
                risks.append(_risk(account, "stale_password", "low", f"账号超过 {thresholds['stale_password_days']} 天未修改密码", {"stale_days": stale_days}))

    for item in risks:
        conn.execute(
            text(
                """
                INSERT INTO iam_risks
                    (account_guid, sam_account_name, display_name, department, ou_path, is_privileged,
                     enabled, risk_type, severity, description, evidence_json, last_logon_at,
                     password_expires_at, account_expires_at, detected_at, last_synced_at)
                VALUES
                    (:account_guid, :sam_account_name, :display_name, :department, :ou_path, :is_privileged,
                     :enabled, :risk_type, :severity, :description, :evidence_json, :last_logon_at,
                     :password_expires_at, :account_expires_at, :detected_at, :last_synced_at)
                """
            ),
            {**item, "detected_at": detected_at, "last_synced_at": item.get("last_synced_at") or detected_at},
        )
    return len(risks)


def _filtered_accounts(filters: Mapping[str, Any]) -> list[dict]:
    init_iam_db()
    with engine().connect() as conn:
        rows = [account_to_dict(row) for row in conn.execute(text("SELECT * FROM iam_ad_accounts ORDER BY is_privileged DESC, sam_account_name ASC")).mappings().all()]
        risk_accounts = {row["account_guid"] for row in conn.execute(text("SELECT DISTINCT account_guid FROM iam_risks")).mappings().all()}
    q = _clean(filters.get("q")).lower()
    department = _clean(filters.get("department"))
    ou = _clean(filters.get("ou")).lower()
    status = _clean(filters.get("status"))
    group = _clean(filters.get("group")).lower()
    privileged = _clean(filters.get("privileged"))
    risk = _clean(filters.get("risk"))
    locked = _clean(filters.get("locked"))
    password_policy = _clean(filters.get("password_policy"))
    last_login = _clean(filters.get("last_login"))
    account_expiry = _clean(filters.get("account_expiry"))
    thresholds = get_thresholds()
    now = datetime.now(timezone.utc)
    result = []
    for row in rows:
        haystack = " ".join([row["sam_account_name"], row["user_principal_name"], row["display_name"], row["cn"], row["description"], row["mail"], row["department"], row["ou_path"], row["dn"]]).lower()
        if q and q not in haystack:
            continue
        if department and row["department"] != department:
            continue
        if ou and ou not in row["ou_path"].lower():
            continue
        if status == "enabled" and not row["enabled"]:
            continue
        if status == "disabled" and row["enabled"]:
            continue
        if group and group not in " ".join(row["member_of"]).lower():
            continue
        if privileged == "true" and not row["is_privileged"]:
            continue
        if privileged == "false" and row["is_privileged"]:
            continue
        if risk == "true" and row["object_guid"] not in risk_accounts:
            continue
        if risk == "false" and row["object_guid"] in risk_accounts:
            continue
        if locked == "true" and not row["locked"]:
            continue
        if locked == "false" and row["locked"]:
            continue
        password_expires = _parse_dt(row.get("password_expires_at"))
        if password_policy == "never" and not row["password_never_expires"]:
            continue
        if password_policy == "expired" and not row["password_expired"]:
            continue
        if password_policy == "expiring":
            days = (password_expires - now).days if password_expires else None
            if days is None or days < 0 or days > int(thresholds["password_expiring_days"]):
                continue
        if password_policy == "normal" and (row["password_never_expires"] or row["password_expired"]):
            continue
        last_logon = _parse_dt(row.get("last_logon_at"))
        if last_login == "never" and last_logon:
            continue
        if last_login in {"30", "90", "180"}:
            if not last_logon or (now - last_logon).days <= int(last_login):
                continue
        if last_login == "active30":
            if not last_logon or (now - last_logon).days > 30:
                continue
        account_expires = _parse_dt(row.get("account_expires_at"))
        if account_expiry == "never" and account_expires:
            continue
        if account_expiry == "expired" and (not account_expires or account_expires >= now):
            continue
        if account_expiry == "expiring":
            days = (account_expires - now).days if account_expires else None
            if days is None or days < 0 or days > int(thresholds["account_expiring_days"]):
                continue
        row["has_risk"] = row["object_guid"] in risk_accounts
        result.append(row)
    return result


def _seed_defaults(conn) -> None:
    now = _now()
    for key, value in DEFAULT_THRESHOLDS.items():
        conn.execute(
            text(
                """
                INSERT INTO iam_thresholds (key, value, updated_at)
                VALUES (:key, :value, :updated_at)
                ON CONFLICT(key) DO NOTHING
                """
            ),
            {"key": key, "value": value, "updated_at": now},
        )


def _risk(account: Mapping[str, Any], risk_type: str, severity: str, description: str, evidence: Mapping[str, Any]) -> dict:
    return {
        "account_guid": account.get("object_guid", ""),
        "sam_account_name": account.get("sam_account_name", ""),
        "display_name": account.get("display_name", ""),
        "department": account.get("department", ""),
        "ou_path": account.get("ou_path", ""),
        "is_privileged": 1 if account.get("is_privileged") else 0,
        "enabled": 1 if account.get("enabled") else 0,
        "risk_type": risk_type,
        "severity": severity,
        "description": RISK_DESCRIPTIONS.get(risk_type, description),
        "evidence_json": json_dumps(dict(evidence)),
        "last_logon_at": account.get("last_logon_at", ""),
        "password_expires_at": account.get("password_expires_at", ""),
        "account_expires_at": account.get("account_expires_at", ""),
        "last_synced_at": account.get("last_synced_at", ""),
    }


def config_to_dict(row: Mapping[Any, Any]) -> dict:
    return {
        "domain_host": row["domain_host"] or "",
        "port": int(row["port"] or 636),
        "use_ssl": bool(row["use_ssl"]),
        "bind_dn": row["bind_dn"] or "",
        "base_dn": row["base_dn"] or "",
        "timeout_seconds": int(row["timeout_seconds"] or 8),
        "schedule_cron": row["schedule_cron"] or "0 2 * * *",
        "sync_enabled": bool(row["sync_enabled"]),
        "last_test_at": row["last_test_at"] or "",
        "last_test_status": row["last_test_status"] or "",
        "last_test_error": row["last_test_error"] or "",
        "updated_at": row["updated_at"] or "",
    }


def account_to_dict(row: Mapping[Any, Any]) -> dict:
    return {
        "id": int(row["id"]),
        "object_guid": row["object_guid"] or "",
        "sid": row["sid"] or "",
        "dn": row["dn"] or "",
        "sam_account_name": row["sam_account_name"] or "",
        "user_principal_name": row["user_principal_name"] or "",
        "display_name": row["display_name"] or "",
        "cn": row["cn"] or "",
        "description": row["description"] or "",
        "mail": row["mail"] or "",
        "mobile": row["mobile"] or "",
        "department": row["department"] or "",
        "title": row["title"] or "",
        "company": row["company"] or "",
        "ou_path": row["ou_path"] or "",
        "enabled": bool(row["enabled"]),
        "locked": bool(row["locked"]),
        "account_expires_at": row["account_expires_at"] or "",
        "last_logon_at": row["last_logon_at"] or "",
        "pwd_last_set_at": row["pwd_last_set_at"] or "",
        "password_never_expires": bool(row["password_never_expires"]),
        "password_expired": bool(row["password_expired"]),
        "password_expires_at": row["password_expires_at"] or "",
        "member_of": json_loads(row["member_of_json"], []),
        "primary_group_id": row["primary_group_id"] or "",
        "user_account_control": int(row["user_account_control"] or 0),
        "is_privileged": bool(row["is_privileged"]),
        "privileged_via": json_loads(row["privileged_via_json"], []),
        "last_synced_at": row["last_synced_at"] or "",
    }


def group_to_dict(row: Mapping[Any, Any]) -> dict:
    return {
        "id": int(row["id"]),
        "object_guid": row["object_guid"] or "",
        "sid": row["sid"] or "",
        "dn": row["dn"] or "",
        "name": row["name"] or "",
        "sam_account_name": row["sam_account_name"] or "",
        "description": row["description"] or "",
        "group_type": row["group_type"] or "",
        "scope": row["scope"] or "",
        "ou_path": row["ou_path"] or "",
        "member_count": int(row["member_count"] or 0),
        "is_privileged_group": bool(row["is_privileged_group"]),
        "member_of": json_loads(row["member_of_json"], []),
        "members": json_loads(row["members_json"], []),
        "last_synced_at": row["last_synced_at"] or "",
    }


def risk_to_dict(row: Mapping[Any, Any]) -> dict:
    return {
        "id": int(row["id"]),
        "account_guid": row["account_guid"] or "",
        "sam_account_name": row["sam_account_name"] or "",
        "display_name": row["display_name"] or "",
        "department": row["department"] or "",
        "ou_path": row["ou_path"] or "",
        "is_privileged": bool(row["is_privileged"]),
        "enabled": bool(row["enabled"]),
        "risk_type": row["risk_type"] or "",
        "severity": row["severity"] or "medium",
        "description": RISK_DESCRIPTIONS.get(row["risk_type"] or "", row["description"] or ""),
        "evidence": json_loads(row["evidence_json"], {}),
        "last_logon_at": row["last_logon_at"] or "",
        "password_expires_at": row["password_expires_at"] or "",
        "account_expires_at": row["account_expires_at"] or "",
        "detected_at": row["detected_at"] or "",
        "last_synced_at": row["last_synced_at"] or "",
    }


def sync_log_to_dict(row: Mapping[Any, Any]) -> dict:
    return {
        "id": int(row["id"]),
        "sync_type": row["sync_type"] or "",
        "status": row["status"] or "",
        "started_at": row["started_at"] or "",
        "finished_at": row["finished_at"] or "",
        "account_count": int(row["account_count"] or 0),
        "group_count": int(row["group_count"] or 0),
        "risk_count": int(row["risk_count"] or 0),
        "error": row["error"] or "",
        "triggered_by": row["triggered_by"] or "",
    }


def encrypt_secret(value: Any) -> str:
    text_value = str(value or "")
    if not text_value:
        return ""
    return _secret_fernet().encrypt(text_value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: Any) -> str:
    text_value = str(value or "")
    if not text_value:
        return ""
    try:
        return _secret_fernet().decrypt(text_value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeEncodeError):
        return text_value


def _secret_fernet() -> Fernet:
    digest = hashlib.sha256(get_secret_key().encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def stable_guid(*parts: Any) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def json_dumps(value: Any) -> str:
    return json.dumps(_sanitize_json(value), ensure_ascii=False, separators=(",", ":"))


def _sanitize_json(value: Any) -> Any:
    if isinstance(value, str):
        return _strip_unsafe_chars(value)
    if isinstance(value, Mapping):
        return {_strip_unsafe_chars(str(key)): _sanitize_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_sanitize_json(item) for item in value]
    return value


def json_loads(value: Any, default: Any) -> Any:
    try:
        return json.loads(str(value or ""))
    except (TypeError, json.JSONDecodeError):
        return default


def _parse_dt(value: Any) -> datetime | None:
    text_value = _clean(value)
    if not text_value:
        return None
    try:
        parsed = datetime.fromisoformat(text_value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _bounded_int(value: Any, minimum: int, maximum: int, default: int) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(maximum, number))


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "是", "启用"}


def _clean(value: Any) -> str:
    return _strip_unsafe_chars(str(value or ""))


def _compact(value: Any, limit: int) -> str:
    text_value = " ".join(_strip_unsafe_chars(str(value or "")).split())
    return f"{text_value[:limit]}..." if len(text_value) > limit else text_value


def _strip_unsafe_chars(value: str) -> str:
    return "".join(ch for ch in value.replace("\x00", "") if ch >= " " or ch in "\t\n\r").strip()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
