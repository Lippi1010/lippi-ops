from __future__ import annotations

import base64
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from threading import RLock
from typing import Any, Iterable, Mapping

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool

from lippi_ops.auth import get_secret_key


ASSET_TYPES = {"physical", "host", "storage", "vm", "nas"}
PHYSICAL_COST_TYPES = {"physical", "host", "storage"}
ASSET_TYPE_LABELS = {
    "physical": "物理机",
    "host": "宿主机",
    "storage": "存储",
    "vm": "虚拟机",
    "nas": "NAS",
}
TYPE_ALIASES = {
    "物理机": "physical",
    "物理服务器": "physical",
    "physical_server": "physical",
    "server": "physical",
    "宿主机": "host",
    "主机": "host",
    "esxi": "host",
    "esxi_host": "host",
    "存储": "storage",
    "存储设备": "storage",
    "虚拟机": "vm",
    "virtual_machine": "vm",
    "nas": "nas",
    "NAS": "nas",
}
DEFAULT_CATEGORIES = {
    "asset_groups": ["物理机", "宿主机", "存储", "虚拟机", "NAS"],
    "departments": ["公共"],
    "locations": ["机房A", "机房B", "办公室"],
}
CATEGORY_LABELS = {
    "asset_groups": "资产分组",
    "departments": "部门",
    "locations": "位置",
}
SHARED_VM_DEPARTMENT = "公共"
LEGACY_SHARED_VM_DEPARTMENT = "CSM" + SHARED_VM_DEPARTMENT

_ENGINE: Engine | None = None
_ENGINE_URL = ""
_INIT_LOCK = RLock()
_INITIALIZED_URLS: set[str] = set()

EMPTY_SERIAL_VALUES = {"", "-", "none", "null", "unknown", "n/a", "na", "无"}
SERIAL_OS_MARKERS = ("esxi", "vmware", "kernel", "linux", "windows server", "build-", "build ", "update ", " patch ")
SERIAL_MODEL_MARKERS = ("poweredge", "vxrail", "powervault", "powerstore", "dell emc", "dell storage", "precision rack")


def cmdb_data_dir() -> Path:
    configured = os.getenv("LIPPI_OPS_CMDB_DATA_DIR", "").strip()
    if configured:
        root = Path(configured)
    else:
        core_dir = Path(os.getenv("LIPPI_OPS_DATA_DIR", Path(__file__).resolve().parents[3] / "data" / "core"))
        root = core_dir.parent / "cmdb"
    root.mkdir(parents=True, exist_ok=True)
    return root


def database_url() -> str:
    configured = os.getenv("LIPPI_OPS_CMDB_DB", "").strip()
    if configured:
        if configured.startswith("postgres://"):
            return "postgresql+psycopg2://" + configured[len("postgres://") :]
        if configured.startswith("postgresql://"):
            return "postgresql+psycopg2://" + configured[len("postgresql://") :]
        return configured
    return f"sqlite:///{cmdb_data_dir() / 'lippi-cmdb.db'}"


def db_path() -> Path:
    configured = database_url()
    if configured.startswith("sqlite:///"):
        return Path(configured[len("sqlite:///") :])
    raise ValueError("LIPPI_OPS_CMDB_DB is not a sqlite database")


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


def table_exists(conn, table_name: str) -> bool:
    if conn.dialect.name == "postgresql":
        return bool(
            conn.execute(
                text(
                    """
                    SELECT 1
                    FROM information_schema.tables
                    WHERE table_schema = current_schema()
                      AND table_name = :table_name
                    """
                ),
                {"table_name": table_name},
            ).scalar()
        )
    return bool(
        conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = :table_name"),
            {"table_name": table_name},
        ).scalar()
    )


def _sql_identifier(value: str) -> str:
    if not value or not all(ch.isalnum() or ch == "_" for ch in value):
        raise ValueError("invalid sql identifier")
    return value


def column_exists(conn, table_name: str, column_name: str) -> bool:
    return column_name in column_names(conn, table_name)


