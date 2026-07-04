"""Database models for LippiPulse."""

from __future__ import annotations

import json

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

from inventory_identity import sanitize_inventory_identity
from time_utils import format_local, now_local_naive

db = SQLAlchemy()


class User(db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), default='readonly', nullable=False)  # admin/operator/readonly
    created_at = db.Column(db.DateTime, default=now_local_naive, nullable=False)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'username': self.username,
            'role': self.role,
            'created_at': format_local(self.created_at),
        }


class LoginFailure(db.Model):
    __tablename__ = 'login_failures'

    id = db.Column(db.Integer, primary_key=True)
    failure_key = db.Column(db.String(192), nullable=False, index=True)
    username = db.Column(db.String(64), default='', index=True)
    remote_addr = db.Column(db.String(64), default='', index=True)
    occurred_at = db.Column(db.DateTime, default=now_local_naive, nullable=False, index=True)


class Device(db.Model):
    __tablename__ = 'devices'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    ip = db.Column(db.String(64), nullable=False)
    device_type = db.Column(db.String(20), nullable=False, default='icmp')  # icmp/idrac/trap
    group_name = db.Column(db.String(64), default='默认分组')
    location = db.Column(db.String(128), default='')
    department = db.Column(db.String(64), default='')
    description = db.Column(db.Text, default='')

    snmp_version = db.Column(db.String(10), default='v2c')
    snmp_community = db.Column(db.String(64), default='public')
    snmp_port = db.Column(db.Integer, default=161)
    snmp_username = db.Column(db.String(64), default='')
    snmp_auth_protocol = db.Column(db.String(10), default='')
    snmp_auth_password = db.Column(db.String(128), default='')
    snmp_priv_protocol = db.Column(db.String(10), default='')
    snmp_priv_password = db.Column(db.String(128), default='')

    status = db.Column(db.String(20), default='unknown', index=True)
    last_check = db.Column(db.DateTime)
    last_online = db.Column(db.DateTime)
    check_interval = db.Column(db.Integer, default=60)
    ping_latency = db.Column(db.Float, default=0)
    ping_loss = db.Column(db.Float, default=0)

    idrac_data = db.deferred(db.Column(db.Text, default='{}'))
    model = db.Column(db.String(64), default='-')
    service_tag = db.Column(db.String(64), default='-')
    last_inventory = db.Column(db.DateTime)

    alert_enabled = db.Column(db.Boolean, default=True)
    suppressed_alerts = db.Column(db.String(255), default='')

    created_at = db.Column(db.DateTime, default=now_local_naive, nullable=False)
    updated_at = db.Column(db.DateTime, default=now_local_naive, onupdate=now_local_naive, nullable=False)

    alerts = db.relationship(
        'AlertHistory',
        back_populates='device',
        lazy='dynamic',
        cascade='all, delete-orphan',
    )
    events = db.relationship(
        'Event',
        back_populates='device',
        lazy='dynamic',
        cascade='all, delete-orphan',
    )
    status_samples = db.relationship(
        'DeviceStatusSample',
        back_populates='device',
        lazy='dynamic',
        cascade='all, delete-orphan',
    )

    def _load_idrac_data(self) -> dict:
        if not self.idrac_data:
            return {}
        try:
            payload = json.loads(self.idrac_data)
        except Exception:
            return {}
        if self.device_type == 'idrac' and isinstance(payload, dict):
            system = payload.get('system')
            if isinstance(system, dict):
                model, service_tag = sanitize_inventory_identity(system.get('model'), system.get('service_tag'))
                if model:
                    system['model'] = model
                else:
                    system.pop('model', None)
                if service_tag:
                    system['service_tag'] = service_tag
                else:
                    system.pop('service_tag', None)
        return payload if isinstance(payload, dict) else {}

    def _trap_snapshot(self) -> dict:
        payload = self._load_idrac_data()
        trap = payload.get('trap') if isinstance(payload, dict) else {}
        return trap if isinstance(trap, dict) else {}

    def _identity_snapshot(self) -> tuple[str, str]:
        if self.device_type != 'idrac':
            return self.model or '-', self.service_tag or '-'
        model, service_tag = sanitize_inventory_identity(self.model, self.service_tag)
        return model or '-', service_tag or '-'

    def to_dict(self) -> dict:
        model, service_tag = self._identity_snapshot()
        return {
            'id': self.id,
            'name': self.name,
            'ip': self.ip,
            'device_type': self.device_type,
            'group_name': self.group_name,
            'location': self.location,
            'department': self.department,
            'description': self.description,
            'snmp_version': self.snmp_version,
            'snmp_community': self.snmp_community,
            'snmp_port': self.snmp_port,
            'snmp_username': self.snmp_username,
            'snmp_auth_protocol': self.snmp_auth_protocol,
            'snmp_priv_protocol': self.snmp_priv_protocol,
            'model': model,
            'service_tag': service_tag,
            'status': self.status,
            'last_check': format_local(self.last_check),
            'last_online': format_local(self.last_online),
            'check_interval': self.check_interval,
            'ping_latency': round(self.ping_latency or 0, 2),
            'ping_loss': round(self.ping_loss or 0, 2),
            'idrac_data': self._load_idrac_data(),
            'trap_snapshot': self._trap_snapshot(),
            'alert_enabled': bool(self.alert_enabled),
            'suppressed_alerts': self.suppressed_alerts or '',
            'created_at': format_local(self.created_at),
            'updated_at': format_local(self.updated_at),
        }

    def to_summary_dict(self) -> dict:
        model, service_tag = self._identity_snapshot()
        return {
            'id': self.id,
            'name': self.name,
            'ip': self.ip,
            'device_type': self.device_type,
            'group_name': self.group_name or '',
            'location': self.location or '',
            'department': self.department or '',
            'description': self.description or '',
            'model': model,
            'service_tag': service_tag,
            'status': self.status or 'unknown',
            'last_check': format_local(self.last_check),
            'check_interval': self.check_interval or 0,
            'ping_latency': round(self.ping_latency or 0, 2),
            'ping_loss': round(self.ping_loss or 0, 2),
            'trap_snapshot': self._trap_snapshot(),
            'last_trap_message': self._trap_snapshot().get('message', ''),
            'last_trap_oid': self._trap_snapshot().get('trap_oid', ''),
            'last_trap_oid_label': self._trap_snapshot().get('oid_label', ''),
            'last_trap_time': self._trap_snapshot().get('received_at', ''),
            'last_trap_source': self._trap_snapshot().get('source_ip', ''),
            'last_trap_severity': self._trap_snapshot().get('severity', ''),
            'last_trap_recovery': bool(self._trap_snapshot().get('is_recovery')),
            'last_trap_varbind_count': len(self._trap_snapshot().get('var_binds', []) or []),
            'alert_enabled': bool(self.alert_enabled),
            'suppressed_alerts': self.suppressed_alerts or '',
        }


