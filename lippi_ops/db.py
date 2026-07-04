from __future__ import annotations

import os
import time
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool

from .auth import data_dir, hash_password, verify_password


VALID_ROLES = {"superadmin", "admin", "operator", "readonly"}
MANAGED_ROLES = {"admin", "readonly"}
SCHEMA_VERSION = "3.1.3"

_ENGINE: Engine | None = None
_ENGINE_URL = ""
_INITIALIZED_URL = ""
_INIT_LOCK = threading.Lock()


def database_url() -> str:
    configured = os.getenv("LIPPI_OPS_DB", "").strip()
    if configured:
        if configured.startswith("postgres://"):
            return "postgresql+psycopg2://" + configured[len("postgres://") :]
        if configured.startswith("postgresql://"):
            return "postgresql+psycopg2://" + configured[len("postgresql://") :]
        return configured
    return f"sqlite:///{data_dir() / 'lippi_ops.db'}"


def db_path() -> Path:
    configured = database_url()
    if configured.startswith("sqlite:///"):
        return Path(configured[len("sqlite:///") :])
    raise ValueError("LIPPI_OPS_DB is not a sqlite database")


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


def init_db() -> None:
    global _INITIALIZED_URL
    db = engine()
    url = database_url()
    if _INITIALIZED_URL == url:
        return
    with _INIT_LOCK:
        if _INITIALIZED_URL == url:
            return
        _init_db_once(db)
        _INITIALIZED_URL = url


def _init_db_once(db: Engine) -> None:
    with db.begin() as conn:
        if db.dialect.name == "sqlite":
            conn.execute(text("PRAGMA busy_timeout=5000"))
            conn.execute(text("PRAGMA foreign_keys=ON"))
            conn.execute(text("PRAGMA journal_mode=WAL"))
            conn.execute(text("PRAGMA synchronous=FULL"))

        if db.dialect.name == "postgresql":
            id_type = "SERIAL PRIMARY KEY"
            enabled_type = "BOOLEAN NOT NULL DEFAULT TRUE"
            enabled_default = True
        else:
            id_type = "INTEGER PRIMARY KEY AUTOINCREMENT"
            enabled_type = "INTEGER NOT NULL DEFAULT 1"
            enabled_default = 1

        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS users (
                    id {id_type},
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'readonly',
                    enabled {enabled_type},
                    created_at TEXT NOT NULL,
                    last_login_at TEXT,
                    last_login_ip TEXT DEFAULT ''
                )
                """
            )
        )
        existing = conn.execute(text("SELECT id FROM users WHERE username = :username"), {"username": "admin"}).mappings().first()
        if not existing:
            conn.execute(
                text(
                    """
                    INSERT INTO users (username, password_hash, role, enabled, created_at)
                    VALUES (:username, :password_hash, :role, :enabled, :created_at)
                    """
                ),
                {
                    "username": "admin",
                    "password_hash": hash_password("admin123"),
                    "role": "superadmin",
                    "enabled": enabled_default,
                    "created_at": _now(),
                },
            )
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id {id_type},
                    username TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT '',
                    module TEXT NOT NULL DEFAULT 'Ops',
                    action TEXT NOT NULL,
                    target TEXT NOT NULL DEFAULT '',
                    detail TEXT NOT NULL DEFAULT '',
                    ip TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at ON audit_logs(created_at)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_audit_logs_module ON audit_logs(module)"))
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS schema_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO schema_meta (key, value, updated_at)
                VALUES (:key, :value, :updated_at)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """
            ),
            {"key": "platform_schema", "value": SCHEMA_VERSION, "updated_at": _now()},
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS revoked_sessions (
                    jti TEXT PRIMARY KEY,
                    expires_at INTEGER NOT NULL,
                    revoked_at TEXT NOT NULL
                )
                """
            )
        )


def authenticate(username: str, password: str, client_ip: str = "") -> dict | None:
    init_db()
    with engine().begin() as conn:
        row = conn.execute(
            text("SELECT * FROM users WHERE username = :username AND enabled = :enabled"),
            {"username": username.strip(), "enabled": True if is_postgres() else 1},
        ).mappings().first()
        if not row or not verify_password(password, row["password_hash"]):
            return None
        login_at = _now()
        conn.execute(
            text("UPDATE users SET last_login_at = :last_login_at, last_login_ip = :last_login_ip WHERE id = :id"),
            {"last_login_at": login_at, "last_login_ip": str(client_ip or "")[:128], "id": row["id"]},
        )
        item = dict(row)
        item["last_login_at"] = login_at
        item["last_login_ip"] = str(client_ip or "")[:128]
        return user_to_dict(item)


def revoke_session(jti: str, expires_at: int | str) -> None:
    init_db()
    value = str(jti or "").strip()
    if not value:
        return
    try:
        exp = int(expires_at)
    except (TypeError, ValueError):
        exp = int(time.time())
    with engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO revoked_sessions (jti, expires_at, revoked_at)
                VALUES (:jti, :expires_at, :revoked_at)
                ON CONFLICT(jti) DO UPDATE SET expires_at = excluded.expires_at, revoked_at = excluded.revoked_at
                """
            ),
            {"jti": value, "expires_at": exp, "revoked_at": _now()},
        )