def column_names(conn, table_name: str) -> set[str]:
    table_name = _sql_identifier(table_name)
    if not table_exists(conn, table_name):
        return set()
    if conn.dialect.name == "postgresql":
        rows = conn.execute(
            text(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = :table_name
                """
            ),
            {"table_name": table_name},
        ).mappings().all()
        return {str(row["column_name"]) for row in rows}
    rows = conn.execute(text(f"PRAGMA table_info({table_name})")).mappings().all()
    return {str(row["name"]) for row in rows}


def ensure_column(conn, table_name: str, column_name: str, definition: str) -> None:
    table_name = _sql_identifier(table_name)
    column_name = _sql_identifier(column_name)
    if not table_exists(conn, table_name) or column_exists(conn, table_name, column_name):
        return
    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}"))


def ensure_columns(conn, table_name: str, columns: Iterable[tuple[str, str]]) -> None:
    table_name = _sql_identifier(table_name)
    existing = column_names(conn, table_name)
    if not existing:
        return
    for column_name, definition in columns:
        column_name = _sql_identifier(column_name)
        if column_name in existing:
            continue
        conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}"))
        existing.add(column_name)


def _secret_fernet() -> Fernet:
    digest = hashlib.sha256(get_secret_key().encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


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


def init_cmdb_db(force: bool = False) -> None:
    url = database_url()
    if not force and url in _INITIALIZED_URLS:
        return
    with _INIT_LOCK:
        if not force and url in _INITIALIZED_URLS:
            return
        db = engine()
        with db.begin() as conn:
            _init_cmdb_schema(conn, db)
        _INITIALIZED_URLS.add(url)


def _init_cmdb_schema(conn, db) -> None:
        if db.dialect.name == "sqlite":
            conn.execute(text("PRAGMA busy_timeout=5000"))
            conn.execute(text("PRAGMA foreign_keys=ON"))

        id_type = "SERIAL PRIMARY KEY" if db.dialect.name == "postgresql" else "INTEGER PRIMARY KEY AUTOINCREMENT"

        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS cmdb_categories (
                    id {id_type},
                    category_type TEXT NOT NULL,
                    name TEXT NOT NULL,
                    sort_order INTEGER NOT NULL DEFAULT 100,
                    is_builtin INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(category_type, name)
                )
                """
            )
        )
        ensure_columns(
            conn,
            "cmdb_categories",
            (
                ("category_type", "TEXT NOT NULL DEFAULT ''"),
                ("name", "TEXT NOT NULL DEFAULT ''"),
                ("sort_order", "INTEGER NOT NULL DEFAULT 100"),
                ("is_builtin", "INTEGER NOT NULL DEFAULT 0"),
                ("created_at", "TEXT NOT NULL DEFAULT ''"),
                ("updated_at", "TEXT NOT NULL DEFAULT ''"),
            ),
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_categories_type ON cmdb_categories(category_type, sort_order, name)"))
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS cmdb_clusters (
                    id {id_type},
                    name TEXT NOT NULL UNIQUE,
                    department TEXT NOT NULL DEFAULT '',
                    has_vsan INTEGER NOT NULL DEFAULT 0,
                    cpu_weight REAL NOT NULL DEFAULT 40,
                    memory_weight REAL NOT NULL DEFAULT 60,
                    vsan_weight REAL NOT NULL DEFAULT 0,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
        )
        ensure_columns(
            conn,
            "cmdb_clusters",
            (
                ("name", "TEXT NOT NULL DEFAULT ''"),
                ("department", "TEXT NOT NULL DEFAULT ''"),
                ("has_vsan", "INTEGER NOT NULL DEFAULT 0"),
                ("cpu_weight", "REAL NOT NULL DEFAULT 40"),
                ("memory_weight", "REAL NOT NULL DEFAULT 60"),
                ("vsan_weight", "REAL NOT NULL DEFAULT 0"),
                ("notes", "TEXT NOT NULL DEFAULT ''"),
                ("created_at", "TEXT NOT NULL DEFAULT ''"),
                ("updated_at", "TEXT NOT NULL DEFAULT ''"),
            ),
        )
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS cmdb_assets (
                    id {id_type},
                    asset_type TEXT NOT NULL,
                    asset_code TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL,
                    department TEXT NOT NULL DEFAULT '',
                    owner TEXT NOT NULL DEFAULT '',
                    business_system TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    serial_number TEXT NOT NULL DEFAULT '',
                    management_ip TEXT NOT NULL DEFAULT '',
                    location TEXT NOT NULL DEFAULT '',
                    cluster_name TEXT NOT NULL DEFAULT '',
                    storage_asset_id INTEGER,
                    storage_backend TEXT NOT NULL DEFAULT 'storage',
                    datastore_name TEXT NOT NULL DEFAULT '',
                    vcenter_name TEXT NOT NULL DEFAULT '',
                    vcpu REAL NOT NULL DEFAULT 0,
                    memory_gb REAL NOT NULL DEFAULT 0,
                    disk_gb REAL NOT NULL DEFAULT 0,
                    allocated_gb REAL NOT NULL DEFAULT 0,
                    nas_path TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    source_system TEXT NOT NULL DEFAULT '',
                    source_ref TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
        )
        ensure_columns(
            conn,
            "cmdb_assets",
            (
                ("asset_type", "TEXT NOT NULL DEFAULT 'physical'"),
                ("asset_code", "TEXT NOT NULL DEFAULT ''"),
                ("name", "TEXT NOT NULL DEFAULT ''"),
                ("department", "TEXT NOT NULL DEFAULT ''"),
                ("owner", "TEXT NOT NULL DEFAULT ''"),
                ("business_system", "TEXT NOT NULL DEFAULT ''"),
                ("model", "TEXT NOT NULL DEFAULT ''"),
                ("serial_number", "TEXT NOT NULL DEFAULT ''"),
                ("management_ip", "TEXT NOT NULL DEFAULT ''"),
                ("location", "TEXT NOT NULL DEFAULT ''"),
                ("cluster_name", "TEXT NOT NULL DEFAULT ''"),
                ("storage_asset_id", "INTEGER"),
                ("storage_backend", "TEXT NOT NULL DEFAULT 'storage'"),
                ("datastore_name", "TEXT NOT NULL DEFAULT ''"),
                ("vcenter_name", "TEXT NOT NULL DEFAULT ''"),
                ("vcpu", "REAL NOT NULL DEFAULT 0"),
                ("memory_gb", "REAL NOT NULL DEFAULT 0"),
                ("disk_gb", "REAL NOT NULL DEFAULT 0"),
                ("allocated_gb", "REAL NOT NULL DEFAULT 0"),
                ("nas_path", "TEXT NOT NULL DEFAULT ''"),
                ("notes", "TEXT NOT NULL DEFAULT ''"),
                ("source_system", "TEXT NOT NULL DEFAULT ''"),
                ("source_ref", "TEXT NOT NULL DEFAULT ''"),
                ("created_at", "TEXT NOT NULL DEFAULT ''"),
                ("updated_at", "TEXT NOT NULL DEFAULT ''"),
            ),
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_assets_type ON cmdb_assets(asset_type)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_assets_name ON cmdb_assets(name)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_assets_department ON cmdb_assets(department)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_assets_cluster ON cmdb_assets(cluster_name)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_assets_serial ON cmdb_assets(serial_number)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_assets_management_ip ON cmdb_assets(management_ip)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_assets_storage ON cmdb_assets(storage_asset_id, storage_backend)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_assets_source ON cmdb_assets(source_system, source_ref)"))
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS cmdb_datastores (
                    id {id_type},
                    name TEXT NOT NULL,
                    storage_asset_id INTEGER,
                    storage_backend TEXT NOT NULL DEFAULT 'storage',
                    cluster_name TEXT NOT NULL DEFAULT '',
                    vcenter_name TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(name, vcenter_name)
                )
                """
            )
        )
        ensure_columns(
            conn,
            "cmdb_datastores",
            (
                ("name", "TEXT NOT NULL DEFAULT ''"),
                ("storage_asset_id", "INTEGER"),
                ("storage_backend", "TEXT NOT NULL DEFAULT 'storage'"),
                ("cluster_name", "TEXT NOT NULL DEFAULT ''"),
                ("vcenter_name", "TEXT NOT NULL DEFAULT ''"),
                ("notes", "TEXT NOT NULL DEFAULT ''"),
                ("created_at", "TEXT NOT NULL DEFAULT ''"),
                ("updated_at", "TEXT NOT NULL DEFAULT ''"),
            ),
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_datastores_name ON cmdb_datastores(name)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_datastores_lookup ON cmdb_datastores(name, vcenter_name)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_datastores_storage ON cmdb_datastores(storage_asset_id)"))
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS cmdb_vm_disks (
                    id {id_type},
                    asset_id INTEGER NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    capacity_gb REAL NOT NULL DEFAULT 0,
                    backend_type TEXT NOT NULL DEFAULT 'storage',
                    storage_asset_id INTEGER,
                    cluster_name TEXT NOT NULL DEFAULT '',
                    datastore_name TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
        )
        ensure_columns(
            conn,
            "cmdb_vm_disks",
            (
                ("asset_id", "INTEGER NOT NULL DEFAULT 0"),
                ("label", "TEXT NOT NULL DEFAULT ''"),
                ("capacity_gb", "REAL NOT NULL DEFAULT 0"),
                ("backend_type", "TEXT NOT NULL DEFAULT 'storage'"),
                ("storage_asset_id", "INTEGER"),
                ("cluster_name", "TEXT NOT NULL DEFAULT ''"),
                ("datastore_name", "TEXT NOT NULL DEFAULT ''"),
                ("created_at", "TEXT NOT NULL DEFAULT ''"),
                ("updated_at", "TEXT NOT NULL DEFAULT ''"),
            ),
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vm_disks_asset ON cmdb_vm_disks(asset_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vm_disks_storage ON cmdb_vm_disks(storage_asset_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vm_disks_datastore ON cmdb_vm_disks(datastore_name)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vm_disks_backend_cluster ON cmdb_vm_disks(backend_type, cluster_name)"))
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS cmdb_vm_cost_shares (
                    id {id_type},
                    asset_id INTEGER NOT NULL,
                    department TEXT NOT NULL,
                    ratio_percent REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(asset_id, department)
                )
                """
            )
        )
        ensure_columns(
            conn,
            "cmdb_vm_cost_shares",
            (
                ("asset_id", "INTEGER NOT NULL DEFAULT 0"),
                ("department", "TEXT NOT NULL DEFAULT ''"),
                ("ratio_percent", "REAL NOT NULL DEFAULT 0"),
                ("created_at", "TEXT NOT NULL DEFAULT ''"),
                ("updated_at", "TEXT NOT NULL DEFAULT ''"),
            ),
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vm_cost_shares_asset ON cmdb_vm_cost_shares(asset_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vm_cost_shares_department ON cmdb_vm_cost_shares(department)"))
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS cmdb_vcenters (
                    id {id_type},
                    name TEXT NOT NULL,
                    host TEXT NOT NULL,
                    username TEXT NOT NULL DEFAULT '',
                    password_secret TEXT NOT NULL DEFAULT '',
                    verify_ssl INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    clusters_json TEXT NOT NULL DEFAULT '[]',
                    last_scan_at TEXT NOT NULL DEFAULT '',
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
        )
        ensure_columns(
            conn,
            "cmdb_vcenters",
            (
                ("name", "TEXT NOT NULL DEFAULT ''"),
                ("host", "TEXT NOT NULL DEFAULT ''"),
                ("username", "TEXT NOT NULL DEFAULT ''"),
                ("password_secret", "TEXT NOT NULL DEFAULT ''"),
                ("verify_ssl", "INTEGER NOT NULL DEFAULT 0"),
                ("enabled", "INTEGER NOT NULL DEFAULT 1"),
                ("clusters_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("last_scan_at", "TEXT NOT NULL DEFAULT ''"),
                ("last_error", "TEXT NOT NULL DEFAULT ''"),
                ("created_at", "TEXT NOT NULL DEFAULT ''"),
                ("updated_at", "TEXT NOT NULL DEFAULT ''"),
            ),
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vcenters_host ON cmdb_vcenters(host)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vcenters_enabled ON cmdb_vcenters(enabled)"))
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS cmdb_vm_candidates (
                    id {id_type},
                    source_ref TEXT NOT NULL UNIQUE,
                    vcenter_id INTEGER,
                    vcenter_name TEXT NOT NULL DEFAULT '',
                    vcenter_host TEXT NOT NULL DEFAULT '',
                    vm_name TEXT NOT NULL DEFAULT '',
                    instance_uuid TEXT NOT NULL DEFAULT '',
                    bios_uuid TEXT NOT NULL DEFAULT '',
                    management_ip TEXT NOT NULL DEFAULT '',
                    cluster_name TEXT NOT NULL DEFAULT '',
                    host_name TEXT NOT NULL DEFAULT '',
                    datastore_name TEXT NOT NULL DEFAULT '',
                    datastore_names TEXT NOT NULL DEFAULT '',
                    guest_os TEXT NOT NULL DEFAULT '',
                    power_state TEXT NOT NULL DEFAULT '',
                    vcpu REAL NOT NULL DEFAULT 0,
                    memory_gb REAL NOT NULL DEFAULT 0,
                    disk_gb REAL NOT NULL DEFAULT 0,
                    disks_json TEXT NOT NULL DEFAULT '[]',
                    raw_json TEXT NOT NULL DEFAULT '{{}}',
                    import_status TEXT NOT NULL DEFAULT 'pending',
                    imported_asset_id INTEGER,
                    last_seen_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
        )
        ensure_columns(
            conn,
            "cmdb_vm_candidates",
            (
                ("source_ref", "TEXT NOT NULL DEFAULT ''"),
                ("vcenter_id", "INTEGER"),
                ("vcenter_name", "TEXT NOT NULL DEFAULT ''"),
                ("vcenter_host", "TEXT NOT NULL DEFAULT ''"),
                ("vm_name", "TEXT NOT NULL DEFAULT ''"),
                ("instance_uuid", "TEXT NOT NULL DEFAULT ''"),
                ("bios_uuid", "TEXT NOT NULL DEFAULT ''"),
                ("management_ip", "TEXT NOT NULL DEFAULT ''"),
                ("cluster_name", "TEXT NOT NULL DEFAULT ''"),
                ("host_name", "TEXT NOT NULL DEFAULT ''"),
                ("datastore_name", "TEXT NOT NULL DEFAULT ''"),
                ("datastore_names", "TEXT NOT NULL DEFAULT ''"),
                ("guest_os", "TEXT NOT NULL DEFAULT ''"),
                ("power_state", "TEXT NOT NULL DEFAULT ''"),
                ("vcpu", "REAL NOT NULL DEFAULT 0"),
                ("memory_gb", "REAL NOT NULL DEFAULT 0"),
                ("disk_gb", "REAL NOT NULL DEFAULT 0"),
                ("disks_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("raw_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("import_status", "TEXT NOT NULL DEFAULT 'pending'"),
                ("imported_asset_id", "INTEGER"),
                ("last_seen_at", "TEXT NOT NULL DEFAULT ''"),
                ("created_at", "TEXT NOT NULL DEFAULT ''"),
                ("updated_at", "TEXT NOT NULL DEFAULT ''"),
            ),
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vm_candidates_name ON cmdb_vm_candidates(vm_name)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vm_candidates_cluster ON cmdb_vm_candidates(cluster_name)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vm_candidates_status ON cmdb_vm_candidates(import_status)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_vm_candidates_vcenter ON cmdb_vm_candidates(vcenter_id, vcenter_name)"))
        if db.dialect.name == "postgresql":
            conn.execute(
                text(
                    """
                    DELETE FROM cmdb_vm_candidates a
                    USING cmdb_vm_candidates b
                    WHERE a.source_ref = b.source_ref AND a.id < b.id
                    """
                )
            )
        else:
            conn.execute(
                text(
                    """
                    DELETE FROM cmdb_vm_candidates
                    WHERE id NOT IN (
                        SELECT MAX(id)
                        FROM cmdb_vm_candidates
                        GROUP BY source_ref
                    )
                    """
                )
            )
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_cmdb_vm_candidates_source_ref ON cmdb_vm_candidates(source_ref)"))
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS cmdb_maintenance_costs (
                    id {id_type},
                    asset_id INTEGER NOT NULL,
                    year INTEGER NOT NULL,
                    annual_cost REAL NOT NULL DEFAULT 0,
                    vendor TEXT NOT NULL DEFAULT '',
                    start_date TEXT NOT NULL DEFAULT '',
                    end_date TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(asset_id, year)
                )
                """
            )
        )
        ensure_columns(
            conn,
            "cmdb_maintenance_costs",
            (
                ("asset_id", "INTEGER NOT NULL DEFAULT 0"),
                ("year", "INTEGER NOT NULL DEFAULT 0"),
                ("annual_cost", "REAL NOT NULL DEFAULT 0"),
                ("vendor", "TEXT NOT NULL DEFAULT ''"),
                ("start_date", "TEXT NOT NULL DEFAULT ''"),
                ("end_date", "TEXT NOT NULL DEFAULT ''"),
                ("note", "TEXT NOT NULL DEFAULT ''"),
                ("created_at", "TEXT NOT NULL DEFAULT ''"),
                ("updated_at", "TEXT NOT NULL DEFAULT ''"),
            ),
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_cmdb_maintenance_year ON cmdb_maintenance_costs(year)"))
        clear_invalid_asset_serials(conn)
        seed_default_categories(conn)


def list_categories(category_type: str = "") -> list[dict]:
    init_cmdb_db()
    with engine().connect() as conn:
        return list_categories_in_conn(conn, category_type)


def list_categories_in_conn(conn, category_type: str = "") -> list[dict]:
    values: dict[str, Any] = {}
    where = ""
    if category_type:
        if category_type not in CATEGORY_LABELS:
            raise ValueError("invalid category_type")
        where = "WHERE category_type = :category_type"
        values["category_type"] = category_type
    rows = conn.execute(
        text(
            f"""
            SELECT *
            FROM cmdb_categories
            {where}
            ORDER BY category_type, sort_order ASC, name ASC
            """
        ),
        values,
    ).mappings().all()
    return [category_to_dict(row) for row in rows]


def grouped_categories() -> dict[str, list[dict]]:
    init_cmdb_db()
    with engine().connect() as conn:
        rows = list_categories_in_conn(conn)
    grouped = {key: [] for key in CATEGORY_LABELS}
    for row in rows:
        if row["category_type"] in CATEGORY_LABELS:
            grouped[row["category_type"]].append(row)
    return grouped


def category_names(category_type: str) -> list[str]:
    return [item["name"] for item in list_categories(category_type)]


def save_category(payload: Mapping[str, Any]) -> dict:
    init_cmdb_db()
    category_type = _clean(payload.get("category_type"))
    if category_type not in CATEGORY_LABELS:
        raise ValueError("invalid category_type")
    name = _clean(payload.get("name"))
    if not name:
        raise ValueError("category name is required")
    values = {
        "category_type": category_type,
        "name": name,
        "sort_order": 100,
        "is_builtin": 1 if _bool(payload.get("is_builtin")) else 0,
        "now": _now(),
    }
    category_id = _optional_int(payload.get("id"))
    with engine().begin() as conn:
        dedupe_categories_in_conn(conn, category_type)
        if category_id:
            existing = conn.execute(text("SELECT * FROM cmdb_categories WHERE id = :id"), {"id": category_id}).mappings().first()
            if not existing:
                raise LookupError("category not found")
            if is_protected_category(existing):
                raise ValueError(f"{SHARED_VM_DEPARTMENT}是内置部门，不能修改")
            if category_type == "departments" and is_shared_vm_department(name):
                raise ValueError(f"{SHARED_VM_DEPARTMENT}是内置部门，不能修改")
            if find_category_duplicate(conn, category_type, name, category_id):
                raise ValueError("category name already exists")
            values["sort_order"] = _int(existing["sort_order"], 100)
            conn.execute(
                text(
                    """
                    UPDATE cmdb_categories
                    SET name = :name, sort_order = :sort_order, updated_at = :now
                    WHERE id = :id
                    """
                ),
                {**values, "id": category_id},
            )
            item_id = category_id
        else:
            if category_type == "departments" and is_shared_vm_department(name):
                raise ValueError(f"{SHARED_VM_DEPARTMENT}是内置部门，不能修改")
            if find_category_duplicate(conn, category_type, name, None):
                raise ValueError("category name already exists")
            values["sort_order"] = next_category_sort_order(conn, category_type)
            item_id = _insert_row(
                conn,
                """
                INSERT INTO cmdb_categories
                    (category_type, name, sort_order, is_builtin, created_at, updated_at)
                VALUES
                    (:category_type, :name, :sort_order, :is_builtin, :now, :now)
                """,
                values,
            )
        saved = conn.execute(text("SELECT * FROM cmdb_categories WHERE id = :id"), {"id": item_id}).mappings().first()
        return category_to_dict(saved)


def delete_category(category_id: int) -> None:
    init_cmdb_db()
    with engine().begin() as conn:
        row = conn.execute(text("SELECT * FROM cmdb_categories WHERE id = :id"), {"id": int(category_id)}).mappings().first()
        if not row:
            raise LookupError("category not found")
        if is_protected_category(row):
            raise ValueError(f"{SHARED_VM_DEPARTMENT}是内置部门，不能删除")
        conn.execute(text("DELETE FROM cmdb_categories WHERE id = :id"), {"id": int(category_id)})


def delete_categories(category_ids: Iterable[int]) -> int:
    init_cmdb_db()
    ids: list[int] = []
    for item in category_ids:
        try:
            parsed = int(item or 0)
        except (TypeError, ValueError):
            continue
        if parsed:
            ids.append(parsed)
    if not ids:
        return 0
    deleted = 0
    with engine().begin() as conn:
        rows = [
            row
            for category_id in ids
            if (
                row := conn.execute(
                    text("SELECT * FROM cmdb_categories WHERE id = :id"),
                    {"id": category_id},
                ).mappings().first()
            )
        ]
        protected = [row["name"] for row in rows if is_protected_category(row)]
        if protected:
            raise ValueError(f"{SHARED_VM_DEPARTMENT}是内置部门，不能删除")
        for row in rows:
            conn.execute(text("DELETE FROM cmdb_categories WHERE id = :id"), {"id": row["id"]})
            deleted += 1
    return deleted


def find_category_duplicate(conn, category_type: str, name: str, current_id: int | None = None) -> Mapping[str, Any] | None:
    target_key = category_unique_key(name)
    rows = conn.execute(
        text("SELECT id, name FROM cmdb_categories WHERE category_type = :category_type"),
        {"category_type": category_type},
    ).mappings().all()
    for row in rows:
        if current_id and int(row["id"]) == int(current_id):
            continue
        if category_unique_key(row["name"]) == target_key:
            return row
    return None


def next_category_sort_order(conn, category_type: str) -> int:
    value = conn.execute(
        text("SELECT COALESCE(MAX(sort_order), 0) FROM cmdb_categories WHERE category_type = :category_type"),
        {"category_type": category_type},
    ).scalar()
    return _int(value, 0) + 10


def category_unique_key(value: Any) -> str:
    return " ".join(_clean(value).split()).casefold()


def dedupe_categories_in_conn(conn, category_type: str = "") -> None:
    if not table_exists(conn, "cmdb_categories"):
        return
    values: dict[str, Any] = {}
    where = ""
    if category_type:
        where = "WHERE category_type = :category_type"
        values["category_type"] = category_type
    rows = conn.execute(
        text(
            f"""
            SELECT *
            FROM cmdb_categories
            {where}
            ORDER BY category_type ASC, is_builtin DESC, sort_order ASC, id ASC
            """
        ),
        values,
    ).mappings().all()
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (_clean(row["category_type"]), category_unique_key(row["name"]))
        if not key[1]:
            conn.execute(text("DELETE FROM cmdb_categories WHERE id = :id"), {"id": row["id"]})
            continue
        if key in seen:
            conn.execute(text("DELETE FROM cmdb_categories WHERE id = :id"), {"id": row["id"]})
            continue
        seen.add(key)


def list_clusters() -> list[dict]:
    init_cmdb_db()
    with engine().connect() as conn:
        rows = conn.execute(text("SELECT * FROM cmdb_clusters ORDER BY name ASC")).mappings().all()
        clusters = [cluster_to_dict(row) for row in rows]
        host_rows = conn.execute(
            text("SELECT id, name, cluster_name FROM cmdb_assets WHERE asset_type = 'host' ORDER BY name ASC")
        ).mappings().all()
        hosts_by_cluster: dict[str, list[dict]] = defaultdict(list)
        for host in host_rows:
            hosts_by_cluster[host["cluster_name"] or ""].append({"id": int(host["id"]), "name": host["name"] or ""})
        for cluster in clusters:
            hosts = hosts_by_cluster.get(cluster["name"], [])
            cluster["host_asset_ids"] = [item["id"] for item in hosts]
            cluster["hosts"] = hosts
            cluster["host_count"] = len(hosts)
        return clusters


def save_cluster(payload: Mapping[str, Any]) -> dict:
    init_cmdb_db()
    name = _clean(payload.get("name"))
    if not name:
        raise ValueError("cluster name is required")
    has_vsan = 1 if _bool(payload.get("has_vsan")) else 0
    cpu_weight = _float(payload.get("cpu_weight"), 30 if has_vsan else 40)
    memory_weight = _float(payload.get("memory_weight"), 40 if has_vsan else 60)
    vsan_weight = _float(payload.get("vsan_weight"), 30 if has_vsan else 0)
    if not has_vsan:
        vsan_weight = 0
    if cpu_weight + memory_weight + vsan_weight <= 0:
        raise ValueError("CPU、内存和 vSAN 占比不能同时为 0")
    values = {
        "name": name,
        "department": "",
        "has_vsan": has_vsan,
        "cpu_weight": cpu_weight,
        "memory_weight": memory_weight,
        "vsan_weight": vsan_weight,
        "notes": "",
        "now": _now(),
    }
    cluster_id = _optional_int(payload.get("id"))
    with engine().begin() as conn:
        row = None
        if cluster_id:
            row = conn.execute(text("SELECT id, name FROM cmdb_clusters WHERE id = :id"), {"id": cluster_id}).mappings().first()
            if not row:
                raise LookupError("cluster not found")
            duplicate = conn.execute(
                text("SELECT id FROM cmdb_clusters WHERE name = :name AND id != :id"),
                {"name": name, "id": cluster_id},
            ).mappings().first()
            if duplicate:
                raise ValueError("cluster name already exists")
        if not row:
            row = conn.execute(text("SELECT id FROM cmdb_clusters WHERE name = :name"), {"name": name}).mappings().first()
        if row:
            old_name = row.get("name") if hasattr(row, "get") else ""
            conn.execute(
                text(
                    """
                    UPDATE cmdb_clusters
                    SET name = :name, department = :department, has_vsan = :has_vsan, cpu_weight = :cpu_weight,
                        memory_weight = :memory_weight, vsan_weight = :vsan_weight,
                        notes = :notes, updated_at = :now
                    WHERE id = :id
                    """
                ),
                {**values, "id": row["id"]},
            )
            item_id = row["id"]
            if old_name and old_name != name:
                rename_cluster_references(conn, old_name, name)
        else:
            item_id = _insert_row(
                conn,
                """
                INSERT INTO cmdb_clusters
                    (name, department, has_vsan, cpu_weight, memory_weight, vsan_weight, notes, created_at, updated_at)
                VALUES
                    (:name, :department, :has_vsan, :cpu_weight, :memory_weight, :vsan_weight, :notes, :now, :now)
                """,
                values,
            )
        if "host_asset_ids" in payload:
            sync_cluster_hosts(conn, name, payload.get("host_asset_ids") or [])
        saved = conn.execute(text("SELECT * FROM cmdb_clusters WHERE id = :id"), {"id": item_id}).mappings().first()
        item = cluster_to_dict(saved)
        hosts = conn.execute(
            text("SELECT id, name FROM cmdb_assets WHERE asset_type = 'host' AND cluster_name = :name ORDER BY name ASC"),
            {"name": name},
        ).mappings().all()
        item["hosts"] = [{"id": int(row["id"]), "name": row["name"] or ""} for row in hosts]
        item["host_asset_ids"] = [row["id"] for row in item["hosts"]]
        item["host_count"] = len(item["hosts"])
        return item


def sync_cluster_hosts(conn, cluster_name: str, host_asset_ids: Iterable[Any]) -> None:
    ids = sorted({_int(item, 0) for item in host_asset_ids if _int(item, 0) > 0})
    conn.execute(
        text("UPDATE cmdb_assets SET cluster_name = '', updated_at = :now WHERE asset_type = 'host' AND cluster_name = :cluster_name"),
        {"cluster_name": cluster_name, "now": _now()},
    )
    if not ids:
        return
    placeholders = ", ".join(f":id{i}" for i, _ in enumerate(ids))
    values = {f"id{i}": asset_id for i, asset_id in enumerate(ids)}
    conn.execute(
        text(f"UPDATE cmdb_assets SET cluster_name = :cluster_name, updated_at = :now WHERE asset_type = 'host' AND id IN ({placeholders})"),
        {**values, "cluster_name": cluster_name, "now": _now()},
    )


def delete_cluster(cluster_id: int) -> None:
    init_cmdb_db()
    with engine().begin() as conn:
        row = conn.execute(text("SELECT * FROM cmdb_clusters WHERE id = :id"), {"id": int(cluster_id)}).mappings().first()
        if not row:
            raise LookupError("cluster not found")
        conn.execute(
            text("UPDATE cmdb_assets SET cluster_name = '', updated_at = :now WHERE cluster_name = :name"),
            {"name": row["name"], "now": _now()},
        )
        conn.execute(
            text("UPDATE cmdb_datastores SET cluster_name = '', updated_at = :now WHERE cluster_name = :name"),
            {"name": row["name"], "now": _now()},
        )
        conn.execute(
            text("UPDATE cmdb_vm_disks SET cluster_name = '', updated_at = :now WHERE cluster_name = :name"),
            {"name": row["name"], "now": _now()},
        )
        conn.execute(
            text("UPDATE cmdb_vm_candidates SET cluster_name = '', updated_at = :now WHERE cluster_name = :name"),
            {"name": row["name"], "now": _now()},
        )
        conn.execute(text("DELETE FROM cmdb_clusters WHERE id = :id"), {"id": int(cluster_id)})


def rename_cluster_references(conn, old_name: str, new_name: str) -> None:
    now = _now()
    values = {"new_name": new_name, "old_name": old_name, "now": now}
    for table_name in ("cmdb_assets", "cmdb_datastores", "cmdb_vm_disks", "cmdb_vm_candidates"):
        conn.execute(
            text(f"UPDATE {table_name} SET cluster_name = :new_name, updated_at = :now WHERE cluster_name = :old_name"),
            values,
        )


def list_datastores() -> list[dict]:
    init_cmdb_db()
    with engine().connect() as conn:
        rows = conn.execute(text("SELECT * FROM cmdb_datastores ORDER BY vcenter_name, name")).mappings().all()
        items = [datastore_to_dict(row) for row in rows]
    display_counts: dict[str, set[str]] = defaultdict(set)
    for item in items:
        display_counts[item["display_name"]].add(item["vcenter_name"])
    for item in items:
        item["scoped_display_name"] = (
            f"{item['vcenter_name']}-{item['display_name']}"
            if item["vcenter_name"] and len(display_counts[item["display_name"]]) > 1
            else item["display_name"]
        )
    return items


def list_datastore_candidates() -> list[dict]:
    init_cmdb_db()
    candidates: dict[tuple[str, str], dict[str, Any]] = {}
    with engine().connect() as conn:
        asset_rows = conn.execute(
            text(
                """
                SELECT datastore_name, vcenter_name, cluster_name
                FROM cmdb_assets
                WHERE asset_type = 'vm' AND COALESCE(datastore_name, '') != ''
                """
            )
        ).mappings().all()
        disk_rows = conn.execute(
            text(
                """
                SELECT d.datastore_name, a.vcenter_name, COALESCE(d.cluster_name, a.cluster_name) AS cluster_name
                FROM cmdb_vm_disks d
                JOIN cmdb_assets a ON a.id = d.asset_id
                WHERE COALESCE(d.datastore_name, '') != ''
                """
            )
        ).mappings().all()
        for row in list(asset_rows) + list(disk_rows):
            name = _clean(row["datastore_name"])
            if not name:
                continue
            vcenter_name = _clean(row["vcenter_name"])
            key = (vcenter_name, name)
            candidates.setdefault(
                key,
                {
                    "name": name,
                    "vcenter_name": vcenter_name,
                    "cluster_name": _clean(row["cluster_name"]),
                },
            )
    display_counts: dict[str, set[str]] = defaultdict(set)
    for item in candidates.values():
        display_counts[datastore_display_name(item["name"])].add(item["vcenter_name"])
    result = []
    for item in candidates.values():
        display_name = datastore_display_name(item["name"])
        scoped = f"{item['vcenter_name']}-{display_name}" if item["vcenter_name"] and len(display_counts[display_name]) > 1 else display_name
        result.append({**item, "display_name": display_name, "scoped_display_name": scoped})
    return sorted(result, key=lambda item: (item["scoped_display_name"], item["vcenter_name"], item["name"]))


def save_datastore(payload: Mapping[str, Any]) -> dict:
    init_cmdb_db()
    storage_backend = normalize_backend(payload.get("storage_backend"))
    cluster_name = _clean(payload.get("cluster_name")) if storage_backend == "vsan" else ""
    storage_asset_id = None if storage_backend == "vsan" else _optional_int(payload.get("storage_asset_id"))
    datastore_id = _optional_int(payload.get("id"))
    raw_datastores = payload.get("datastores")
    if isinstance(raw_datastores, list):
        datastore_rows = [
            {"name": _clean(item.get("name") if isinstance(item, Mapping) else ""), "vcenter_name": _clean(item.get("vcenter_name") if isinstance(item, Mapping) else "")}
            for item in raw_datastores
        ]
        datastore_rows = [item for item in datastore_rows if item["name"]]
        if not datastore_rows:
            raise ValueError("datastore name is required")
        datastore_id = None
    else:
        name = _clean(payload.get("name"))
        if not name:
            raise ValueError("datastore name is required")
        datastore_rows = [{"name": name, "vcenter_name": _clean(payload.get("vcenter_name"))}]

    with engine().begin() as conn:
        if storage_backend == "vsan":
            cluster = conn.execute(
                text("SELECT id FROM cmdb_clusters WHERE name = :name AND has_vsan = 1"),
                {"name": cluster_name},
            ).mappings().first()
            if not cluster:
                raise ValueError("vSAN datastore must map to a vSAN-enabled cluster")
        elif storage_asset_id:
            storage = conn.execute(
                text("SELECT id FROM cmdb_assets WHERE id = :id AND asset_type = 'storage'"),
                {"id": storage_asset_id},
            ).mappings().first()
            if not storage:
                raise ValueError("storage asset not found")
        else:
            raise ValueError("storage asset is required")
        saved_items = []
        for datastore in datastore_rows:
            values = {
                "name": datastore["name"],
                "storage_asset_id": storage_asset_id,
                "storage_backend": storage_backend,
                "cluster_name": cluster_name,
                "vcenter_name": datastore["vcenter_name"],
                "notes": "",
                "now": _now(),
            }
            saved_items.append(_upsert_datastore_mapping(conn, values, datastore_id if len(datastore_rows) == 1 else None))
        if len(saved_items) == 1:
            return saved_items[0]
        return {"items": saved_items, "name": f"{len(saved_items)} Datastore mappings"}


def _upsert_datastore_mapping(conn, values: Mapping[str, Any], datastore_id: int | None = None) -> dict:
    row = None
    if datastore_id:
        row = conn.execute(text("SELECT id FROM cmdb_datastores WHERE id = :id"), {"id": datastore_id}).mappings().first()
        if not row:
            raise LookupError("datastore not found")
        duplicate = conn.execute(
            text("SELECT id FROM cmdb_datastores WHERE name = :name AND vcenter_name = :vcenter_name AND id != :id"),
            {**values, "id": datastore_id},
        ).mappings().first()
        if duplicate:
            raise ValueError("datastore name already exists")
    if not row:
        row = conn.execute(
            text("SELECT id FROM cmdb_datastores WHERE name = :name AND vcenter_name = :vcenter_name"),
            {"name": values["name"], "vcenter_name": values["vcenter_name"]},
        ).mappings().first()
    if row:
        conn.execute(
            text(
                """
                UPDATE cmdb_datastores
                SET name = :name, storage_asset_id = :storage_asset_id, storage_backend = :storage_backend,
                    cluster_name = :cluster_name, vcenter_name = :vcenter_name, notes = :notes, updated_at = :now
                WHERE id = :id
                """
            ),
            {**values, "id": row["id"]},
        )
        item_id = row["id"]
    else:
        item_id = _insert_row(
            conn,
            """
            INSERT INTO cmdb_datastores
                (name, storage_asset_id, storage_backend, cluster_name, vcenter_name, notes, created_at, updated_at)
            VALUES
                (:name, :storage_asset_id, :storage_backend, :cluster_name, :vcenter_name, :notes, :now, :now)
            """,
            values,
        )
    saved = conn.execute(text("SELECT * FROM cmdb_datastores WHERE id = :id"), {"id": item_id}).mappings().first()
    return datastore_to_dict(saved)


def delete_datastore(datastore_id: int) -> None:
    init_cmdb_db()
    with engine().begin() as conn:
        row = conn.execute(text("SELECT id FROM cmdb_datastores WHERE id = :id"), {"id": int(datastore_id)}).mappings().first()
        if not row:
            raise LookupError("datastore not found")
        conn.execute(text("DELETE FROM cmdb_datastores WHERE id = :id"), {"id": int(datastore_id)})


def list_assets(asset_type: str = "", q: str = "", year: int | None = None, include_vms: bool = True) -> list[dict]:
    init_cmdb_db()
    year = year or current_year()
    filters = []
    values: dict[str, Any] = {"year": int(year)}
    normalized_type = normalize_asset_type(asset_type, required=False)
    if normalized_type:
        filters.append("a.asset_type = :asset_type")
        values["asset_type"] = normalized_type
    elif not include_vms:
        filters.append("a.asset_type != 'vm'")
    if q:
        filters.append(
            """
            (LOWER(COALESCE(a.name, '')) LIKE :q OR
             LOWER(COALESCE(a.asset_code, '')) LIKE :q OR
             LOWER(COALESCE(a.department, '')) LIKE :q OR
             LOWER(COALESCE(a.owner, '')) LIKE :q OR
             LOWER(COALESCE(a.business_system, '')) LIKE :q OR
             LOWER(COALESCE(a.model, '')) LIKE :q OR
             LOWER(COALESCE(a.serial_number, '')) LIKE :q OR
             LOWER(COALESCE(a.management_ip, '')) LIKE :q OR
             LOWER(COALESCE(a.cluster_name, '')) LIKE :q OR
             LOWER(COALESCE(a.vcenter_name, '')) LIKE :q OR
             LOWER(COALESCE(a.datastore_name, '')) LIKE :q OR
             LOWER(COALESCE(a.nas_path, '')) LIKE :q OR
             LOWER(COALESCE(a.location, '')) LIKE :q)
            """
        )
        values["q"] = f"%{str(q).strip().lower()}%"
    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    with engine().connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT a.*, mc.annual_cost, mc.vendor, mc.start_date, mc.end_date, mc.note AS maintenance_note,
                       vc.import_status AS discovery_import_status,
                       vc.power_state AS discovery_power_state,
                       vc.last_seen_at AS discovery_last_seen_at,
                       vc.host_name AS discovery_host_name,
                       vc.datastore_names AS discovery_datastore_names,
                       vct.last_scan_at AS discovery_last_scan_at
                FROM cmdb_assets a
                LEFT JOIN cmdb_maintenance_costs mc ON mc.asset_id = a.id AND mc.year = :year
                LEFT JOIN cmdb_vm_candidates vc ON a.asset_type = 'vm'
                    AND a.source_system = 'cmdb-vcenter'
                    AND a.source_ref = vc.source_ref
                LEFT JOIN cmdb_vcenters vct ON vc.vcenter_id = vct.id
                {where}
                ORDER BY a.asset_type, a.name
                """
            ),
            values,
        ).mappings().all()
        assets = [asset_to_dict(row, include_maintenance=True, year=year) for row in rows]
        asset_ids = [item["id"] for item in assets]
        disks = disks_by_asset_id(conn, asset_ids)
        shares = vm_cost_shares_by_asset_id(conn, asset_ids)
        for item in assets:
            item["disks"] = disks.get(item["id"], [])
            item["cost_shares"] = shares.get(item["id"], [])
        return assets


def list_asset_options(asset_type: str) -> list[dict]:
    init_cmdb_db()
    normalized_type = normalize_asset_type(asset_type, required=False)
    if not normalized_type:
        return []
    with engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, name, asset_code, cluster_name, management_ip
                FROM cmdb_assets
                WHERE asset_type = :asset_type
                ORDER BY name ASC
                """
            ),
            {"asset_type": normalized_type},
        ).mappings().all()
        return [
            {
                "id": int(row["id"]),
                "name": row["name"] or "",
                "asset_code": row["asset_code"] or "",
                "cluster_name": row["cluster_name"] or "",
                "management_ip": row["management_ip"] or "",
            }
            for row in rows
        ]


def list_asset_identities() -> list[dict]:
    init_cmdb_db()
    with engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, asset_code, name, serial_number, management_ip
                FROM cmdb_assets
                ORDER BY name ASC
                """
            )
        ).mappings().all()
        return [
            {
                "id": int(row["id"]),
                "asset_code": row["asset_code"] or "",
                "name": row["name"] or "",
                "serial_number": row["serial_number"] or "",
                "management_ip": row["management_ip"] or "",
            }
            for row in rows
        ]


def get_asset(asset_id: int, year: int | None = None) -> dict:
    init_cmdb_db()
    year = year or current_year()
    with engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT a.*, mc.annual_cost, mc.vendor, mc.start_date, mc.end_date, mc.note AS maintenance_note
                FROM cmdb_assets a
                LEFT JOIN cmdb_maintenance_costs mc ON mc.asset_id = a.id AND mc.year = :year
                WHERE a.id = :id
                """
            ),
            {"id": asset_id, "year": year},
        ).mappings().first()
        if not row:
            raise LookupError("asset not found")
        item = asset_to_dict(row, include_maintenance=True, year=year)
        item["disks"] = disks_by_asset_id(conn, [asset_id]).get(asset_id, [])
        item["cost_shares"] = vm_cost_shares_by_asset_id(conn, [asset_id]).get(asset_id, [])
        return item


def create_asset(payload: Mapping[str, Any]) -> dict:
    init_cmdb_db()
    values = normalize_asset_payload(payload)
    year = _int(payload.get("maintenance_year"), current_year())
    with engine().begin() as conn:
        _ensure_unique_asset_code(conn, values["asset_code"])
        asset_id = _insert_asset(conn, values)
        _sync_embedded_maintenance(conn, asset_id, payload)
        if values["asset_type"] == "vm":
            replace_vm_disks(conn, asset_id, payload.get("disks"), values)
            replace_vm_cost_shares(conn, asset_id, payload.get("cost_shares"), values["department"])
    return get_asset(asset_id, year=year)


def update_asset(asset_id: int, payload: Mapping[str, Any]) -> dict:
    init_cmdb_db()
    values = normalize_asset_payload(payload)
    year = _int(payload.get("maintenance_year"), current_year())
    with engine().begin() as conn:
        row = conn.execute(text("SELECT * FROM cmdb_assets WHERE id = :id"), {"id": asset_id}).mappings().first()
        if not row:
            raise LookupError("asset not found")
        _ensure_unique_asset_code(conn, values["asset_code"], current_id=asset_id)
        conn.execute(
            text(
                """
                UPDATE cmdb_assets
                SET asset_type = :asset_type, asset_code = :asset_code, name = :name,
                    department = :department, owner = :owner, business_system = :business_system,
                    model = :model, serial_number = :serial_number, management_ip = :management_ip,
                    location = :location, cluster_name = :cluster_name, storage_asset_id = :storage_asset_id,
                    storage_backend = :storage_backend, datastore_name = :datastore_name,
                    vcenter_name = :vcenter_name, vcpu = :vcpu, memory_gb = :memory_gb,
                    disk_gb = :disk_gb, allocated_gb = :allocated_gb, nas_path = :nas_path,
                    notes = :notes, source_system = :source_system, source_ref = :source_ref,
                    updated_at = :updated_at
                WHERE id = :id
                """
            ),
            {**values, "id": asset_id},
        )
        _sync_embedded_maintenance(conn, asset_id, payload)
        if values["asset_type"] == "vm":
            replace_vm_disks(conn, asset_id, payload.get("disks"), values)
            if "cost_shares" in payload:
                replace_vm_cost_shares(conn, asset_id, payload.get("cost_shares"), values["department"])
        else:
            conn.execute(text("DELETE FROM cmdb_vm_disks WHERE asset_id = :asset_id"), {"asset_id": asset_id})
            conn.execute(text("DELETE FROM cmdb_vm_cost_shares WHERE asset_id = :asset_id"), {"asset_id": asset_id})
    return get_asset(asset_id, year=year)


def upsert_asset(payload: Mapping[str, Any]) -> tuple[dict, bool]:
    existing = find_duplicate_asset(payload)
    if existing:
        values = dict(payload)
        if existing.get("asset_code") and _clean(values.get("asset_code")) != existing.get("asset_code"):
            values["asset_code"] = existing["asset_code"]
        return update_asset(int(existing["id"]), values), False
    return create_asset(payload), True


def delete_asset(asset_id: int) -> None:
    init_cmdb_db()
    with engine().begin() as conn:
        row = conn.execute(text("SELECT id FROM cmdb_assets WHERE id = :id"), {"id": asset_id}).mappings().first()
        if not row:
            raise LookupError("asset not found")
        conn.execute(text("DELETE FROM cmdb_vm_disks WHERE asset_id = :asset_id"), {"asset_id": asset_id})
        conn.execute(text("DELETE FROM cmdb_vm_cost_shares WHERE asset_id = :asset_id"), {"asset_id": asset_id})
        conn.execute(text("DELETE FROM cmdb_maintenance_costs WHERE asset_id = :asset_id"), {"asset_id": asset_id})
        conn.execute(text("DELETE FROM cmdb_assets WHERE id = :id"), {"id": asset_id})
        reconcile_vm_candidate_imports_in_conn(conn)


def bulk_delete_assets(asset_ids: Iterable[int]) -> dict:
    init_cmdb_db()
    ids = sorted({int(asset_id) for asset_id in asset_ids if int(asset_id or 0) > 0})
    if not ids:
        raise ValueError("asset ids are required")
    placeholders = ", ".join(f":id{i}" for i, _ in enumerate(ids))
    values = {f"id{i}": asset_id for i, asset_id in enumerate(ids)}
    with engine().begin() as conn:
        rows = conn.execute(text(f"SELECT id FROM cmdb_assets WHERE id IN ({placeholders})"), values).mappings().all()
        existing_ids = [int(row["id"]) for row in rows]
        if existing_ids:
            existing_placeholders = ", ".join(f":asset{i}" for i, _ in enumerate(existing_ids))
            existing_values = {f"asset{i}": asset_id for i, asset_id in enumerate(existing_ids)}
            conn.execute(text(f"DELETE FROM cmdb_vm_disks WHERE asset_id IN ({existing_placeholders})"), existing_values)
            conn.execute(text(f"DELETE FROM cmdb_vm_cost_shares WHERE asset_id IN ({existing_placeholders})"), existing_values)
            conn.execute(text(f"DELETE FROM cmdb_maintenance_costs WHERE asset_id IN ({existing_placeholders})"), existing_values)
            conn.execute(text(f"DELETE FROM cmdb_assets WHERE id IN ({existing_placeholders})"), existing_values)
            reconcile_vm_candidate_imports_in_conn(conn)
    return {"deleted": len(existing_ids), "requested": len(ids)}


def bulk_update_assets(asset_ids: Iterable[int], fields: Mapping[str, Any], year: int | None = None) -> dict:
    init_cmdb_db()
    ids = sorted({int(asset_id) for asset_id in asset_ids if int(asset_id or 0) > 0})
    if not ids:
        raise ValueError("asset ids are required")
    allowed_fields = {
        "department": _clean,
        "owner": _clean,
        "business_system": _clean,
        "cluster_name": _clean,
        "storage_backend": normalize_backend,
        "storage_asset_id": _optional_int,
        "datastore_name": _clean,
        "vcenter_name": _clean,
    }
    updates: dict[str, Any] = {}
    for key, cleaner in allowed_fields.items():
        if key in fields:
            updates[key] = cleaner(fields.get(key))
    maintenance_supplied = "annual_maintenance_cost" in fields
    selected_year = _int(year or fields.get("maintenance_year"), current_year())
    placeholders = ", ".join(f":id{i}" for i, _ in enumerate(ids))
    id_values = {f"id{i}": asset_id for i, asset_id in enumerate(ids)}
    with engine().begin() as conn:
        existing = conn.execute(
            text(f"SELECT id FROM cmdb_assets WHERE id IN ({placeholders})"),
            id_values,
        ).mappings().all()
        existing_ids = [int(row["id"]) for row in existing]
        if updates:
            set_sql = ", ".join(f"{key} = :{key}" for key in updates)
            conn.execute(
                text(f"UPDATE cmdb_assets SET {set_sql}, updated_at = :updated_at WHERE id IN ({placeholders})"),
                {**updates, **id_values, "updated_at": _now()},
            )
        if maintenance_supplied:
            cost = _float(fields.get("annual_maintenance_cost"))
            for asset_id in existing_ids:
                conn.execute(
                    text(
                        """
                        INSERT INTO cmdb_maintenance_costs
                            (asset_id, year, annual_cost, vendor, start_date, end_date, note, created_at, updated_at)
                        VALUES
                            (:asset_id, :year, :annual_cost, '', '', '', '', :now, :now)
                        ON CONFLICT(asset_id, year) DO UPDATE SET
                            annual_cost = excluded.annual_cost,
                            updated_at = excluded.updated_at
                        """
                    ),
                    {"asset_id": asset_id, "year": selected_year, "annual_cost": cost, "now": _now()},
                )
    return {"updated": len(existing_ids), "requested": len(ids)}


def upsert_maintenance_cost(asset_id: int, year: int, annual_cost: float, vendor: str = "", start_date: str = "", end_date: str = "", note: str = "") -> dict:
    init_cmdb_db()
    year = _int(year, current_year())
    if year < 2000 or year > 2100:
        raise ValueError("year is out of range")
    values = {
        "asset_id": int(asset_id),
        "year": year,
        "annual_cost": _float(annual_cost),
        "vendor": _clean(vendor),
        "start_date": _clean(start_date),
        "end_date": _clean(end_date),
        "note": _clean(note),
        "now": _now(),
    }
    with engine().begin() as conn:
        existing = conn.execute(text("SELECT id FROM cmdb_assets WHERE id = :id"), {"id": asset_id}).mappings().first()
        if not existing:
            raise LookupError("asset not found")
        conn.execute(
            text(
                """
                INSERT INTO cmdb_maintenance_costs
                    (asset_id, year, annual_cost, vendor, start_date, end_date, note, created_at, updated_at)
                VALUES
                    (:asset_id, :year, :annual_cost, :vendor, :start_date, :end_date, :note, :now, :now)
                ON CONFLICT(asset_id, year) DO UPDATE SET
                    annual_cost = excluded.annual_cost,
                    vendor = excluded.vendor,
                    start_date = excluded.start_date,
                    end_date = excluded.end_date,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """
            ),
            values,
        )
        row = conn.execute(
            text("SELECT * FROM cmdb_maintenance_costs WHERE asset_id = :asset_id AND year = :year"),
            {"asset_id": asset_id, "year": year},
        ).mappings().first()
        return maintenance_to_dict(row)


def import_maintenance_rows(rows: Iterable[Mapping[str, Any]]) -> dict:
    init_cmdb_db()
    imported = 0
    skipped: list[dict] = []
    with engine().begin() as conn:
        assets = conn.execute(text("SELECT id, serial_number, name FROM cmdb_assets")).mappings().all()
        by_sn = {
            str(row["serial_number"]).strip().lower(): row
            for row in assets
            if is_usable_serial_number(row["serial_number"])
        }
        for index, row in enumerate(rows, start=2):
            serial_number = _clean(_pick(row, "serial_number", "SN", "设备SN号", "设备SN", "设备 SN", "序列号"))
            asset_name = _clean(_pick(row, "asset_name", "asset", "name", "资产名称", "名称"))
            asset = by_sn.get(serial_number.lower()) if is_usable_serial_number(serial_number) else None
            if not asset:
                skipped.append({"row": index, "reason": "asset SN not found", "serial_number": serial_number, "asset_name": asset_name})
                continue
            year = _int(_pick(row, "year", "年份"), current_year())
            annual_cost = _float(_pick(row, "annual_cost", "maintenance_cost", "年维保费用", "维保费用", "费用"))
            conn.execute(
                text(
                    """
                    INSERT INTO cmdb_maintenance_costs
                        (asset_id, year, annual_cost, vendor, start_date, end_date, note, created_at, updated_at)
                    VALUES
                        (:asset_id, :year, :annual_cost, :vendor, :start_date, :end_date, :note, :now, :now)
                    ON CONFLICT(asset_id, year) DO UPDATE SET
                        annual_cost = excluded.annual_cost,
                        vendor = excluded.vendor,
                        start_date = excluded.start_date,
                        end_date = excluded.end_date,
                        note = excluded.note,
                        updated_at = excluded.updated_at
                    """
                ),
                {
                    "asset_id": asset["id"],
                    "year": year,
                    "annual_cost": annual_cost,
                    "vendor": _clean(_pick(row, "vendor", "维保供应商", "供应商")),
                    "start_date": _clean(_pick(row, "start_date", "维保开始", "开始日期")),
                    "end_date": _clean(_pick(row, "end_date", "维保结束", "结束日期")),
                    "note": _clean(_pick(row, "note", "备注")),
                    "now": _now(),
                },
            )
            imported += 1
    return {"imported": imported, "skipped": skipped}


ASSET_DEVICE_IMPORT_FIELDS = (
    "asset_type",
    "name",
    "department",
    "model",
    "serial_number",
    "management_ip",
    "location",
    "cluster_name",
)

ASSET_DEVICE_IMPORT_LABELS = {
    "asset_type": "分组",
    "name": "名称",
    "department": "所属部门",
    "model": "型号",
    "serial_number": "设备SN号",
    "management_ip": "管理IP",
    "location": "位置",
    "cluster_name": "所属集群",
    "annual_maintenance_cost": "年维保费用",
}


def preview_asset_device_rows(rows: Iterable[Mapping[str, Any]], year: int | None = None) -> dict:
    init_cmdb_db()
    selected_year = year or current_year()
    normalized, invalid = _normalize_asset_device_rows(rows)
    with engine().connect() as conn:
        existing_rows = conn.execute(
            text(
                """
                SELECT a.*, mc.annual_cost, mc.vendor, mc.start_date, mc.end_date, mc.note AS maintenance_note
                FROM cmdb_assets a
                LEFT JOIN cmdb_maintenance_costs mc ON mc.asset_id = a.id AND mc.year = :year
                """
            ),
            {"year": selected_year},
        ).mappings().all()
    by_sn = {
        _clean(row["serial_number"]).lower(): row
        for row in existing_rows
        if is_usable_serial_number(row["serial_number"])
    }
    groups = {"new": [], "changed": [], "unchanged": []}
    for item in normalized:
        key = item["serial_key"]
        existing = by_sn.get(key)
        if not existing:
            groups["new"].append(_asset_device_preview_item(item, "new", []))
            continue
        changes = _asset_device_changes(existing, item["values"], item["payload"])
        if changes:
            groups["changed"].append(_asset_device_preview_item(item, "changed", changes, existing))
        else:
            groups["unchanged"].append(_asset_device_preview_item(item, "unchanged", [], existing))
    return {
        "groups": groups,
        "invalid": invalid,
        "total": sum(len(value) for value in groups.values()) + len(invalid),
    }


def import_asset_device_rows(rows: Iterable[Mapping[str, Any]], selected_serials: Iterable[str] | None = None, year: int | None = None) -> dict:
    init_cmdb_db()
    selected_year = year or current_year()
    normalized, invalid = _normalize_asset_device_rows(rows)
    selected = {_clean(item).lower() for item in (selected_serials or []) if _clean(item)}
    if selected:
        normalized = [item for item in normalized if item["serial_key"] in selected]
    imported = 0
    updated = 0
    unchanged = 0
    skipped: list[dict] = list(invalid)
    with engine().begin() as conn:
        existing_rows = conn.execute(
            text(
                """
                SELECT a.*, mc.annual_cost, mc.vendor, mc.start_date, mc.end_date, mc.note AS maintenance_note
                FROM cmdb_assets a
                LEFT JOIN cmdb_maintenance_costs mc ON mc.asset_id = a.id AND mc.year = :year
                """
            ),
            {"year": selected_year},
        ).mappings().all()
        by_sn = {
            _clean(row["serial_number"]).lower(): dict(row)
            for row in existing_rows
            if is_usable_serial_number(row["serial_number"])
        }
        for item in normalized:
            values = item["values"]
            payload = item["payload"]
            existing = by_sn.get(item["serial_key"])
            try:
                if existing:
                    changes = _asset_device_changes(existing, values, payload)
                    if not changes:
                        unchanged += 1
                        continue
                    conn.execute(
                        text(
                            """
                            UPDATE cmdb_assets
                            SET asset_type = :asset_type, name = :name, department = :department,
                                model = :model, serial_number = :serial_number, management_ip = :management_ip,
                                location = :location, cluster_name = :cluster_name, updated_at = :updated_at
                            WHERE id = :id
                            """
                        ),
                        {
                            "id": int(existing["id"]),
                            "asset_type": values["asset_type"],
                            "name": values["name"],
                            "department": values["department"],
                            "model": values["model"],
                            "serial_number": values["serial_number"],
                            "management_ip": values["management_ip"],
                            "location": values["location"],
                            "cluster_name": values["cluster_name"],
                            "updated_at": _now(),
                        },
                    )
                    if payload.get("has_maintenance_cost"):
                        _sync_embedded_maintenance(conn, int(existing["id"]), {**payload, "maintenance_year": selected_year})
                    if values["asset_type"] != "vm":
                        conn.execute(text("DELETE FROM cmdb_vm_disks WHERE asset_id = :asset_id"), {"asset_id": int(existing["id"])})
                        conn.execute(text("DELETE FROM cmdb_vm_cost_shares WHERE asset_id = :asset_id"), {"asset_id": int(existing["id"])})
                    updated += 1
                    existing.update({field: values[field] for field in ASSET_DEVICE_IMPORT_FIELDS})
                    existing["annual_cost"] = _float(payload.get("annual_maintenance_cost"))
                    by_sn[item["serial_key"]] = existing
                else:
                    asset_id = _insert_asset(conn, values)
                    if payload.get("has_maintenance_cost"):
                        _sync_embedded_maintenance(conn, asset_id, {**payload, "maintenance_year": selected_year})
                    by_sn[item["serial_key"]] = {**values, "id": asset_id, "annual_cost": _float(payload.get("annual_maintenance_cost"))}
                    imported += 1
            except Exception as exc:
                skipped.append({"row": item["row"], "reason": str(exc), "serial_number": values["serial_number"]})
    return {"imported": imported, "updated": updated, "unchanged": unchanged, "skipped": skipped}


def _normalize_asset_device_rows(rows: Iterable[Mapping[str, Any]]) -> tuple[list[dict], list[dict]]:
    latest: dict[str, dict] = {}
    invalid: list[dict] = []
    for index, row in enumerate(rows, start=2):
        try:
            asset_type = normalize_asset_type(_pick(row, "asset_type", "type", "资产类型", "类型", "分组", "资产分组"))
            if asset_type == "vm":
                raise ValueError("VM 请使用虚拟机清单导入")
            serial_number = _clean(_pick(row, "serial_number", "SN", "设备SN号", "设备SN", "设备 SN", "序列号"))
            if not is_usable_serial_number(serial_number):
                raise ValueError("设备SN号为空或无效")
            annual_cost_value = _pick(row, "annual_cost", "年维保费用", "维保费用", "费用")
            payload = {
                "asset_type": asset_type,
                "asset_code": "",
                "name": _pick(row, "name", "asset_name", "资产名称", "名称", "设备", "设备名称"),
                "department": _pick(row, "department", "所属部门", "部门"),
                "owner": "",
                "business_system": "",
                "model": _pick(row, "model", "型号", "品牌型号"),
                "serial_number": serial_number,
                "management_ip": _pick(row, "management_ip", "管理IP", "IP"),
                "location": _pick(row, "location", "位置", "机房位置"),
                "cluster_name": _pick(row, "cluster", "cluster_name", "所属集群", "集群"),
                "storage_asset_id": None,
                "storage_backend": "storage",
                "datastore_name": "",
                "vcenter_name": "",
                "vcpu": 0,
                "memory_gb": 0,
                "disk_gb": 0,
                "allocated_gb": 0,
                "nas_path": "",
                "notes": "",
                "maintenance_year": _pick(row, "year", "年份") or current_year(),
                "annual_maintenance_cost": annual_cost_value,
                "has_maintenance_cost": annual_cost_value not in (None, ""),
            }
            values = normalize_asset_payload(payload)
            latest[values["serial_number"].lower()] = {
                "row": index,
                "serial_key": values["serial_number"].lower(),
                "payload": payload,
                "values": values,
            }
        except Exception as exc:
            invalid.append({"row": index, "reason": str(exc), "serial_number": _clean(_pick(row, "serial_number", "SN", "设备SN号", "序列号"))})
    return list(latest.values()), invalid


def _asset_device_changes(existing: Mapping[str, Any], values: Mapping[str, Any], payload: Mapping[str, Any]) -> list[dict]:
    changes: list[dict] = []
    for field in ASSET_DEVICE_IMPORT_FIELDS:
        old_value = _clean(existing.get(field))
        new_value = _clean(values.get(field))
        if field == "asset_type":
            old_display = ASSET_TYPE_LABELS.get(old_value, old_value)
            new_display = ASSET_TYPE_LABELS.get(new_value, new_value)
        else:
            old_display = old_value
            new_display = new_value
        if old_value != new_value:
            changes.append({"field": field, "label": ASSET_DEVICE_IMPORT_LABELS[field], "old": old_display, "new": new_display})
    if payload.get("has_maintenance_cost"):
        old_cost = round_money(existing.get("annual_cost"))
        new_cost = round_money(payload.get("annual_maintenance_cost"))
        if old_cost != new_cost:
            changes.append({"field": "annual_maintenance_cost", "label": ASSET_DEVICE_IMPORT_LABELS["annual_maintenance_cost"], "old": old_cost, "new": new_cost})
    return changes


def _asset_device_preview_item(item: Mapping[str, Any], status: str, changes: list[dict], existing: Mapping[str, Any] | None = None) -> dict:
    values = item["values"]
    return {
        "row": item["row"],
        "key": values["serial_number"],
        "serial_number": values["serial_number"],
        "asset_type": values["asset_type"],
        "asset_type_label": ASSET_TYPE_LABELS.get(values["asset_type"], values["asset_type"]),
        "name": values["name"],
        "department": values["department"],
        "model": values["model"],
        "management_ip": values["management_ip"],
        "location": values["location"],
        "cluster_name": values["cluster_name"],
        "annual_maintenance_cost": round_money(item["payload"].get("annual_maintenance_cost")),
        "status": status,
        "existing_id": int(existing["id"]) if existing else None,
        "changes": changes,
    }


def import_asset_rows(rows: Iterable[Mapping[str, Any]]) -> dict:
    init_cmdb_db()
    imported = 0
    updated = 0
    skipped: list[dict] = []
    with engine().begin() as conn:
        storage_rows = conn.execute(text("SELECT id, name FROM cmdb_assets WHERE asset_type = 'storage'")).mappings().all()
        storage_by_name = {row["name"]: int(row["id"]) for row in storage_rows if row["name"]}
        existing_rows = [dict(row) for row in conn.execute(text("SELECT * FROM cmdb_assets")).mappings().all()]
        by_code: dict[str, dict] = {}
        by_ip: dict[str, dict] = {}
        by_sn: dict[str, dict] = {}
        by_name_type: dict[tuple[str, str], dict] = {}

        def remove_identity(item: Mapping[str, Any]) -> None:
            code = _clean(item.get("asset_code"))
            ip = _clean(item.get("management_ip"))
            sn = _clean(item.get("serial_number")).lower()
            name = _clean(item.get("name"))
            item_type = _clean(item.get("asset_type"))
            if code and by_code.get(code, {}).get("id") == item.get("id"):
                by_code.pop(code, None)
            if ip and by_ip.get(ip, {}).get("id") == item.get("id"):
                by_ip.pop(ip, None)
            if is_usable_serial_number(sn) and by_sn.get(sn, {}).get("id") == item.get("id"):
                by_sn.pop(sn, None)
            if name and item_type and by_name_type.get((item_type, name), {}).get("id") == item.get("id"):
                by_name_type.pop((item_type, name), None)

        def add_identity(item: dict) -> None:
            code = _clean(item.get("asset_code"))
            ip = _clean(item.get("management_ip"))
            sn = _clean(item.get("serial_number")).lower()
            name = _clean(item.get("name"))
            item_type = _clean(item.get("asset_type"))
            if code:
                by_code[code] = item
            if ip:
                by_ip[ip] = item
            if is_usable_serial_number(sn):
                by_sn[sn] = item
            if name and item_type:
                by_name_type[(item_type, name)] = item

        for item in existing_rows:
            add_identity(item)

        for index, row in enumerate(rows, start=2):
            try:
                asset_type = normalize_asset_type(_pick(row, "asset_type", "type", "资产类型", "类型", "分组", "资产分组"))
                storage_id = None
                storage_name = _clean(_pick(row, "storage", "storage_name", "所在存储", "存储"))
                if storage_name:
                    storage_id = storage_by_name.get(storage_name)
                serial_number = _pick(row, "serial_number", "SN", "设备SN号", "设备SN", "设备 SN", "序列号")
                if not is_usable_serial_number(serial_number):
                    serial_number = ""
                payload = {
                    "asset_type": asset_type,
                    "asset_code": _pick(row, "asset_code", "资产编号", "编号"),
                    "name": _pick(row, "name", "asset_name", "资产名称", "名称"),
                    "department": _pick(row, "department", "所属部门", "部门"),
                    "owner": _pick(row, "owner", "负责人"),
                    "business_system": _pick(row, "business_system", "业务系统"),
                    "model": _pick(row, "model", "型号", "品牌型号"),
                    "serial_number": serial_number,
                    "management_ip": _pick(row, "management_ip", "管理IP", "IP"),
                    "location": _pick(row, "location", "位置", "机房位置"),
                    "cluster_name": _pick(row, "cluster", "cluster_name", "所属集群", "集群"),
                    "storage_asset_id": storage_id,
                    "storage_backend": _pick(row, "storage_backend", "存储类型") or "storage",
                    "datastore_name": _pick(row, "datastore", "datastore_name", "Datastore"),
                    "vcenter_name": _pick(row, "vcenter", "vCenter"),
                    "vcpu": _pick(row, "vcpu", "vCPU"),
                    "memory_gb": _pick(row, "memory_gb", "内存GB", "内存"),
                    "disk_gb": _pick(row, "disk_gb", "磁盘GB", "磁盘"),
                    "allocated_gb": _pick(row, "allocated_gb", "分配容量GB", "分配容量"),
                    "nas_path": _pick(row, "nas_path", "路径", "共享路径"),
                    "notes": _pick(row, "notes", "备注"),
                    "maintenance_year": _pick(row, "year", "年份") or current_year(),
                    "annual_maintenance_cost": _pick(row, "annual_cost", "年维保费用", "维保费用"),
                }
                values = normalize_asset_payload(payload)
                existing = None
                sn_key = values["serial_number"].lower()
                if is_usable_serial_number(sn_key):
                    existing = by_sn.get(sn_key)
                existing = existing or by_ip.get(values["management_ip"]) or by_code.get(values["asset_code"]) or by_name_type.get((values["asset_type"], values["name"]))
                if existing:
                    asset_id = int(existing["id"])
                    remove_identity(existing)
                    if existing.get("asset_code") and values["asset_code"] != existing.get("asset_code"):
                        values["asset_code"] = existing["asset_code"]
                    conn.execute(
                        text(
                            """
                            UPDATE cmdb_assets
                            SET asset_type = :asset_type, asset_code = :asset_code, name = :name,
                                department = :department, owner = :owner, business_system = :business_system,
                                model = :model, serial_number = :serial_number, management_ip = :management_ip,
                                location = :location, cluster_name = :cluster_name, storage_asset_id = :storage_asset_id,
                                storage_backend = :storage_backend, datastore_name = :datastore_name,
                                vcenter_name = :vcenter_name, vcpu = :vcpu, memory_gb = :memory_gb,
                                disk_gb = :disk_gb, allocated_gb = :allocated_gb, nas_path = :nas_path,
                                notes = :notes, source_system = :source_system, source_ref = :source_ref,
                                updated_at = :updated_at
                            WHERE id = :id
                            """
                        ),
                        {**values, "id": asset_id},
                    )
                    _sync_embedded_maintenance(conn, asset_id, payload)
                    if values["asset_type"] == "vm":
                        replace_vm_disks(conn, asset_id, payload.get("disks"), values)
                    else:
                        conn.execute(text("DELETE FROM cmdb_vm_disks WHERE asset_id = :asset_id"), {"asset_id": asset_id})
                        conn.execute(text("DELETE FROM cmdb_vm_cost_shares WHERE asset_id = :asset_id"), {"asset_id": asset_id})
                    existing.update({**values, "id": asset_id})
                    add_identity(existing)
                    updated += 1
                else:
                    if values["asset_code"] and values["asset_code"] in by_code:
                        raise ValueError("asset_code already exists")
                    asset_id = _insert_asset(conn, values)
                    _sync_embedded_maintenance(conn, asset_id, payload)
                    if values["asset_type"] == "vm":
                        replace_vm_disks(conn, asset_id, payload.get("disks"), values)
                    created = {**values, "id": asset_id}
                    add_identity(created)
                    imported += 1
            except Exception as exc:
                skipped.append({"row": index, "reason": _compact_error(exc)})
    return {"imported": imported, "updated": updated, "skipped": skipped}


def list_vcenters(include_secret: bool = False) -> list[dict]:
    init_cmdb_db()
    with engine().connect() as conn:
        rows = conn.execute(text("SELECT * FROM cmdb_vcenters ORDER BY name, host")).mappings().all()
        return [vcenter_to_dict(row, include_secret=include_secret) for row in rows]


def get_vcenter(vcenter_id: int, include_secret: bool = False) -> dict:
    init_cmdb_db()
    with engine().connect() as conn:
        row = conn.execute(text("SELECT * FROM cmdb_vcenters WHERE id = :id"), {"id": int(vcenter_id)}).mappings().first()
        if not row:
            raise LookupError("vCenter not found")
        return vcenter_to_dict(row, include_secret=include_secret)


def save_vcenter(payload: Mapping[str, Any]) -> dict:
    init_cmdb_db()
    name = _clean(payload.get("name"))
    host = _clean(payload.get("host"))
    username = _clean(payload.get("username"))
    if not name:
        raise ValueError("vCenter name is required")
    if not host:
        raise ValueError("vCenter host is required")
    if not username:
        raise ValueError("vCenter username is required")
    vcenter_id = _optional_int(payload.get("id"))
    password = str(payload.get("password") or "")
    values = {
        "name": name,
        "host": host,
        "username": username,
        "verify_ssl": 1 if bool(payload.get("verify_ssl")) else 0,
        "enabled": 1 if bool(payload.get("enabled", True)) else 0,
        "now": _now(),
    }
    with engine().begin() as conn:
        existing = None
        if vcenter_id:
            existing = conn.execute(text("SELECT * FROM cmdb_vcenters WHERE id = :id"), {"id": vcenter_id}).mappings().first()
            if not existing:
                raise LookupError("vCenter not found")
        duplicate = conn.execute(
            text("SELECT id FROM cmdb_vcenters WHERE host = :host AND id != :id"),
            {"host": host, "id": vcenter_id or 0},
        ).mappings().first()
        if duplicate:
            raise ValueError("vCenter host already exists")
        password_secret = encrypt_secret(password) if password else (existing["password_secret"] if existing else "")
        if not password_secret:
            raise ValueError("vCenter password is required")
        values["password_secret"] = password_secret
        if existing:
            conn.execute(
                text(
                    """
                    UPDATE cmdb_vcenters
                    SET name = :name, host = :host, username = :username, password_secret = :password_secret,
                        verify_ssl = :verify_ssl, enabled = :enabled, updated_at = :now
                    WHERE id = :id
                    """
                ),
                {**values, "id": vcenter_id},
            )
            item_id = int(vcenter_id or 0)
        else:
            item_id = _insert_row(
                conn,
                """
                INSERT INTO cmdb_vcenters
                    (name, host, username, password_secret, verify_ssl, enabled, clusters_json, last_scan_at, last_error, created_at, updated_at)
                VALUES
                    (:name, :host, :username, :password_secret, :verify_ssl, :enabled, '[]', '', '', :now, :now)
                """,
                values,
            )
        row = conn.execute(text("SELECT * FROM cmdb_vcenters WHERE id = :id"), {"id": item_id}).mappings().first()
        return vcenter_to_dict(row)


def delete_vcenter(vcenter_id: int) -> None:
    init_cmdb_db()
    with engine().begin() as conn:
        row = conn.execute(text("SELECT id FROM cmdb_vcenters WHERE id = :id"), {"id": int(vcenter_id)}).mappings().first()
        if not row:
            raise LookupError("vCenter not found")
        conn.execute(text("DELETE FROM cmdb_vm_candidates WHERE vcenter_id = :id"), {"id": int(vcenter_id)})
        conn.execute(text("DELETE FROM cmdb_vcenters WHERE id = :id"), {"id": int(vcenter_id)})


def update_vcenter_clusters(vcenter_id: int, clusters: Iterable[str], error: str = "") -> dict:
    init_cmdb_db()
    names = sorted({_clean(item) for item in clusters if _clean(item)})
    with engine().begin() as conn:
        row = conn.execute(text("SELECT id FROM cmdb_vcenters WHERE id = :id"), {"id": int(vcenter_id)}).mappings().first()
        if not row:
            raise LookupError("vCenter not found")
        conn.execute(
            text(
                """
                UPDATE cmdb_vcenters
                SET clusters_json = :clusters_json, last_scan_at = :last_scan_at, last_error = :last_error, updated_at = :now
                WHERE id = :id
                """
            ),
            {
                "id": int(vcenter_id),
                "clusters_json": json.dumps(names, ensure_ascii=False),
                "last_scan_at": _now(),
                "last_error": _clean(error),
                "now": _now(),
            },
        )
        saved = conn.execute(text("SELECT * FROM cmdb_vcenters WHERE id = :id"), {"id": int(vcenter_id)}).mappings().first()
        return vcenter_to_dict(saved)


def update_vcenter_error(vcenter_id: int, error: str) -> None:
    init_cmdb_db()
    with engine().begin() as conn:
        conn.execute(
            text("UPDATE cmdb_vcenters SET last_error = :last_error, last_scan_at = :last_scan_at, updated_at = :now WHERE id = :id"),
            {"id": int(vcenter_id), "last_error": _clean(error), "last_scan_at": _now(), "now": _now()},
        )


def list_vm_candidates(q: str = "", imported: str = "") -> list[dict]:
    init_cmdb_db()
    filters = []
    values: dict[str, Any] = {}
    if q:
        filters.append(
            """
            (LOWER(COALESCE(vm_name, '')) LIKE :q OR
             LOWER(COALESCE(management_ip, '')) LIKE :q OR
             LOWER(COALESCE(cluster_name, '')) LIKE :q OR
             LOWER(COALESCE(host_name, '')) LIKE :q OR
             LOWER(COALESCE(datastore_names, '')) LIKE :q OR
             LOWER(COALESCE(vcenter_name, '')) LIKE :q OR
             LOWER(COALESCE(guest_os, '')) LIKE :q)
            """
        )
        values["q"] = f"%{str(q).strip().lower()}%"
    if imported == "pending":
        filters.append("import_status != 'imported'")
    elif imported == "imported":
        filters.append("import_status = 'imported'")
    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    with engine().begin() as conn:
        reconcile_vm_candidate_imports_in_conn(conn)
        rows = conn.execute(
            text(
                f"""
                SELECT *
                FROM cmdb_vm_candidates
                {where}
                ORDER BY vcenter_name, cluster_name, vm_name
                """
            ),
            values,
        ).mappings().all()
        return [vm_candidate_to_dict(row) for row in rows]


def reconcile_vm_candidate_imports_in_conn(conn) -> None:
    if not table_exists(conn, "cmdb_vm_candidates") or not table_exists(conn, "cmdb_assets"):
        return
    conn.execute(
        text(
            """
            UPDATE cmdb_vm_candidates
            SET import_status = 'pending',
                imported_asset_id = NULL,
                updated_at = :updated_at
            WHERE import_status = 'imported'
              AND (
                imported_asset_id IS NULL
                OR NOT EXISTS (
                  SELECT 1
                  FROM cmdb_assets a
                  WHERE a.id = cmdb_vm_candidates.imported_asset_id
                    AND a.asset_type = 'vm'
                )
              )
            """
        ),
        {"updated_at": _now()},
    )


def sync_vm_candidates(rows: Iterable[Mapping[str, Any]]) -> dict:
    init_cmdb_db()
    synced = 0
    skipped: list[dict] = []
    current_status = "cmdb_vm_candidates.import_status" if is_postgres() else "import_status"
    upsert_sql = text(
        f"""
        INSERT INTO cmdb_vm_candidates
            (source_ref, vcenter_id, vcenter_name, vcenter_host, vm_name, instance_uuid, bios_uuid,
             management_ip, cluster_name, host_name, datastore_name, datastore_names,
             guest_os, power_state, vcpu, memory_gb, disk_gb, disks_json, raw_json,
             import_status, last_seen_at, created_at, updated_at)
        VALUES
            (:source_ref, :vcenter_id, :vcenter_name, :vcenter_host, :vm_name, :instance_uuid, :bios_uuid,
             :management_ip, :cluster_name, :host_name, :datastore_name, :datastore_names,
             :guest_os, :power_state, :vcpu, :memory_gb, :disk_gb, :disks_json, :raw_json,
             'pending', :last_seen_at, :now, :now)
        ON CONFLICT(source_ref) DO UPDATE SET
            vcenter_id = excluded.vcenter_id,
            vcenter_name = excluded.vcenter_name,
            vcenter_host = excluded.vcenter_host,
            vm_name = excluded.vm_name,
            instance_uuid = excluded.instance_uuid,
            bios_uuid = excluded.bios_uuid,
            management_ip = excluded.management_ip,
            cluster_name = excluded.cluster_name,
            host_name = excluded.host_name,
            datastore_name = excluded.datastore_name,
            datastore_names = excluded.datastore_names,
            guest_os = excluded.guest_os,
            power_state = excluded.power_state,
            vcpu = excluded.vcpu,
            memory_gb = excluded.memory_gb,
            disk_gb = excluded.disk_gb,
            disks_json = excluded.disks_json,
            raw_json = excluded.raw_json,
            import_status = CASE WHEN {current_status} = 'imported' THEN 'imported' ELSE 'pending' END,
            last_seen_at = excluded.last_seen_at,
            updated_at = excluded.updated_at
        """
    )
    with engine().begin() as conn:
        for index, raw in enumerate(rows, start=1):
            try:
                vm_name = _clean(raw.get("vm_name") or raw.get("name"))
                if not vm_name:
                    raise ValueError("vm name is required")
                instance_uuid = _clean(raw.get("instance_uuid"))
                vcenter_id = _optional_int(raw.get("vcenter_id"))
                vcenter_name = _clean(raw.get("vcenter_name"))
                source_ref = _clean(raw.get("source_ref")) or f"cmdb-vcenter:{vcenter_id or vcenter_name}:{instance_uuid or vm_name}"
                raw_disks = raw.get("disks")
                raw_datastore_names = raw.get("datastore_names")
                disks = raw_disks if isinstance(raw_disks, list) else []
                datastore_names = raw_datastore_names if isinstance(raw_datastore_names, list) else []
                values = {
                    "source_ref": source_ref,
                    "vcenter_id": vcenter_id,
                    "vcenter_name": vcenter_name,
                    "vcenter_host": _clean(raw.get("vcenter_host")),
                    "vm_name": vm_name,
                    "instance_uuid": instance_uuid,
                    "bios_uuid": _clean(raw.get("bios_uuid")),
                    "management_ip": _clean(raw.get("management_ip") or raw.get("ip_address")),
                    "cluster_name": _clean(raw.get("cluster_name")),
                    "host_name": _clean(raw.get("host_name")),
                    "datastore_name": _clean(raw.get("datastore_name") or (datastore_names[0] if datastore_names else "")),
                    "datastore_names": ", ".join(str(item) for item in datastore_names if item),
                    "guest_os": _clean(raw.get("guest_os") or raw.get("guest_full_name")),
                    "power_state": _clean(raw.get("power_state")),
                    "vcpu": _float(raw.get("vcpu")),
                    "memory_gb": _float(raw.get("memory_gb")),
                    "disk_gb": _float(raw.get("disk_gb")),
                    "disks_json": json.dumps(disks, ensure_ascii=False),
                    "raw_json": json.dumps(dict(raw), ensure_ascii=False, default=str),
                    "last_seen_at": _clean(raw.get("last_seen_at")) or _now(),
                    "now": _now(),
                }
                with conn.begin_nested():
                    conn.execute(upsert_sql, values)
                synced += 1
            except Exception as exc:
                skipped.append({"row": index, "reason": _compact_error(exc)})
        reconcile_vm_candidate_imports_in_conn(conn)
    return {"synced": synced, "skipped": skipped}


def mark_missing_vm_candidates(vcenter_ids: Iterable[int], seen_source_refs: Iterable[str]) -> int:
    init_cmdb_db()
    ids = sorted({int(item) for item in vcenter_ids if int(item or 0) > 0})
    if not ids:
        return 0
    seen = {_clean(item) for item in seen_source_refs if _clean(item)}
    updated = 0
    with engine().begin() as conn:
        for vcenter_id in ids:
            rows = conn.execute(
                text("SELECT id, source_ref FROM cmdb_vm_candidates WHERE vcenter_id = :vcenter_id"),
                {"vcenter_id": vcenter_id},
            ).mappings().all()
            for row in rows:
                if _clean(row["source_ref"]) in seen:
                    continue
                conn.execute(
                    text(
                        """
                        UPDATE cmdb_vm_candidates
                        SET import_status = 'missing', updated_at = :now
                        WHERE id = :id
                        """
                    ),
                    {"id": row["id"], "now": _now()},
                )
                updated += 1
        reconcile_vm_candidate_imports_in_conn(conn)
    return updated


def import_vm_candidates(candidate_ids: Iterable[int]) -> dict:
    init_cmdb_db()
    ids = sorted({int(item) for item in candidate_ids if int(item or 0) > 0})
    if not ids:
        raise ValueError("candidate ids are required")
    imported = 0
    updated = 0
    skipped: list[dict] = []
    placeholders = ", ".join(f":id{i}" for i, _ in enumerate(ids))
    values = {f"id{i}": item for i, item in enumerate(ids)}
    with engine().begin() as conn:
        rows = conn.execute(
            text(f"SELECT * FROM cmdb_vm_candidates WHERE id IN ({placeholders}) ORDER BY vm_name"),
            values,
        ).mappings().all()
        for row in rows:
            candidate = vm_candidate_to_dict(row)
            try:
                if candidate["import_status"] == "missing":
                    skipped.append({"id": row["id"], "name": row["vm_name"], "reason": "vCenter 当前未发现该虚拟机"})
                    continue
                existing = conn.execute(
                    text(
                        """
                        SELECT id, management_ip
                        FROM cmdb_assets
                        WHERE asset_type = 'vm'
                          AND ((source_system = 'cmdb-vcenter' AND source_ref = :source_ref) OR name = :name)
                        ORDER BY CASE WHEN source_ref = :source_ref THEN 0 ELSE 1 END
                        LIMIT 1
                        """
                    ),
                    {"source_ref": candidate["source_ref"], "name": candidate["vm_name"]},
                ).mappings().first()
                primary_datastore_mapping = find_datastore_mapping_in_conn(conn, candidate["datastore_name"], candidate["vcenter_name"])
                existing_ip = _clean(existing["management_ip"]) if existing else ""
                candidate_ip = _clean(candidate["management_ip"])
                payload = {
                    "asset_type": "vm",
                    "asset_code": f"VM-{candidate['id']}",
                    "name": candidate["vm_name"],
                    "management_ip": candidate_ip or existing_ip,
                    "cluster_name": candidate["cluster_name"],
                    "datastore_name": candidate["datastore_name"],
                    "vcenter_name": candidate["vcenter_name"],
                    "vcpu": candidate["vcpu"],
                    "memory_gb": candidate["memory_gb"],
                    "disk_gb": candidate["disk_gb"],
                    "storage_asset_id": primary_datastore_mapping.get("storage_asset_id") if primary_datastore_mapping else None,
                    "storage_backend": (primary_datastore_mapping.get("storage_backend") if primary_datastore_mapping else "") or infer_storage_backend(candidate["datastore_names"]),
                    "notes": f"CMDB vCenter 发现：{candidate['vcenter_name']} / {candidate['host_name']}".strip(),
                    "source_system": "cmdb-vcenter",
                    "source_ref": candidate["source_ref"],
                    "disks": enrich_disks_with_datastore_mapping_in_conn(conn, candidate["disks"], candidate["vcenter_name"]),
                }
                normalized = normalize_asset_payload(payload)
                if existing:
                    asset_id = int(existing["id"])
                    conn.execute(
                        text(
                            """
                            UPDATE cmdb_assets
                            SET name = :name, management_ip = :management_ip, cluster_name = :cluster_name,
                                datastore_name = :datastore_name, vcenter_name = :vcenter_name,
                                vcpu = :vcpu, memory_gb = :memory_gb, disk_gb = :disk_gb,
                                storage_backend = :storage_backend, notes = :notes,
                                source_system = :source_system, source_ref = :source_ref,
                                updated_at = :updated_at
                            WHERE id = :id
                            """
                        ),
                        {**normalized, "id": asset_id},
                    )
                    replace_vm_disks(conn, asset_id, payload["disks"], normalized)
                    updated += 1
                else:
                    asset_id = _insert_asset(conn, normalized)
                    replace_vm_disks(conn, asset_id, payload["disks"], normalized)
                    imported += 1
                conn.execute(
                    text(
                        """
                        UPDATE cmdb_vm_candidates
                        SET import_status = 'imported', imported_asset_id = :asset_id, updated_at = :updated_at
                        WHERE id = :id
                        """
                    ),
                    {"asset_id": asset_id, "id": candidate["id"], "updated_at": _now()},
                )
            except Exception as exc:
                skipped.append({"id": row["id"], "name": row["vm_name"], "reason": str(exc)})
    return {"imported": imported, "updated": updated, "skipped": skipped}


def find_asset_by_code(asset_code: str) -> dict | None:
    if not asset_code:
        return None
    init_cmdb_db()
    with engine().connect() as conn:
        row = conn.execute(text("SELECT * FROM cmdb_assets WHERE asset_code = :asset_code"), {"asset_code": asset_code}).mappings().first()
        return asset_to_dict(row) if row else None


def find_asset_by_name(name: str, asset_type: str = "") -> dict | None:
    if not name:
        return None
    init_cmdb_db()
    normalized_type = normalize_asset_type(asset_type, required=False)
    query = "SELECT * FROM cmdb_assets WHERE name = :name"
    values: dict[str, Any] = {"name": name}
    if normalized_type:
        query += " AND asset_type = :asset_type"
        values["asset_type"] = normalized_type
    with engine().connect() as conn:
        row = conn.execute(text(query), values).mappings().first()
        return asset_to_dict(row) if row else None


def find_duplicate_asset(payload: Mapping[str, Any]) -> dict | None:
    init_cmdb_db()
    asset_type = normalize_asset_type(payload.get("asset_type"), required=False)
    serial_number = _clean(payload.get("serial_number"))
    management_ip = _clean(payload.get("management_ip"))
    asset_code = _clean(payload.get("asset_code"))
    name = _clean(payload.get("name"))

    def with_type(query: str, values: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if asset_type:
            query += " AND asset_type = :asset_type"
            values["asset_type"] = asset_type
        return query, values

    candidates: list[tuple[str, dict[str, Any]]] = []
    if is_usable_serial_number(serial_number):
        candidates.append(
            with_type(
                "SELECT * FROM cmdb_assets WHERE LOWER(COALESCE(serial_number, '')) = :serial_number",
                {"serial_number": serial_number.lower()},
            )
        )
    if management_ip:
        candidates.append(
            with_type(
                "SELECT * FROM cmdb_assets WHERE LOWER(COALESCE(management_ip, '')) = :management_ip",
                {"management_ip": management_ip.lower()},
            )
        )
    if asset_code:
        candidates.append(("SELECT * FROM cmdb_assets WHERE asset_code = :asset_code", {"asset_code": asset_code}))
    if name:
        candidates.append(with_type("SELECT * FROM cmdb_assets WHERE name = :name", {"name": name}))

    with engine().connect() as conn:
        for query, values in candidates:
            row = conn.execute(text(query), values).mappings().first()
            if row:
                return asset_to_dict(row)
    return None


def cost_report(year: int | None = None) -> dict:
    init_cmdb_db()
    year = _int(year, current_year())
    assets = list_assets(year=year)
    counts = {key: 0 for key in ASSET_TYPE_LABELS}
    for asset in assets:
        counts[asset["asset_type"]] += 1
    asset_by_id = {item["id"]: item for item in assets}
    clusters = {item["name"]: item for item in list_clusters()}
    for asset in assets:
        if asset["asset_type"] == "host" and asset["cluster_name"] and asset["cluster_name"] not in clusters:
            clusters[asset["cluster_name"]] = default_cluster(asset["cluster_name"], has_vsan=False)
        if asset["asset_type"] == "vm" and asset["cluster_name"] and asset["cluster_name"] not in clusters:
            has_vsan = any(disk["backend_type"] == "vsan" for disk in asset.get("disks", []))
            clusters[asset["cluster_name"]] = default_cluster(asset["cluster_name"], has_vsan=has_vsan)

    ledger_maintenance_total = sum_cost(assets)
    source_maintenance_total = sum_cost(asset for asset in assets if asset["asset_type"] in PHYSICAL_COST_TYPES)
    virtual_direct_maintenance = sum_cost(asset for asset in assets if asset["asset_type"] in {"vm", "nas"})
    physical_direct = sum_cost(asset for asset in assets if asset["asset_type"] == "physical")
    host_direct = 0.0
    storage_direct = 0.0
    host_unassigned = 0.0
    direct_host_ids: set[int] = set()
    direct_storage_ids: set[int] = set()
    unassigned_host_ids: set[int] = set()
    host_cost_by_cluster: dict[str, float] = defaultdict(float)
    storage_cost_by_id: dict[int, float] = defaultdict(float)
    storage_assets: list[dict[str, Any]] = []
    for asset in assets:
        if asset["asset_type"] == "host":
            cost = maintenance_cost(asset)
            if is_direct_department_asset(asset):
                direct_host_ids.add(int(asset["id"]))
                host_direct += cost
            elif asset["cluster_name"]:
                host_cost_by_cluster[asset["cluster_name"]] += cost
            else:
                unassigned_host_ids.add(int(asset["id"]))
                host_unassigned += cost
        elif asset["asset_type"] == "storage":
            storage_assets.append(asset)

    vms = [asset for asset in assets if asset["asset_type"] == "vm"]
    nas_assets = [asset for asset in assets if asset["asset_type"] == "nas"]

    cpu_total_by_cluster: dict[str, float] = defaultdict(float)
    memory_total_by_cluster: dict[str, float] = defaultdict(float)
    vsan_total_by_cluster: dict[str, float] = defaultdict(float)
    storage_total_by_id: dict[int, float] = defaultdict(float)
    cluster_backend_usage: dict[str, set[str]] = defaultdict(set)
    vm_disks: dict[int, list[dict]] = {}

    for vm in vms:
        cluster_name = vm["cluster_name"]
        if cluster_name:
            cpu_total_by_cluster[cluster_name] += max(_float(vm["vcpu"]), 0)
            memory_total_by_cluster[cluster_name] += max(_float(vm["memory_gb"]), 0)
        disks = normalized_vm_disks(vm)
        vm_disks[vm["id"]] = disks
        for disk in disks:
            capacity = max(_float(disk["capacity_gb"]), 0)
            if disk["backend_type"] == "vsan":
                disk_cluster = disk["cluster_name"] or cluster_name
                if disk_cluster:
                    vsan_total_by_cluster[disk_cluster] += capacity
                    cluster_backend_usage[disk_cluster].add("vsan")
            elif disk.get("storage_asset_id"):
                storage_total_by_id[int(disk["storage_asset_id"])] += capacity
                if cluster_name:
                    cluster_backend_usage[cluster_name].add("storage")

    for nas in nas_assets:
        capacity = max(_float(nas["allocated_gb"]), 0)
        if nas["storage_backend"] == "vsan" and nas["cluster_name"]:
            vsan_total_by_cluster[nas["cluster_name"]] += capacity
            cluster_backend_usage[nas["cluster_name"]].add("vsan")
        elif nas.get("storage_asset_id"):
            storage_total_by_id[int(nas["storage_asset_id"])] += capacity
            if nas["cluster_name"]:
                cluster_backend_usage[nas["cluster_name"]].add("storage")

    for asset in storage_assets:
        cost = maintenance_cost(asset)
        storage_id = int(asset["id"])
        if is_direct_department_asset(asset) and storage_total_by_id.get(storage_id, 0) <= 0:
            direct_storage_ids.add(storage_id)
            storage_direct += cost
        else:
            storage_cost_by_id[storage_id] += cost

    report_assets: dict[int, dict[str, Any]] = {}
    departments: dict[str, dict[str, Any]] = {}
    configured_departments = [
        _clean(item)
        for item in category_names("departments")
        if _clean(item) and not is_shared_vm_department(item)
    ]
    valid_departments = set(configured_departments)
    for department in configured_departments:
        department_cost_row(departments, department)
    cluster_rows: dict[str, dict[str, Any]] = {}
    storage_rows: dict[int, dict[str, Any]] = {}

    def asset_cost_row(asset: dict) -> dict:
        row = report_assets.get(asset["id"])
        if not row:
            row = {
                "id": asset["id"],
                "name": asset["name"],
                "asset_code": asset["asset_code"],
                "asset_type": asset["asset_type"],
                "asset_type_label": asset["asset_type_label"],
                "department": asset["department"] or "未归属",
                "direct_cost": 0.0,
                "cpu_cost": 0.0,
                "memory_cost": 0.0,
                "compute_cost": 0.0,
                "vsan_cost": 0.0,
                "external_storage_cost": 0.0,
                "storage_cost": 0.0,
                "total_cost": 0.0,
                "cost_shares": asset.get("cost_shares", []),
                "notes": [],
            }
            report_assets[asset["id"]] = row
        return row

    def report_department(department: str) -> str:
        cleaned = _clean(department)
        if is_shared_vm_department(cleaned):
            return "未归属"
        if valid_departments and cleaned not in valid_departments:
            return "未归属"
        return cleaned or "未归属"

    def dept_row(department: str) -> dict:
        return department_cost_row(departments, report_department(department))

    def add_report_department_cost(asset: Mapping[str, Any], asset_key: str, amount: float) -> None:
        if amount <= 0:
            return
        for department, ratio in vm_cost_share_targets(asset):
            dept = department_cost_row(departments, report_department(department))
            dept_amount = amount * ratio
            dept[asset_key] += dept_amount
            dept["total_cost"] += dept_amount

    for asset in assets:
        if asset["asset_type"] == "physical":
            cost = maintenance_cost(asset)
            row = asset_cost_row(asset)
            row["direct_cost"] += cost
            row["total_cost"] += cost
            dept = dept_row(asset["department"])
            dept["physical_cost"] += cost
            dept["total_cost"] += cost
            dept["physical_count"] += 1
        elif asset["asset_type"] == "host" and int(asset["id"]) in direct_host_ids:
            cost = maintenance_cost(asset)
            row = asset_cost_row(asset)
            row["direct_cost"] += cost
            row["total_cost"] += cost
            dept = dept_row(asset["department"])
            dept["host_cost"] += cost
            dept["total_cost"] += cost
            dept["host_count"] += 1
        elif asset["asset_type"] == "host" and int(asset["id"]) in unassigned_host_ids:
            cost = maintenance_cost(asset)
            row = asset_cost_row(asset)
            row["direct_cost"] += cost
            row["total_cost"] += cost
            dept = department_cost_row(departments, "未归属")
            dept["host_cost"] += cost
            dept["total_cost"] += cost
            dept["host_count"] += 1
        elif asset["asset_type"] == "storage" and int(asset["id"]) in direct_storage_ids:
            cost = maintenance_cost(asset)
            row = asset_cost_row(asset)
            row["direct_cost"] += cost
            row["total_cost"] += cost
            dept = dept_row(asset["department"])
            dept["dedicated_storage_cost"] += cost
            dept["total_cost"] += cost
            dept["storage_count"] += 1
        elif asset["asset_type"] == "vm":
            dept_row(asset["department"])["vm_count"] += 1
        elif asset["asset_type"] == "nas":
            dept_row(asset["department"])["nas_count"] += 1

    for cluster_name, host_cost in host_cost_by_cluster.items():
        cluster = clusters.get(cluster_name) or default_cluster(cluster_name)
        parts = cluster_cost_parts(host_cost, cluster)
        row = {
            "cluster_name": cluster_name,
            "has_vsan": bool(cluster.get("has_vsan")),
            "cpu_weight": parts["cpu_weight"],
            "memory_weight": parts["memory_weight"],
            "vsan_weight": parts["vsan_weight"],
            "storage_mode": cluster_storage_mode(cluster_name, cluster, cluster_backend_usage),
            "storage_backends": sorted(cluster_backend_usage.get(cluster_name, set())),
            "is_mixed_storage": cluster_storage_mode(cluster_name, cluster, cluster_backend_usage) == "mixed",
            "host_cost": round_money(host_cost),
            "cpu_pool": round_money(parts["cpu"]),
            "memory_pool": round_money(parts["memory"]),
            "vsan_pool": round_money(parts["vsan"]),
            "cpu_allocated": 0.0,
            "memory_allocated": 0.0,
            "vsan_allocated": 0.0,
            "cpu_denominator": round_quantity(cpu_total_by_cluster.get(cluster_name, 0)),
            "memory_denominator": round_quantity(memory_total_by_cluster.get(cluster_name, 0)),
            "vsan_denominator": round_quantity(vsan_total_by_cluster.get(cluster_name, 0)),
        }
        cluster_rows[cluster_name] = row

    for storage_id, storage_cost in storage_cost_by_id.items():
        storage = asset_by_id.get(storage_id, {})
        storage_rows[storage_id] = {
            "storage_id": storage_id,
            "storage_name": storage.get("name", f"Storage #{storage_id}"),
            "storage_cost": round_money(storage_cost),
            "allocated_gb": round_quantity(storage_total_by_id.get(storage_id, 0)),
            "cluster_allocations": {},
            "allocated_cost": 0.0,
            "unallocated_cost": 0.0,
        }

    for vm in vms:
        cluster_name = vm["cluster_name"]
        if cluster_name and cluster_name in cluster_rows:
            cluster = clusters.get(cluster_name) or default_cluster(cluster_name)
            parts = cluster_cost_parts(host_cost_by_cluster[cluster_name], cluster)
            row = asset_cost_row(vm)
            cpu_total = cpu_total_by_cluster.get(cluster_name, 0)
            memory_total = memory_total_by_cluster.get(cluster_name, 0)
            if cpu_total > 0 and vm["vcpu"] > 0:
                amount = parts["cpu"] * vm["vcpu"] / cpu_total
                row["cpu_cost"] += amount
                row["compute_cost"] += amount
                row["total_cost"] += amount
                add_report_department_cost(vm, "vm_compute_cost", amount)
                cluster_rows[cluster_name]["cpu_allocated"] += amount
            if memory_total > 0 and vm["memory_gb"] > 0:
                amount = parts["memory"] * vm["memory_gb"] / memory_total
                row["memory_cost"] += amount
                row["compute_cost"] += amount
                row["total_cost"] += amount
                add_report_department_cost(vm, "vm_compute_cost", amount)
                cluster_rows[cluster_name]["memory_allocated"] += amount

        for disk in vm_disks.get(vm["id"], []):
            add_storage_share(
                asset=vm,
                capacity=max(_float(disk["capacity_gb"]), 0),
                backend_type=disk["backend_type"],
                cluster_name=disk["cluster_name"] or vm["cluster_name"],
                storage_asset_id=disk.get("storage_asset_id"),
                asset_key="vm_storage_cost",
                report_assets=report_assets,
                departments=departments,
                cluster_rows=cluster_rows,
                storage_rows=storage_rows,
                clusters=clusters,
                host_cost_by_cluster=host_cost_by_cluster,
                storage_cost_by_id=storage_cost_by_id,
                vsan_total_by_cluster=vsan_total_by_cluster,
                storage_total_by_id=storage_total_by_id,
                add_department_cost_fn=add_report_department_cost,
            )

    for nas in nas_assets:
        add_storage_share(
            asset=nas,
            capacity=max(_float(nas["allocated_gb"]), 0),
            backend_type=nas["storage_backend"],
            cluster_name=nas["cluster_name"],
            storage_asset_id=nas.get("storage_asset_id"),
            asset_key="nas_storage_cost",
            report_assets=report_assets,
            departments=departments,
            cluster_rows=cluster_rows,
            storage_rows=storage_rows,
            clusters=clusters,
            host_cost_by_cluster=host_cost_by_cluster,
            storage_cost_by_id=storage_cost_by_id,
            vsan_total_by_cluster=vsan_total_by_cluster,
            storage_total_by_id=storage_total_by_id,
            add_department_cost_fn=add_report_department_cost,
        )

    unallocated_items: list[dict[str, Any]] = []
    pending_manual_cost = 0.0

    def record_unallocated(source_type: str, source_name: str, cost_type: str, amount: float, reason: str, action: str, department_key: str) -> None:
        amount = round_money(amount)
        if amount <= 0:
            return
        unallocated_items.append(
            {
                "source_type": source_type,
                "source_name": source_name,
                "cost_type": cost_type,
                "amount": amount,
                "reason": reason,
                "action": action,
            }
        )
        dept = department_cost_row(departments, "未归属")
        dept[department_key] += amount
        dept["total_cost"] += amount

    def record_pending_only(source_type: str, source_name: str, cost_type: str, amount: float, reason: str, action: str) -> None:
        nonlocal pending_manual_cost
        amount = round_money(amount)
        if amount <= 0:
            return
        pending_manual_cost += amount
        unallocated_items.append(
            {
                "source_type": source_type,
                "source_name": source_name,
                "cost_type": cost_type,
                "amount": amount,
                "reason": reason,
                "action": action,
            }
        )

    for asset in assets:
        cost = maintenance_cost(asset)
        if cost <= 0:
            continue
        if asset["asset_type"] == "host" and int(asset["id"]) in unassigned_host_ids:
            record_pending_only(
                "host",
                asset["name"],
                "宿主机",
                cost,
                "宿主机有年维保费用，但没有所属部门，也没有配置所属集群",
                "补部门或集群",
            )
        elif asset["asset_type"] in {"vm", "nas"}:
            row = asset_cost_row(asset)
            row["direct_cost"] += cost
            row["total_cost"] += cost
            dept = department_cost_row(departments, "未归属")
            if asset["asset_type"] == "vm":
                dept["vm_compute_cost"] += cost
            else:
                dept["nas_storage_cost"] += cost
            dept["total_cost"] += cost
            record_pending_only(
                asset["asset_type"],
                asset["name"],
                "虚拟资产台账年维保",
                cost,
                "VM/NAS 存在台账年维保费用",
                "清空或确认",
            )

    for row in cluster_rows.values():
        cpu_allocated = row["cpu_allocated"]
        memory_allocated = row["memory_allocated"]
        vsan_allocated = row["vsan_allocated"]
        row["cpu_allocated"] = round_money(cpu_allocated)
        row["memory_allocated"] = round_money(memory_allocated)
        row["vsan_allocated"] = round_money(vsan_allocated)
        row["cpu_unallocated"] = round_money(max(_float(row["cpu_pool"]) - cpu_allocated, 0))
        row["memory_unallocated"] = round_money(max(_float(row["memory_pool"]) - memory_allocated, 0))
        row["vsan_unallocated"] = round_money(max(_float(row["vsan_pool"]) - vsan_allocated, 0))
        row["unallocated_cost"] = round_money(row["cpu_unallocated"] + row["memory_unallocated"] + row["vsan_unallocated"])
        if row["cpu_unallocated"] > 0:
            reason = "集群有宿主机 CPU 费用，但没有可分摊的 VM vCPU 分母" if row["cpu_denominator"] <= 0 else "CPU 费用分摊后仍有待处理余额"
            record_unallocated("cluster", row["cluster_name"], "CPU", row["cpu_unallocated"], reason, "检查VM资源", "vm_compute_cost")
        if row["memory_unallocated"] > 0:
            reason = "集群有宿主机内存费用，但没有可分摊的 VM 内存分母" if row["memory_denominator"] <= 0 else "内存费用分摊后仍有待处理余额"
            record_unallocated("cluster", row["cluster_name"], "内存", row["memory_unallocated"], reason, "检查VM内存", "vm_compute_cost")
        if row["vsan_unallocated"] > 0:
            reason = "集群启用了 vSAN 费用池，但没有可分摊的 vSAN 磁盘分母" if row["vsan_denominator"] <= 0 else "vSAN 费用分摊后仍有待处理余额"
            record_unallocated("cluster", row["cluster_name"], "vSAN", row["vsan_unallocated"], reason, "检查Datastore", "vm_storage_cost")
    for row in storage_rows.values():
        allocations = row.get("cluster_allocations") or {}
        row["cluster_allocations"] = [
            {"cluster_name": name, "allocated_gb": round_quantity(value)}
            for name, value in sorted(allocations.items(), key=lambda item: item[0])
            if round_quantity(value) > 0
        ]
        row["allocated_cost"] = round_money(row["allocated_cost"])
        row["unallocated_cost"] = round_money(max(row["storage_cost"] - row["allocated_cost"], 0))
        if row["unallocated_cost"] > 0:
            reason = "专业存储有维保费用，但没有 VM/NAS 通过 Datastore 映射到该存储" if row["allocated_gb"] <= 0 else "专业存储费用分摊后仍有待处理余额"
            record_unallocated("storage", row["storage_name"], "专业存储", row["unallocated_cost"], reason, "检查映射关系", "vm_storage_cost")
    for row in report_assets.values():
        row["direct_cost"] = round_money(row["direct_cost"])
        row["cpu_cost"] = round_money(row["cpu_cost"])
        row["memory_cost"] = round_money(row["memory_cost"])
        row["compute_cost"] = round_money(row["compute_cost"])
        row["vsan_cost"] = round_money(row["vsan_cost"])
        row["external_storage_cost"] = round_money(row["external_storage_cost"])
        row["storage_cost"] = round_money(row["storage_cost"])
        row["total_cost"] = round_money(row["total_cost"])
    for row in departments.values():
        for key in ("physical_cost", "host_cost", "dedicated_storage_cost", "vm_compute_cost", "vm_storage_cost", "nas_storage_cost", "total_cost"):
            row[key] = round_money(row[key])
        row["vm_cost"] = row["vm_compute_cost"]
        row["storage_cost"] = round_money(row["vm_storage_cost"] + row["nas_storage_cost"])

    unallocated_cost = sum(row["unallocated_cost"] for row in cluster_rows.values()) + sum(row["unallocated_cost"] for row in storage_rows.values()) + pending_manual_cost
    allocated_cost = max(ledger_maintenance_total - unallocated_cost, 0)
    total_physical_pool = ledger_maintenance_total
    department_totals = department_cost_totals(departments.values())

    return {
        "year": year,
        "counts": counts,
        "totals": {
            "physical_direct_cost": round_money(physical_direct),
            "host_direct_cost": round_money(host_direct),
            "host_unassigned_cost": round_money(host_unassigned),
            "dedicated_storage_direct_cost": round_money(storage_direct),
            "cluster_host_cost": round_money(sum(host_cost_by_cluster.values())),
            "storage_cost": round_money(sum(storage_cost_by_id.values())),
            "source_maintenance_cost": round_money(source_maintenance_total),
            "virtual_direct_maintenance_cost": round_money(virtual_direct_maintenance),
            "ledger_maintenance_cost": round_money(ledger_maintenance_total),
            "physical_pool_cost": round_money(total_physical_pool),
            "allocated_cost": round_money(allocated_cost),
            "unallocated_cost": round_money(unallocated_cost),
        },
        "department_totals": department_totals,
        "unallocated_items": sorted(unallocated_items, key=lambda item: item["amount"], reverse=True),
        "departments": sorted(departments.values(), key=lambda item: item["total_cost"], reverse=True),
        "assets": sorted(report_assets.values(), key=lambda item: item["total_cost"], reverse=True),
        "clusters": sorted(cluster_rows.values(), key=lambda item: item["cluster_name"]),
        "storages": sorted(storage_rows.values(), key=lambda item: item["storage_name"]),
    }


def department_cost_row(departments: dict[str, dict[str, Any]], department: str) -> dict:
    key = department or "未归属"
    row = departments.get(key)
    if not row:
        row = {
            "department": key,
            "physical_cost": 0.0,
            "host_cost": 0.0,
            "dedicated_storage_cost": 0.0,
            "vm_compute_cost": 0.0,
            "vm_storage_cost": 0.0,
            "nas_storage_cost": 0.0,
            "total_cost": 0.0,
            "physical_count": 0,
            "host_count": 0,
            "storage_count": 0,
            "vm_count": 0,
            "nas_count": 0,
        }
        departments[key] = row
    return row


def department_cost_totals(rows: Iterable[Mapping[str, Any]]) -> dict[str, float]:
    totals = {
        "physical_cost": 0.0,
        "host_cost": 0.0,
        "dedicated_storage_cost": 0.0,
        "vm_cost": 0.0,
        "storage_cost": 0.0,
        "total_cost": 0.0,
    }
    for row in rows:
        totals["physical_cost"] += _float(row.get("physical_cost"))
        totals["host_cost"] += _float(row.get("host_cost"))
        totals["dedicated_storage_cost"] += _float(row.get("dedicated_storage_cost"))
        totals["vm_cost"] += _float(row.get("vm_cost", row.get("vm_compute_cost")))
        totals["storage_cost"] += _float(row.get("storage_cost", _float(row.get("vm_storage_cost")) + _float(row.get("nas_storage_cost"))))
        totals["total_cost"] += _float(row.get("total_cost"))
    return {key: round_money(value) for key, value in totals.items()}


def is_direct_department_asset(asset: Mapping[str, Any]) -> bool:
    department = _clean(asset.get("department"))
    return bool(department and department != "未归属" and not is_shared_vm_department(department))


def add_department_cost(departments: dict[str, dict[str, Any]], asset: Mapping[str, Any], asset_key: str, amount: float) -> None:
    if amount <= 0:
        return
    for department, ratio in vm_cost_share_targets(asset):
        dept = department_cost_row(departments, department)
        dept_amount = amount * ratio
        dept[asset_key] += dept_amount
        dept["total_cost"] += dept_amount


def add_storage_share(
    *,
    asset: dict,
    capacity: float,
    backend_type: str,
    cluster_name: str,
    storage_asset_id: Any,
    asset_key: str,
    report_assets: dict[int, dict],
    departments: dict[str, dict],
    cluster_rows: dict[str, dict],
    storage_rows: dict[int, dict],
    clusters: dict[str, dict],
    host_cost_by_cluster: dict[str, float],
    storage_cost_by_id: dict[int, float],
    vsan_total_by_cluster: dict[str, float],
    storage_total_by_id: dict[int, float],
    add_department_cost_fn=None,
) -> None:
    if capacity <= 0:
        return
    amount = 0.0
    if backend_type == "vsan" and cluster_name:
        cluster = clusters.get(cluster_name) or default_cluster(cluster_name, has_vsan=True)
        parts = cluster_cost_parts(host_cost_by_cluster.get(cluster_name, 0), cluster)
        denominator = vsan_total_by_cluster.get(cluster_name, 0)
        if denominator > 0:
            amount = parts["vsan"] * capacity / denominator
            if cluster_name in cluster_rows:
                cluster_rows[cluster_name]["vsan_allocated"] += amount
    elif storage_asset_id:
        storage_id = int(storage_asset_id)
        denominator = storage_total_by_id.get(storage_id, 0)
        if denominator > 0:
            amount = storage_cost_by_id.get(storage_id, 0) * capacity / denominator
            if storage_id in storage_rows:
                storage_rows[storage_id]["allocated_cost"] += amount
                allocation_key = cluster_name or "未配置集群"
                allocations = storage_rows[storage_id].setdefault("cluster_allocations", {})
                allocations[allocation_key] = allocations.get(allocation_key, 0) + capacity
    if amount <= 0:
        return
    asset_row = report_assets.setdefault(
        asset["id"],
        {
            "id": asset["id"],
            "name": asset["name"],
            "asset_code": asset["asset_code"],
            "asset_type": asset["asset_type"],
            "asset_type_label": asset["asset_type_label"],
            "department": asset["department"] or "未归属",
            "direct_cost": 0.0,
            "cpu_cost": 0.0,
            "memory_cost": 0.0,
            "compute_cost": 0.0,
            "vsan_cost": 0.0,
            "external_storage_cost": 0.0,
            "storage_cost": 0.0,
            "total_cost": 0.0,
            "cost_shares": asset.get("cost_shares", []),
            "notes": [],
        },
    )
    if backend_type == "vsan":
        asset_row["vsan_cost"] += amount
    else:
        asset_row["external_storage_cost"] += amount
    asset_row["storage_cost"] += amount
    asset_row["total_cost"] += amount
    if add_department_cost_fn:
        add_department_cost_fn(asset, asset_key, amount)
    else:
        add_department_cost(departments, asset, asset_key, amount)


def cluster_cost_parts(host_cost: float, cluster: Mapping[str, Any]) -> dict[str, float]:
    has_vsan = bool(cluster.get("has_vsan"))
    cpu = max(_float(cluster.get("cpu_weight"), 30 if has_vsan else 40), 0)
    memory = max(_float(cluster.get("memory_weight"), 40 if has_vsan else 60), 0)
    vsan = max(_float(cluster.get("vsan_weight"), 30 if has_vsan else 0), 0) if has_vsan else 0
    total = cpu + memory + vsan
    if total <= 0:
        cpu, memory, vsan = (30, 40, 30) if has_vsan else (40, 60, 0)
        total = cpu + memory + vsan
    return {
        "cpu": host_cost * cpu / total,
        "memory": host_cost * memory / total,
        "vsan": host_cost * vsan / total,
        "cpu_weight": cpu,
        "memory_weight": memory,
        "vsan_weight": vsan,
    }


def cluster_storage_mode(cluster_name: str, cluster: Mapping[str, Any], usage: Mapping[str, set[str]]) -> str:
    backends = set(usage.get(cluster_name, set()))
    if bool(cluster.get("has_vsan")):
        backends.add("vsan")
    if {"vsan", "storage"}.issubset(backends):
        return "mixed"
    if "vsan" in backends:
        return "vsan"
    if "storage" in backends:
        return "storage"
    return "vsan" if bool(cluster.get("has_vsan")) else "storage"


def default_cluster(name: str, has_vsan: bool = False) -> dict:
    return {
        "id": None,
        "name": name,
        "department": "",
        "has_vsan": bool(has_vsan),
        "cpu_weight": 30 if has_vsan else 40,
        "memory_weight": 40 if has_vsan else 60,
        "vsan_weight": 30 if has_vsan else 0,
        "notes": "",
    }


def normalized_vm_disks(vm: Mapping[str, Any]) -> list[dict]:
    disks = list(vm.get("disks") or [])
    if disks:
        return enrich_disks_with_datastore_mapping(disks, _clean(vm.get("vcenter_name")))
    capacity = _float(vm.get("disk_gb"))
    if capacity <= 0:
        return []
    mapping = find_datastore_mapping(vm.get("datastore_name"), vm.get("vcenter_name"))
    mapped_backend = normalize_backend(mapping.get("storage_backend")) if mapping else normalize_backend(vm.get("storage_backend"))
    mapped_storage_id = None if mapped_backend == "vsan" else ((mapping.get("storage_asset_id") if mapping else None) or vm.get("storage_asset_id"))
    mapped_cluster_name = (mapping.get("cluster_name") if mapping and mapped_backend == "vsan" else "") or vm.get("cluster_name", "")
    return [
        {
            "id": None,
            "asset_id": vm["id"],
            "label": "Disk 1",
            "capacity_gb": capacity,
            "backend_type": mapped_backend,
            "storage_asset_id": mapped_storage_id,
            "cluster_name": mapped_cluster_name,
            "datastore_name": vm.get("datastore_name", ""),
        }
    ]


def replace_vm_disks(conn, asset_id: int, disks: Any, asset_values: Mapping[str, Any]) -> None:
    conn.execute(text("DELETE FROM cmdb_vm_disks WHERE asset_id = :asset_id"), {"asset_id": asset_id})
    rows = []
    if isinstance(disks, list):
        rows = disks
    elif _float(asset_values.get("disk_gb")) > 0:
        rows = [
            {
                "label": "Disk 1",
                "capacity_gb": asset_values.get("disk_gb"),
                "backend_type": asset_values.get("storage_backend") or "storage",
                "storage_asset_id": asset_values.get("storage_asset_id"),
                "cluster_name": asset_values.get("cluster_name"),
                "datastore_name": asset_values.get("datastore_name"),
            }
        ]
    for index, raw in enumerate(rows, start=1):
        capacity = _float(raw.get("capacity_gb") if isinstance(raw, Mapping) else 0)
        if capacity <= 0:
            continue
        datastore_name = _clean(raw.get("datastore_name") if isinstance(raw, Mapping) else "") or _clean(asset_values.get("datastore_name"))
        vcenter_name = _clean(asset_values.get("vcenter_name"))
        mapping = find_datastore_mapping_in_conn(conn, datastore_name, vcenter_name)
        mapped_storage_id = mapping.get("storage_asset_id") if mapping else None
        mapped_backend = normalize_backend(mapping.get("storage_backend")) if mapping else ""
        values = {
            "asset_id": asset_id,
            "label": _clean(raw.get("label") if isinstance(raw, Mapping) else "") or f"Disk {index}",
            "capacity_gb": capacity,
            "backend_type": mapped_backend or normalize_backend(raw.get("backend_type") if isinstance(raw, Mapping) else ""),
            "storage_asset_id": None if mapped_backend == "vsan" else (mapped_storage_id or _optional_int(raw.get("storage_asset_id") if isinstance(raw, Mapping) else None)),
            "cluster_name": (mapping.get("cluster_name") if mapping and mapped_backend == "vsan" else "") or _clean(raw.get("cluster_name") if isinstance(raw, Mapping) else "") or _clean(asset_values.get("cluster_name")),
            "datastore_name": datastore_name,
            "now": _now(),
        }
        _insert_row(
            conn,
            """
            INSERT INTO cmdb_vm_disks
                (asset_id, label, capacity_gb, backend_type, storage_asset_id, cluster_name, datastore_name, created_at, updated_at)
            VALUES
                (:asset_id, :label, :capacity_gb, :backend_type, :storage_asset_id, :cluster_name, :datastore_name, :now, :now)
            """,
            values,
        )


def disks_by_asset_id(conn, asset_ids: list[int]) -> dict[int, list[dict]]:
    if not asset_ids:
        return {}
    placeholders = ", ".join(f":id{i}" for i, _ in enumerate(asset_ids))
    values = {f"id{i}": asset_id for i, asset_id in enumerate(asset_ids)}
    rows = conn.execute(
        text(f"SELECT * FROM cmdb_vm_disks WHERE asset_id IN ({placeholders}) ORDER BY id ASC"),
        values,
    ).mappings().all()
    grouped: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[int(row["asset_id"])].append(vm_disk_to_dict(row))
    return grouped


def vm_cost_shares_by_asset_id(conn, asset_ids: list[int]) -> dict[int, list[dict]]:
    if not asset_ids:
        return {}
    placeholders = ", ".join(f":id{i}" for i, _ in enumerate(asset_ids))
    values = {f"id{i}": asset_id for i, asset_id in enumerate(asset_ids)}
    rows = conn.execute(
        text(f"SELECT * FROM cmdb_vm_cost_shares WHERE asset_id IN ({placeholders}) ORDER BY department ASC"),
        values,
    ).mappings().all()
    grouped: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[int(row["asset_id"])].append(vm_cost_share_to_dict(row))
    return grouped


def replace_vm_cost_shares(conn, asset_id: int, rows: Any, department: str = "") -> None:
    conn.execute(text("DELETE FROM cmdb_vm_cost_shares WHERE asset_id = :asset_id"), {"asset_id": asset_id})
    shares = normalize_vm_cost_shares(rows, department)
    for share in shares:
        _insert_row(
            conn,
            """
            INSERT INTO cmdb_vm_cost_shares
                (asset_id, department, ratio_percent, created_at, updated_at)
            VALUES
                (:asset_id, :department, :ratio_percent, :now, :now)
            """,
            {"asset_id": asset_id, "department": share["department"], "ratio_percent": share["ratio_percent"], "now": _now()},
        )


def save_vm_cost_shares(asset_id: int, rows: Any) -> dict:
    init_cmdb_db()
    with engine().begin() as conn:
        asset = conn.execute(text("SELECT * FROM cmdb_assets WHERE id = :id"), {"id": asset_id}).mappings().first()
        if not asset:
            raise LookupError("asset not found")
        if asset["asset_type"] != "vm":
            raise ValueError("only virtual machines can have cost shares")
        if not is_shared_vm_department(asset["department"]):
            raise ValueError(f"只有部门为{SHARED_VM_DEPARTMENT}的虚拟机可以配置成本分摊")
        replace_vm_cost_shares(conn, asset_id, rows, asset["department"])
        shares = vm_cost_shares_by_asset_id(conn, [asset_id]).get(asset_id, [])
    return {"asset_id": asset_id, "cost_shares": shares}


def normalize_vm_cost_shares(rows: Any, department: str = "") -> list[dict]:
    if not rows:
        return []
    if not is_shared_vm_department(department):
        return []
    normalized: dict[str, float] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        target_department = _clean(row.get("department"))
        ratio = _float(row.get("ratio_percent", row.get("ratio", row.get("percent"))))
        if not target_department or ratio <= 0:
            continue
        normalized[target_department] = normalized.get(target_department, 0.0) + ratio
    shares = [{"department": key, "ratio_percent": round_quantity(value)} for key, value in normalized.items()]
    total = sum(item["ratio_percent"] for item in shares)
    if shares and abs(total - 100) > 0.01:
        raise ValueError("VM cost share ratios must total 100%")
    return shares


def normalize_asset_payload(payload: Mapping[str, Any]) -> dict:
    asset_type = normalize_asset_type(payload.get("asset_type"))
    name = _clean(payload.get("name"))
    if not name:
        raise ValueError("asset name is required")
    return {
        "asset_type": asset_type,
        "asset_code": _clean(payload.get("asset_code")),
        "name": name,
        "department": _clean(payload.get("department")),
        "owner": _clean(payload.get("owner")),
        "business_system": _clean(payload.get("business_system")),
        "model": _clean(payload.get("model")),
        "serial_number": _clean(payload.get("serial_number")),
        "management_ip": _clean(payload.get("management_ip")),
        "location": _clean(payload.get("location")),
        "cluster_name": _clean(payload.get("cluster_name")),
        "storage_asset_id": _optional_int(payload.get("storage_asset_id")),
        "storage_backend": normalize_backend(payload.get("storage_backend")),
        "datastore_name": _clean(payload.get("datastore_name")),
        "vcenter_name": _clean(payload.get("vcenter_name")),
        "vcpu": _float(payload.get("vcpu")),
        "memory_gb": _float(payload.get("memory_gb")),
        "disk_gb": _float(payload.get("disk_gb")),
        "allocated_gb": _float(payload.get("allocated_gb")),
        "nas_path": _clean(payload.get("nas_path")),
        "notes": _clean(payload.get("notes")),
        "source_system": _clean(payload.get("source_system")),
        "source_ref": _clean(payload.get("source_ref")),
        "created_at": _now(),
        "updated_at": _now(),
    }


def normalize_asset_type(value: Any, required: bool = True) -> str:
    raw = _clean(value)
    if not raw and not required:
        return ""
    normalized = TYPE_ALIASES.get(raw, TYPE_ALIASES.get(raw.lower(), raw.lower()))
    if normalized not in ASSET_TYPES:
        raise ValueError("asset_type must be physical, host, storage, vm, or nas")
    return normalized


def normalize_backend(value: Any) -> str:
    raw = _clean(value).lower()
    if raw in {"vsan", "v-san", "虚拟存储"}:
        return "vsan"
    return "storage"


def _insert_asset(conn, values: Mapping[str, Any]) -> int:
    return _insert_row(
        conn,
        """
        INSERT INTO cmdb_assets
            (asset_type, asset_code, name, department, owner, business_system, model, serial_number,
             management_ip, location, cluster_name, storage_asset_id, storage_backend, datastore_name,
             vcenter_name, vcpu, memory_gb, disk_gb, allocated_gb, nas_path, notes, source_system,
             source_ref, created_at, updated_at)
        VALUES
            (:asset_type, :asset_code, :name, :department, :owner, :business_system, :model, :serial_number,
             :management_ip, :location, :cluster_name, :storage_asset_id, :storage_backend, :datastore_name,
             :vcenter_name, :vcpu, :memory_gb, :disk_gb, :allocated_gb, :nas_path, :notes, :source_system,
             :source_ref, :created_at, :updated_at)
        """,
        values,
    )


def _insert_row(conn, sql: str, values: Mapping[str, Any]) -> int:
    if is_postgres():
        result = conn.execute(text(f"{sql} RETURNING id"), dict(values))
        return int(result.scalar_one())
    result = conn.execute(text(sql), dict(values))
    return int(result.lastrowid)


def _ensure_unique_asset_code(conn, asset_code: str, current_id: int | None = None) -> None:
    if not asset_code:
        return
    row = conn.execute(text("SELECT id FROM cmdb_assets WHERE asset_code = :asset_code"), {"asset_code": asset_code}).mappings().first()
    if row and int(row["id"]) != int(current_id or 0):
        raise ValueError("asset_code already exists")


def _sync_embedded_maintenance(conn, asset_id: int, payload: Mapping[str, Any]) -> None:
    if "annual_maintenance_cost" not in payload and "maintenance_cost" not in payload:
        return
    year = _int(payload.get("maintenance_year") or payload.get("year"), current_year())
    cost = _float(payload.get("annual_maintenance_cost", payload.get("maintenance_cost")))
    conn.execute(
        text(
            """
            INSERT INTO cmdb_maintenance_costs
                (asset_id, year, annual_cost, vendor, start_date, end_date, note, created_at, updated_at)
            VALUES
                (:asset_id, :year, :annual_cost, :vendor, :start_date, :end_date, :note, :now, :now)
            ON CONFLICT(asset_id, year) DO UPDATE SET
                annual_cost = excluded.annual_cost,
                vendor = excluded.vendor,
                start_date = excluded.start_date,
                end_date = excluded.end_date,
                note = excluded.note,
                updated_at = excluded.updated_at
            """
        ),
        {
            "asset_id": asset_id,
            "year": year,
            "annual_cost": cost,
            "vendor": _clean(payload.get("maintenance_vendor")),
            "start_date": _clean(payload.get("maintenance_start")),
            "end_date": _clean(payload.get("maintenance_end")),
            "note": _clean(payload.get("maintenance_note")),
            "now": _now(),
        },
    )


def sum_cost(items: Iterable[Mapping[str, Any]]) -> float:
    return sum(maintenance_cost(item) for item in items)


def maintenance_cost(asset: Mapping[str, Any]) -> float:
    return _float(asset.get("annual_maintenance_cost"))


def asset_to_dict(row: Mapping[str, Any], include_maintenance: bool = False, year: int | None = None) -> dict:
    item = {
        "id": int(row["id"]),
        "asset_type": row["asset_type"],
        "asset_type_label": ASSET_TYPE_LABELS.get(row["asset_type"], row["asset_type"]),
        "asset_code": row["asset_code"] or "",
        "name": row["name"] or "",
        "department": row["department"] or "",
        "owner": row["owner"] or "",
        "business_system": row["business_system"] or "",
        "model": row["model"] or "",
        "serial_number": row["serial_number"] or "",
        "management_ip": row["management_ip"] or "",
        "location": row["location"] or "",
        "cluster_name": row["cluster_name"] or "",
        "storage_asset_id": row["storage_asset_id"],
        "storage_backend": row["storage_backend"] or "storage",
        "datastore_name": row["datastore_name"] or "",
        "vcenter_name": row["vcenter_name"] or "",
        "vcpu": _float(row["vcpu"]),
        "memory_gb": _float(row["memory_gb"]),
        "disk_gb": _float(row["disk_gb"]),
        "allocated_gb": _float(row["allocated_gb"]),
        "nas_path": row["nas_path"] or "",
        "notes": row["notes"] or "",
        "source_system": row["source_system"] or "",
        "source_ref": row["source_ref"] or "",
        "discovery_status": "",
        "discovery_status_label": "",
        "discovery_power_state": "",
        "discovery_host_name": "",
        "discovery_last_seen_at": "",
        "discovery_last_scan_at": "",
        "cost_shares": [],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if row["asset_type"] == "vm" and row["source_system"] == "cmdb-vcenter":
        import_status = _clean(row.get("discovery_import_status") if hasattr(row, "get") else "")
        item["discovery_power_state"] = _clean(row.get("discovery_power_state") if hasattr(row, "get") else "")
        item["discovery_host_name"] = _clean(row.get("discovery_host_name") if hasattr(row, "get") else "")
        item["discovery_last_seen_at"] = _clean(row.get("discovery_last_seen_at") if hasattr(row, "get") else "")
        item["discovery_last_scan_at"] = _clean(row.get("discovery_last_scan_at") if hasattr(row, "get") else "")
        if import_status == "missing":
            item["discovery_status"] = "missing"
            item["discovery_status_label"] = "vCenter 未发现"
        elif import_status:
            item["discovery_status"] = "seen"
            item["discovery_status_label"] = "vCenter 已发现"
        else:
            item["discovery_status"] = "unknown"
            item["discovery_status_label"] = "未对接发现"
    if include_maintenance:
        item["maintenance_year"] = year or current_year()
        item["annual_maintenance_cost"] = _float(row.get("annual_cost") if hasattr(row, "get") else 0)
        item["maintenance_vendor"] = row.get("vendor", "") or ""
        item["maintenance_start"] = row.get("start_date", "") or ""
        item["maintenance_end"] = row.get("end_date", "") or ""
        item["maintenance_note"] = row.get("maintenance_note", "") or ""
    return item


def vm_disk_to_dict(row: Mapping[str, Any]) -> dict:
    return {
        "id": row["id"],
        "asset_id": row["asset_id"],
        "label": row["label"] or "",
        "capacity_gb": _float(row["capacity_gb"]),
        "backend_type": normalize_backend(row["backend_type"]),
        "storage_asset_id": row["storage_asset_id"],
        "cluster_name": row["cluster_name"] or "",
        "datastore_name": row["datastore_name"] or "",
    }


def vm_cost_share_to_dict(row: Mapping[str, Any]) -> dict:
    return {
        "id": int(row["id"]),
        "asset_id": int(row["asset_id"]),
        "department": row["department"] or "",
        "ratio_percent": round_quantity(row["ratio_percent"]),
    }


def is_shared_vm_department(department: Any) -> bool:
    normalized = "".join(_clean(department).split()).lower()
    return normalized in {SHARED_VM_DEPARTMENT.lower(), LEGACY_SHARED_VM_DEPARTMENT.lower()}


def is_protected_category(row: Mapping[str, Any]) -> bool:
    return _clean(row.get("category_type")) == "departments" and is_shared_vm_department(row.get("name"))


def vm_cost_share_targets(asset: Mapping[str, Any]) -> list[tuple[str, float]]:
    department = asset.get("department") or "未归属"
    if asset.get("asset_type") != "vm" or not is_shared_vm_department(department):
        return [(department, 1.0)]
    shares = asset.get("cost_shares") or []
    total = sum(max(_float(item.get("ratio_percent") if isinstance(item, Mapping) else 0), 0) for item in shares)
    if total <= 0:
        return [("未归属", 1.0)]
    return [
        (_clean(item.get("department")) or department, max(_float(item.get("ratio_percent")), 0) / total)
        for item in shares
        if isinstance(item, Mapping) and _float(item.get("ratio_percent")) > 0
    ]


def department_to_dict(row: Mapping[str, Any]) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "cost_center": row["cost_center"] or "",
        "owner": row["owner"] or "",
        "notes": row["notes"] or "",
    }


def category_to_dict(row: Mapping[str, Any]) -> dict:
    return {
        "id": int(row["id"]),
        "category_type": row["category_type"] or "",
        "category_type_label": CATEGORY_LABELS.get(row["category_type"], row["category_type"] or ""),
        "name": row["name"] or "",
        "sort_order": _int(row["sort_order"], 100),
        "is_builtin": bool(row["is_builtin"]),
    }


def cluster_to_dict(row: Mapping[str, Any]) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "department": row["department"] or "",
        "has_vsan": bool(row["has_vsan"]),
        "cpu_weight": _float(row["cpu_weight"], 40),
        "memory_weight": _float(row["memory_weight"], 60),
        "vsan_weight": _float(row["vsan_weight"], 0),
        "notes": row["notes"] or "",
    }


def maintenance_to_dict(row: Mapping[str, Any]) -> dict:
    return {
        "id": row["id"],
        "asset_id": row["asset_id"],
        "year": row["year"],
        "annual_cost": _float(row["annual_cost"]),
        "vendor": row["vendor"] or "",
        "start_date": row["start_date"] or "",
        "end_date": row["end_date"] or "",
        "note": row["note"] or "",
    }


def vcenter_to_dict(row: Mapping[str, Any], include_secret: bool = False) -> dict:
    clusters = []
    try:
        clusters = json.loads(row["clusters_json"] or "[]")
    except (TypeError, json.JSONDecodeError):
        clusters = []
    item = {
        "id": int(row["id"]),
        "name": row["name"] or "",
        "host": row["host"] or "",
        "username": row["username"] or "",
        "verify_ssl": bool(row["verify_ssl"]),
        "enabled": bool(row["enabled"]),
        "clusters": [str(name) for name in clusters if str(name or "").strip()],
        "last_scan_at": row["last_scan_at"] or "",
        "last_error": row["last_error"] or "",
        "created_at": row["created_at"] or "",
        "updated_at": row["updated_at"] or "",
    }
    if include_secret:
        item["password"] = decrypt_secret(row["password_secret"])
    else:
        item["has_password"] = bool(row["password_secret"])
    return item


def vm_candidate_to_dict(row: Mapping[str, Any]) -> dict:
    disks = []
    try:
        disks = json.loads(row["disks_json"] or "[]")
    except (TypeError, json.JSONDecodeError):
        disks = []
    return {
        "id": int(row["id"]),
        "source_ref": row["source_ref"] or "",
        "vcenter_id": row["vcenter_id"] if "vcenter_id" in row else None,
        "vcenter_name": row["vcenter_name"] or "",
        "vcenter_host": row["vcenter_host"] or "",
        "vm_name": row["vm_name"] or "",
        "instance_uuid": row["instance_uuid"] or "",
        "bios_uuid": row["bios_uuid"] or "",
        "management_ip": row["management_ip"] or "",
        "cluster_name": row["cluster_name"] or "",
        "host_name": row["host_name"] or "",
        "datastore_name": row["datastore_name"] or "",
        "datastore_names": row["datastore_names"] or "",
        "guest_os": row["guest_os"] or "",
        "power_state": row["power_state"] or "",
        "vcpu": _float(row["vcpu"]),
        "memory_gb": _float(row["memory_gb"]),
        "disk_gb": _float(row["disk_gb"]),
        "disks": disks,
        "import_status": row["import_status"] or "pending",
        "imported_asset_id": row["imported_asset_id"],
        "last_seen_at": row["last_seen_at"] or "",
    }


def infer_storage_backend(value: Any) -> str:
    raw = _clean(value).lower()
    return "vsan" if "vsan" in raw else "storage"


def datastore_to_dict(row: Mapping[str, Any]) -> dict:
    display_name = datastore_display_name(row["name"] or "")
    return {
        "id": int(row["id"]),
        "name": row["name"] or "",
        "display_name": display_name,
        "scoped_display_name": display_name,
        "storage_asset_id": row["storage_asset_id"],
        "storage_backend": normalize_backend(row["storage_backend"]),
        "cluster_name": row["cluster_name"] or "",
        "vcenter_name": row["vcenter_name"] or "",
        "notes": row["notes"] or "",
    }


def datastore_display_name(name: Any) -> str:
    text_value = _clean(name)
    marker = "-Datastore-"
    if text_value.startswith("VxRail-Virtual-SAN-Datastore"):
        return "VxRail-Virtual-SAN"
    if text_value.startswith("VxRail-Virtual-SAN") and marker in text_value:
        return text_value.split(marker, 1)[0]
    return text_value


def seed_default_categories(conn) -> None:
    now = _now()
    conn.execute(text("DELETE FROM cmdb_categories WHERE category_type = 'business_systems'"))
    conn.execute(text("UPDATE cmdb_categories SET is_builtin = 0 WHERE category_type = 'asset_groups'"))
    normalize_shared_department_in_conn(conn)
    dedupe_categories_in_conn(conn)
    category_count = conn.execute(text("SELECT COUNT(*) FROM cmdb_categories")).scalar() or 0
    if category_count == 0:
        for category_type, names in DEFAULT_CATEGORIES.items():
            for index, name in enumerate(names, start=1):
                conn.execute(
                    text(
                        """
                        INSERT INTO cmdb_categories
                            (category_type, name, sort_order, is_builtin, created_at, updated_at)
                        VALUES
                            (:category_type, :name, :sort_order, :is_builtin, :now, :now)
                        ON CONFLICT(category_type, name) DO NOTHING
                        """
                    ),
                    {
                        "category_type": category_type,
                        "name": name,
                        "sort_order": index * 10,
                        "is_builtin": 1 if category_type == "departments" and is_shared_vm_department(name) else 0,
                        "now": now,
                    },
                )
    ensure_shared_department_in_conn(conn)
    if not table_exists(conn, "cmdb_departments"):
        return
    old_departments = conn.execute(text("SELECT name FROM cmdb_departments ORDER BY name ASC")).mappings().all()
    for index, row in enumerate(old_departments, start=1):
        name = _clean(row["name"])
        if not name:
            continue
        if is_shared_vm_department(name):
            name = SHARED_VM_DEPARTMENT
        conn.execute(
            text(
                """
                INSERT INTO cmdb_categories
                    (category_type, name, sort_order, is_builtin, created_at, updated_at)
                VALUES
                    ('departments', :name, :sort_order, 0, :now, :now)
                ON CONFLICT(category_type, name) DO NOTHING
                """
            ),
            {"name": name, "sort_order": index * 10, "now": now},
        )
    conn.execute(text("DROP TABLE cmdb_departments"))
    ensure_shared_department_in_conn(conn)


def normalize_shared_department_in_conn(conn) -> None:
    if table_exists(conn, "cmdb_assets") and column_exists(conn, "cmdb_assets", "department"):
        conn.execute(
            text("UPDATE cmdb_assets SET department = :new, updated_at = :now WHERE department = :old"),
            {"old": LEGACY_SHARED_VM_DEPARTMENT, "new": SHARED_VM_DEPARTMENT, "now": _now()},
        )
    if table_exists(conn, "cmdb_vm_cost_shares") and column_exists(conn, "cmdb_vm_cost_shares", "department"):
        conn.execute(
            text("UPDATE cmdb_vm_cost_shares SET department = :new, updated_at = :now WHERE department = :old"),
            {"old": LEGACY_SHARED_VM_DEPARTMENT, "new": SHARED_VM_DEPARTMENT, "now": _now()},
        )
    if not table_exists(conn, "cmdb_categories"):
        return
    public_row = conn.execute(
        text("SELECT id FROM cmdb_categories WHERE category_type = 'departments' AND name = :name"),
        {"name": SHARED_VM_DEPARTMENT},
    ).mappings().first()
    legacy_row = conn.execute(
        text("SELECT id FROM cmdb_categories WHERE category_type = 'departments' AND name = :name"),
        {"name": LEGACY_SHARED_VM_DEPARTMENT},
    ).mappings().first()
    if legacy_row and public_row:
        conn.execute(text("DELETE FROM cmdb_categories WHERE id = :id"), {"id": legacy_row["id"]})
    elif legacy_row:
        conn.execute(
            text(
                """
                UPDATE cmdb_categories
                SET name = :new, is_builtin = 1, sort_order = 1, updated_at = :now
                WHERE id = :id
                """
            ),
            {"id": legacy_row["id"], "new": SHARED_VM_DEPARTMENT, "now": _now()},
        )


def ensure_shared_department_in_conn(conn) -> None:
    row = conn.execute(
        text("SELECT id FROM cmdb_categories WHERE category_type = 'departments' AND name = :name"),
        {"name": SHARED_VM_DEPARTMENT},
    ).mappings().first()
    if row:
        conn.execute(
            text(
                """
                UPDATE cmdb_categories
                SET is_builtin = 1, sort_order = 1, updated_at = :now
                WHERE id = :id
                """
            ),
            {"id": row["id"], "now": _now()},
        )
        return
    _insert_row(
        conn,
        """
        INSERT INTO cmdb_categories
            (category_type, name, sort_order, is_builtin, created_at, updated_at)
        VALUES
            ('departments', :name, 1, 1, :now, :now)
        """,
        {"name": SHARED_VM_DEPARTMENT, "now": _now()},
    )


def clear_invalid_asset_serials(conn) -> None:
    if not table_exists(conn, "cmdb_assets") or not column_exists(conn, "cmdb_assets", "serial_number"):
        return
    rows = conn.execute(text("SELECT id, serial_number FROM cmdb_assets WHERE COALESCE(serial_number, '') != ''")).mappings().all()
    for row in rows:
        if is_usable_serial_number(row["serial_number"]):
            continue
        conn.execute(
            text("UPDATE cmdb_assets SET serial_number = '', updated_at = :updated_at WHERE id = :id"),
            {"id": row["id"], "updated_at": _now()},
        )


def find_datastore_mapping(datastore_name: Any, vcenter_name: Any = "") -> dict | None:
    name = _clean(datastore_name)
    if not name:
        return None
    init_cmdb_db()
    with engine().connect() as conn:
        return find_datastore_mapping_in_conn(conn, name, vcenter_name)


def find_datastore_mapping_in_conn(conn, datastore_name: Any, vcenter_name: Any = "") -> dict | None:
    name = _clean(datastore_name)
    if not name:
        return None
    vcenter = _clean(vcenter_name)
    row = conn.execute(
        text(
            """
            SELECT *
            FROM cmdb_datastores
            WHERE name = :name AND (vcenter_name = :vcenter_name OR vcenter_name = '')
            ORDER BY CASE WHEN vcenter_name = :vcenter_name THEN 0 ELSE 1 END
            LIMIT 1
            """
        ),
        {"name": name, "vcenter_name": vcenter},
    ).mappings().first()
    if row:
        return datastore_to_dict(row)
    display_name = datastore_display_name(name)
    candidates = conn.execute(
        text(
            """
            SELECT *
            FROM cmdb_datastores
            WHERE vcenter_name = :vcenter_name OR vcenter_name = ''
            ORDER BY CASE WHEN vcenter_name = :vcenter_name THEN 0 ELSE 1 END
            """
        ),
        {"vcenter_name": vcenter},
    ).mappings().all()
    for candidate in candidates:
        if datastore_display_name(candidate["name"]) == display_name:
            return datastore_to_dict(candidate)
    return None


def datastore_storage_id(datastore_name: Any, vcenter_name: Any = "") -> int | None:
    mapping = find_datastore_mapping(datastore_name, vcenter_name)
    return int(mapping["storage_asset_id"]) if mapping and mapping.get("storage_asset_id") else None


def datastore_backend(datastore_name: Any, vcenter_name: Any = "") -> str:
    mapping = find_datastore_mapping(datastore_name, vcenter_name)
    return normalize_backend(mapping["storage_backend"]) if mapping else ""


def enrich_disks_with_datastore_mapping(disks: Iterable[Mapping[str, Any]], vcenter_name: str = "") -> list[dict]:
    init_cmdb_db()
    with engine().connect() as conn:
        return enrich_disks_with_datastore_mapping_in_conn(conn, disks, vcenter_name)


def enrich_disks_with_datastore_mapping_in_conn(conn, disks: Iterable[Mapping[str, Any]], vcenter_name: str = "") -> list[dict]:
    enriched = []
    for raw in disks or []:
        item = dict(raw)
        mapping = find_datastore_mapping_in_conn(conn, item.get("datastore_name"), vcenter_name)
        if mapping:
            backend = normalize_backend(mapping.get("storage_backend"))
            item["backend_type"] = backend or item.get("backend_type") or "storage"
            if backend == "vsan":
                item["storage_asset_id"] = None
                item["cluster_name"] = mapping.get("cluster_name") or item.get("cluster_name") or ""
            else:
                item["storage_asset_id"] = mapping.get("storage_asset_id") or item.get("storage_asset_id")
                item["cluster_name"] = item.get("cluster_name") or mapping.get("cluster_name") or ""
        enriched.append(item)
    return enriched


def current_year() -> int:
    return datetime.now().year


def round_money(value: Any) -> float:
    return round(_float(value), 2)


def round_quantity(value: Any) -> float:
    return round(_float(value), 4)


def _pick(row: Mapping[str, Any], *keys: str) -> Any:
    lowered = {str(key).strip().lower(): value for key, value in row.items()}
    for key in keys:
        if key in row and row[key] not in (None, ""):
            return row[key]
        value = lowered.get(str(key).strip().lower())
        if value not in (None, ""):
            return value
    return ""


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _compact_error(exc: Exception, limit: int = 320) -> str:
    message = " ".join(str(exc).split())
    return f"{message[:limit]}..." if len(message) > limit else message


def is_usable_serial_number(value: Any) -> bool:
    text_value = _clean(value)
    if not text_value:
        return False
    lower = text_value.lower()
    if lower in EMPTY_SERIAL_VALUES or "no such" in lower or "endofmib" in lower or "end of mib" in lower:
        return False
    if any(marker in lower for marker in SERIAL_OS_MARKERS):
        return False
    if any(marker in lower for marker in SERIAL_MODEL_MARKERS):
        return False
    if any(char.isspace() for char in text_value) or len(text_value) > 32:
        return False
    return True


def _float(value: Any, default: float = 0.0) -> float:
    if value in (None, ""):
        return float(default)
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return float(default)


def _int(value: Any, default: int = 0) -> int:
    if value in (None, ""):
        return int(default)
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return int(default)


def _optional_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    parsed = _int(value, 0)
    return parsed or None


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on", "是", "启用"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