class AlertHistory(db.Model):
    __tablename__ = 'alert_history'

    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey('devices.id'), nullable=False, index=True)
    alert_type = db.Column(db.String(50), nullable=False)
    severity = db.Column(db.String(20), default='warning')
    message = db.Column(db.Text, nullable=False)
    detail = db.Column(db.Text, default='')
    trap_meta = db.Column(db.Text, default='{}')
    status = db.Column(db.String(20), default='active', index=True)
    notified_email = db.Column(db.Boolean, default=False)
    notified_wechat = db.Column(db.Boolean, default=False)
    email_notify_attempts = db.Column(db.Integer, default=0)
    wechat_notify_attempts = db.Column(db.Integer, default=0)
    last_notify_attempt_at = db.Column(db.DateTime)
    notify_error = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=now_local_naive, index=True)
    acknowledged_at = db.Column(db.DateTime)
    resolved_at = db.Column(db.DateTime)

    device = db.relationship('Device', back_populates='alerts')
    notes = db.relationship(
        'AlertNote',
        back_populates='alert',
        lazy='dynamic',
        cascade='all, delete-orphan',
    )

    def _trap_meta(self) -> dict:
        if not self.trap_meta:
            return {}
        try:
            payload = json.loads(self.trap_meta)
            return payload if isinstance(payload, dict) else {}
        except Exception:
            return {}

    def to_dict(self) -> dict:
        trap = self._trap_meta()
        if not trap and self.device:
            trap = self.device._trap_snapshot()
        device_model = ''
        device_service_tag = ''
        if self.device:
            device_model, device_service_tag = self.device._identity_snapshot()
        return {
            'id': self.id,
            'device_id': self.device_id,
            'device_name': self.device.name if self.device else '',
            'device_ip': self.device.ip if self.device else '',
            'device_model': device_model,
            'device_service_tag': device_service_tag,
            'alert_type': self.alert_type,
            'severity': self.severity,
            'message': self.message,
            'detail': self.detail,
            'status': self.status,
            'notified_email': bool(self.notified_email),
            'notified_wechat': bool(self.notified_wechat),
            'email_notify_attempts': self.email_notify_attempts or 0,
            'wechat_notify_attempts': self.wechat_notify_attempts or 0,
            'last_notify_attempt_at': format_local(self.last_notify_attempt_at),
            'notify_error': self.notify_error or '',
            'created_at': format_local(self.created_at),
            'acknowledged_at': format_local(self.acknowledged_at),
            'resolved_at': format_local(self.resolved_at),
            'trap_source_ip': trap.get('source_ip', ''),
            'trap_oid': trap.get('trap_oid', ''),
            'trap_oid_label': trap.get('oid_label', ''),
            'trap_received_at': trap.get('received_at', ''),
            'trap_severity': trap.get('severity', ''),
            'trap_is_recovery': bool(trap.get('is_recovery')),
            'trap_varbind_count': len(trap.get('var_binds', []) or []),
            'notes': [note.to_dict() for note in self.notes.order_by(AlertNote.created_at.desc()).all()],
        }


