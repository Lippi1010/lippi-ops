from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import settings


connect_args = {"check_same_thread": False} if settings.db_url.startswith("sqlite") else {}
engine = create_engine(settings.db_url, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


def init_db():
    from . import models  # noqa: F401
    from .models import NotificationSetting, RuleSetting
    from .security import encrypt_text

    Base.metadata.create_all(bind=engine)
    _migrate_sqlite_columns()

    db = SessionLocal()
    try:
        defaults = [
            ("datastore_critical_free_pct", "10", "Datastore critical free percent"),
            ("datastore_high_free_pct", "20", "Datastore high free percent"),
            ("snapshot_max_days", "3", "Snapshot max age days"),
            ("powered_off_days", "30", "Powered off VM notice days"),
            ("notify_min_severity", "critical", "Notification minimum severity"),
            ("severity_datastore_critical_capacity", "critical", "Datastore critical capacity severity"),
            ("severity_datastore_high_capacity", "high", "Datastore high capacity severity"),
            ("severity_snapshot_age", "high", "Snapshot age severity"),
            ("severity_vmtools", "medium", "VMware Tools severity"),
            ("severity_powered_off", "low", "Powered off VM severity"),
            ("severity_host_connection", "critical", "Host connection severity"),
            ("severity_host_maintenance", "medium", "Host maintenance severity"),
            ("severity_host_ntp", "medium", "Host NTP severity"),
            ("severity_cluster_ha", "high", "Cluster HA severity"),
            ("severity_cluster_drs", "medium", "Cluster DRS severity"),
        ]
        for key, value, label in defaults:
            if not db.query(RuleSetting).filter(RuleSetting.key == key).first():
                db.add(RuleSetting(key=key, value=value, label=label, enabled=True))

        if not db.query(NotificationSetting).first():
            db.add(NotificationSetting(name="Enterprise WeChat", webhook=encrypt_text(""), enabled=False))

        db.commit()
    finally:
        db.close()


def _migrate_sqlite_columns():
    if not settings.db_url.startswith("sqlite"):
        return
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    additions = {
        "findings": {
            "risk_key": "TEXT",
            "risk_status": "VARCHAR(32) DEFAULT 'new'",
            "owner": "VARCHAR(120) DEFAULT ''",
            "object_ip": "VARCHAR(128) DEFAULT ''",
        },
        "risk_states": {
            "object_ip": "VARCHAR(128) DEFAULT ''",
        },
        "notification_settings": {
            "smtp_enabled": "BOOLEAN DEFAULT 0",
            "smtp_host": "VARCHAR(255) DEFAULT ''",
            "smtp_port": "INTEGER DEFAULT 465",
            "smtp_username": "VARCHAR(255) DEFAULT ''",
            "smtp_password": "TEXT DEFAULT ''",
            "smtp_use_tls": "BOOLEAN DEFAULT 1",
            "smtp_from": "VARCHAR(255) DEFAULT ''",
            "smtp_to": "TEXT DEFAULT ''",
        },
        "users": {
            "last_login_ip": "VARCHAR(64) DEFAULT ''",
            "password_changed_at": "DATETIME",
        },
    }
    with engine.begin() as conn:
        for table, columns in additions.items():
            if table not in tables:
                continue
            existing = {col["name"] for col in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
