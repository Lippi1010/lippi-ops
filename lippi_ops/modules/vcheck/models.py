from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from .db import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String(80), nullable=False, unique=True)
    password_hash = Column(Text, nullable=False)
    role = Column(String(32), nullable=False, default="admin")
    enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_login_at = Column(DateTime)
    last_login_ip = Column(String(64), default="")
    password_changed_at = Column(DateTime, default=datetime.utcnow)


class VCenter(Base):
    __tablename__ = "vcenters"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    host = Column(String(255), nullable=False)
    username = Column(String(255), nullable=False)
    password = Column(Text, nullable=False)
    verify_ssl = Column(Boolean, default=False)
    enabled = Column(Boolean, default=True)
    schedule_cron = Column(String(64), nullable=False, default="0 2 * * *")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    runs = relationship("CheckRun", back_populates="vcenter")


class CheckRun(Base):
    __tablename__ = "check_runs"

    id = Column(Integer, primary_key=True)
    vcenter_id = Column(Integer, ForeignKey("vcenters.id"), nullable=False)
    status = Column(String(32), nullable=False, default="running")
    started_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime)
    summary = Column(Text, default="{}")
    error = Column(Text)
    report_path = Column(Text)

    vcenter = relationship("VCenter", back_populates="runs")
    findings = relationship("Finding", back_populates="run", cascade="all, delete-orphan")


class Finding(Base):
    __tablename__ = "findings"

    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, ForeignKey("check_runs.id"), nullable=False)
    severity = Column(String(16), nullable=False)
    category = Column(String(64), nullable=False)
    object_type = Column(String(64), nullable=False)
    object_name = Column(String(255), nullable=False)
    object_ip = Column(String(128), default="")
    message = Column(Text, nullable=False)
    recommendation = Column(Text, nullable=False)
    risk_key = Column(String(512))
    risk_status = Column(String(32), default="new")
    owner = Column(String(120), default="")

    run = relationship("CheckRun", back_populates="findings")


class RiskState(Base):
    __tablename__ = "risk_states"

    id = Column(Integer, primary_key=True)
    risk_key = Column(String(512), nullable=False, unique=True)
    vcenter_id = Column(Integer, ForeignKey("vcenters.id"), nullable=False)
    severity = Column(String(16), nullable=False)
    category = Column(String(64), nullable=False)
    object_type = Column(String(64), nullable=False)
    object_name = Column(String(255), nullable=False)
    object_ip = Column(String(128), default="")
    message = Column(Text, nullable=False)
    recommendation = Column(Text, nullable=False)
    status = Column(String(32), nullable=False, default="new")
    owner = Column(String(120), default="")
    note = Column(Text, default="")
    first_seen_at = Column(DateTime, default=datetime.utcnow)
    last_seen_at = Column(DateTime, default=datetime.utcnow)
    recovered_at = Column(DateTime)
    last_notified_at = Column(DateTime)
    occurrences = Column(Integer, default=1)


class RiskEvent(Base):
    __tablename__ = "risk_events"

    id = Column(Integer, primary_key=True)
    risk_key = Column(String(512), nullable=False)
    username = Column(String(80), default="")
    action = Column(String(120), nullable=False)
    detail = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class RuleSetting(Base):
    __tablename__ = "rule_settings"

    id = Column(Integer, primary_key=True)
    key = Column(String(120), nullable=False, unique=True)
    value = Column(String(255), nullable=False)
    label = Column(String(255), nullable=False)
    enabled = Column(Boolean, default=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class NotificationSetting(Base):
    __tablename__ = "notification_settings"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False, default="wechat")
    webhook = Column(Text, default="")
    enabled = Column(Boolean, default=False)
    min_severity = Column(String(16), default="critical")
    repeat_hours = Column(Integer, default=24)
    send_recovery = Column(Boolean, default=True)
    smtp_enabled = Column(Boolean, default=False)
    smtp_host = Column(String(255), default="")
    smtp_port = Column(Integer, default=465)
    smtp_username = Column(String(255), default="")
    smtp_password = Column(Text, default="")
    smtp_use_tls = Column(Boolean, default=True)
    smtp_from = Column(String(255), default="")
    smtp_to = Column(Text, default="")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    username = Column(String(80), default="")
    action = Column(String(120), nullable=False)
    detail = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)