class TrapIgnoreRule(db.Model):
    __tablename__ = 'trap_ignore_rules'

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(32), unique=True, nullable=False, index=True)
    device_id = db.Column(db.Integer, db.ForeignKey('devices.id'), nullable=False, index=True)
    device_name = db.Column(db.String(128), default='')
    device_ip = db.Column(db.String(64), default='')
    source_ip = db.Column(db.String(64), default='')
    trap_oid = db.Column(db.String(255), default='')
    message = db.Column(db.Text, default='')
    oid_label = db.Column(db.String(128), default='')
    created_by = db.Column(db.String(64), default='System')
    created_at = db.Column(db.DateTime, default=now_local_naive, nullable=False)
    hit_count = db.Column(db.Integer, default=0)
    last_hit_at = db.Column(db.DateTime)
    last_source_ip = db.Column(db.String(64), default='')
    enabled = db.Column(db.Boolean, default=True, nullable=False)

    device = db.relationship('Device')

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'key': self.key,
            'device_id': self.device_id,
            'device_name': self.device_name or (self.device.name if self.device else ''),
            'device_ip': self.device_ip or (self.device.ip if self.device else ''),
            'source_ip': self.source_ip or '',
            'trap_oid': self.trap_oid or '',
            'message': self.message or '',
            'oid_label': self.oid_label or '',
            'created_by': self.created_by or 'System',
            'created_at': format_local(self.created_at),
            'hit_count': self.hit_count or 0,
            'last_hit_at': format_local(self.last_hit_at),
            'last_source_ip': self.last_source_ip or '',
            'enabled': bool(self.enabled),
        }


class AlertNote(db.Model):
    __tablename__ = 'alert_notes'

    id = db.Column(db.Integer, primary_key=True)
    alert_id = db.Column(db.Integer, db.ForeignKey('alert_history.id'), nullable=False, index=True)
    username = db.Column(db.String(64), default='System')
    action = db.Column(db.String(32), default='note')
    note = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=now_local_naive, index=True)

    alert = db.relationship('AlertHistory', back_populates='notes')

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'alert_id': self.alert_id,
            'username': self.username,
            'action': self.action,
            'note': self.note,
            'created_at': format_local(self.created_at),
        }


class DeviceStatusSample(db.Model):
    __tablename__ = 'device_status_samples'

    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey('devices.id'), nullable=False, index=True)
    status = db.Column(db.String(20), default='unknown', index=True)
    latency = db.Column(db.Float, default=0)
    loss = db.Column(db.Float, default=0)
    checked_at = db.Column(db.DateTime, default=now_local_naive, index=True)

    device = db.relationship('Device', back_populates='status_samples')

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'device_id': self.device_id,
            'status': self.status,
            'latency': self.latency,
            'loss': self.loss,
            'checked_at': format_local(self.checked_at),
        }