def is_session_revoked(jti: str) -> bool:
    init_db()
    value = str(jti or "").strip()
    if not value:
        return False
    now_ts = int(time.time())
    with engine().connect() as conn:
        row = conn.execute(
            text("SELECT jti FROM revoked_sessions WHERE jti = :jti AND expires_at >= :now"),
            {"jti": value, "now": now_ts},
        ).first()
        return row is not None


def get_user(username: str) -> dict | None:
    init_db()
    with engine().connect() as conn:
        row = conn.execute(
            text("SELECT * FROM users WHERE username = :username AND enabled = :enabled"),
            {"username": username, "enabled": True if is_postgres() else 1},
        ).mappings().first()
        return user_to_dict(row) if row else None


def list_users() -> list[dict]:
    init_db()
    with engine().connect() as conn:
        rows = conn.execute(text("SELECT * FROM users ORDER BY id ASC")).mappings().all()
        return [managed_user_to_dict(row) for row in rows]


def create_user(username: str, password: str, role: str = "readonly") -> dict:
    init_db()
    username = username.strip()
    if not username:
        raise ValueError("username is required")
    if not password:
        raise ValueError("password is required")
    role = validate_managed_role(role)
    with engine().begin() as conn:
        existing = conn.execute(text("SELECT id FROM users WHERE username = :username"), {"username": username}).mappings().first()
        if existing:
            raise ValueError("username already exists")
        if is_postgres():
            new_id = conn.execute(
                text(
                    """
                    INSERT INTO users (username, password_hash, role, enabled, created_at)
                    VALUES (:username, :password_hash, :role, TRUE, :created_at)
                    RETURNING id
                    """
                ),
                {"username": username, "password_hash": hash_password(password), "role": role, "created_at": _now()},
            ).scalar_one()
        else:
            result = conn.execute(
                text(
                    """
                    INSERT INTO users (username, password_hash, role, enabled, created_at)
                    VALUES (:username, :password_hash, :role, 1, :created_at)
                    """
                ),
                {"username": username, "password_hash": hash_password(password), "role": role, "created_at": _now()},
            )
            new_id = result.lastrowid
        row = conn.execute(text("SELECT * FROM users WHERE id = :id"), {"id": new_id}).mappings().first()
        return managed_user_to_dict(row)