class MaintenanceWindow(db.Model):
    __tablename__ = 'maintenance_windows'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    scope_type = db.Column(db.String(20), default='all')  # all/group/device
    scope_value = db.Column(db.String(128), default='')
    start_at = db.Column(db.DateTime, nullable=False, index=True)
    end_at = db.Column(db.DateTime, nullable=False, index=True)
    reason = db.Column(db.Text, default='')
    enabled = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=now_local_naive, nullable=False)

    def matches_device(self, device: Device | None) -> bool:
        if not self.enabled or not device:
            return False
        if self.scope_type == 'all':
            return True
        if self.scope_type == 'group':
            return (device.group_name or '') == (self.scope_value or '')
        if self.scope_type == 'device':
            return str(device.id) == str(self.scope_value)
        return False

    def is_active(self, when=None) -> bool:
        when = when or now_local_naive()
        return bool(self.enabled and self.start_at <= when <= self.end_at)

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'name': self.name,
            'scope_type': self.scope_type,
            'scope_value': self.scope_value,
            'start_at': format_local(self.start_at),
            'end_at': format_local(self.end_at),
            'reason': self.reason,
            'enabled': bool(self.enabled),
            'created_at': format_local(self.created_at),
        }


def active_maintenance_for_device(device: Device | None, when=None) -> MaintenanceWindow | None:
    when = when or now_local_naive()
    windows = MaintenanceWindow.query.filter(
        MaintenanceWindow.enabled.is_(True),
        MaintenanceWindow.start_at <= when,
        MaintenanceWindow.end_at >= when,
    ).order_by(MaintenanceWindow.start_at.asc()).all()
    return next((item for item in windows if item.matches_device(device)), None)


class SystemConfig(db.Model):
    __tablename__ = 'system_config'

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(64), unique=True, nullable=False)
    value = db.Column(db.Text, default='')
    description = db.Column(db.String(256), default='')

    KEYS = {
        'smtp_server': '',
        'smtp_port': '465',
        'smtp_ssl': 'true',
        'smtp_username': '',
        'smtp_password': '',
        'smtp_from': '',
        'smtp_to': '',
        'smtp_enabled': 'false',
        'wechat_webhook_url': '',
        'wechat_enabled': 'false',
        'icmp_interval': '60',
        'snmp_interval': '120',
        'alert_delay_minutes': '0',
        'scheduler_max_workers': '40',
        'ping_timeout': '4',
        'snmp_timeout': '10',
        'snmp_retries': '2',
        'auth_session_timeout': '24',
        'log_retention_days': '3',
        'ui_theme': 'clear',
        'trap_enabled': 'false',
        'trap_listen_host': '0.0.0.0',
        'trap_listen_port': '162',
        'trap_community': 'public',
        'trap_allowed_sources': '',
        'trap_auto_create_devices': 'false',
        'trap_dedup_seconds': '300',
        'trap_ignored_rules': '[]',
        'device_groups': '默认分组,生产环境,测试环境',
        'device_locations': '机房A,机房B,办公室',
        'device_departments': '运维部,技术部,业务部',
    }

    @staticmethod
    def get_value(key: str, default=''):
        config = SystemConfig.query.filter_by(key=key).first()
        if config:
            return config.value
        return SystemConfig.KEYS.get(key, default)

    @staticmethod
    def set_value(key: str, value) -> None:
        config = SystemConfig.query.filter_by(key=key).first()
        if config:
            config.value = value
        else:
            db.session.add(SystemConfig(key=key, value=value))
        db.session.commit()

    @staticmethod
    def get_all() -> dict:
        return {key: SystemConfig.get_value(key, default) for key, default in SystemConfig.KEYS.items()}


class Event(db.Model):
    __tablename__ = 'events'

    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=now_local_naive, nullable=False, index=True)
    level = db.Column(db.String(20), default='info')
    source = db.Column(db.String(100), default='System')
    message = db.Column(db.Text, nullable=False)
    device_id = db.Column(db.Integer, db.ForeignKey('devices.id'), index=True)

    device = db.relationship('Device', back_populates='events')

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'timestamp': format_local(self.timestamp),
            'level': self.level,
            'source': self.source,
            'message': self.message,
            'device_name': self.device.name if self.device else None,
            'device_ip': self.device.ip if self.device else None,
        }