def update_user(
    user_id: int,
    password: str | None = None,
    role: str | None = None,
    enabled: bool | None = None,
) -> dict:
    init_db()
    with engine().begin() as conn:
        row = conn.execute(text("SELECT * FROM users WHERE id = :id"), {"id": user_id}).mappings().first()
        if not row:
            raise LookupError("user not found")

        updates: list[str] = []
        values: dict[str, Any] = {"id": user_id}
        if password:
            updates.append("password_hash = :password_hash")
            values["password_hash"] = hash_password(password)
        if row["username"] == "admin":
            if enabled is False:
                raise ValueError("admin cannot be disabled")
            if role and str(role).strip().lower() not in {"admin", "superadmin"}:
                raise ValueError("admin role cannot be changed")
        else:
            if role:
                updates.append("role = :role")
                values["role"] = validate_managed_role(role)
            if enabled is not None:
                updates.append("enabled = :enabled")
                values["enabled"] = bool(enabled) if is_postgres() else (1 if enabled else 0)

        if updates:
            conn.execute(text(f"UPDATE users SET {', '.join(updates)} WHERE id = :id"), values)
        updated = conn.execute(text("SELECT * FROM users WHERE id = :id"), {"id": user_id}).mappings().first()
        return managed_user_to_dict(updated)


def delete_user(user_id: int, current_username: str = "") -> None:
    init_db()
    with engine().begin() as conn:
        row = conn.execute(text("SELECT * FROM users WHERE id = :id"), {"id": user_id}).mappings().first()
        if not row:
            raise LookupError("user not found")
        if row["username"] == "admin" or row["username"] == current_username:
            raise ValueError("cannot delete this user")
        conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})


def log_audit(
    username: str,
    role: str,
    action: str,
    module: str = "Ops",
    target: str = "",
    detail: str = "",
    ip: str = "",
) -> None:
    init_db()
    with engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO audit_logs (username, role, module, action, target, detail, ip, created_at)
                VALUES (:username, :role, :module, :action, :target, :detail, :ip, :created_at)
                """
            ),
            {
                "username": str(username or "-")[:128],
                "role": str(role or "-")[:64],
                "module": str(module or "Ops")[:64],
                "action": str(action or "操作")[:128],
                "target": str(target or "")[:255],
                "detail": str(detail or "")[:1000],
                "ip": str(ip or "")[:128],
                "created_at": _now(),
            },
        )


def list_audit_logs(limit: int = 200, module: str = "", keyword: str = "") -> list[dict]:
    init_db()
    limit = min(max(int(limit or 200), 1), 1000)
    filters = []
    values: dict[str, Any] = {"limit": limit}
    if module:
        filters.append("module = :module")
        values["module"] = module
    if keyword:
        filters.append("(username LIKE :keyword OR action LIKE :keyword OR target LIKE :keyword OR detail LIKE :keyword OR ip LIKE :keyword)")
        values["keyword"] = f"%{keyword}%"
    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    with engine().connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT * FROM audit_logs
                {where}
                ORDER BY id DESC
                LIMIT :limit
                """
            ),
            values,
        ).mappings().all()
        return [audit_log_to_dict(row) for row in rows]


def user_to_dict(row: Mapping[str, Any]) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"] if row["role"] in VALID_ROLES else "readonly",
        "enabled": bool(row["enabled"]),
        "created_at": row["created_at"],
        "last_login_at": row["last_login_at"] or "",
        "last_login_ip": row["last_login_ip"] or "",
    }


def managed_user_to_dict(row: Mapping[str, Any]) -> dict:
    item = user_to_dict(row)
    item["protected"] = item["username"] == "admin"
    if item["role"] in {"superadmin", "operator"}:
        item["role"] = "admin" if item["role"] == "superadmin" else "readonly"
    if item["role"] not in MANAGED_ROLES:
        item["role"] = "readonly"
    return item


def audit_log_to_dict(row: Mapping[str, Any]) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "module": row["module"],
        "action": row["action"],
        "target": row["target"],
        "detail": row["detail"],
        "ip": row["ip"],
        "created_at": row["created_at"],
    }


def validate_managed_role(role: str) -> str:
    value = str(role or "readonly").strip().lower()
    if value not in MANAGED_ROLES:
        raise ValueError("role must be admin or readonly")
    return value


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
