"""Application entrypoint."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

from flask import Flask, request, session
from sqlalchemy import inspect, text

from config import Config
from inventory_identity import sanitize_inventory_identity
from models import Device, Event, LoginFailure, SystemConfig, TrapIgnoreRule, User, db
from time_utils import get_app_timezone_name
try:
    from lippi_ops.integration import ensure_pulse_user, read_ops_user_from_flask_request
    from lippi_ops import __version__ as OPS_VERSION
except ImportError:
    OPS_VERSION = Config.APP_VERSION

    def read_ops_user_from_flask_request(request):  # noqa: ARG001
        return None

    def ensure_pulse_user(User, db, ops_user):  # noqa: ARG001
        return None

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(name)s] %(levelname)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
)

logger = logging.getLogger('lippipulse')


def _ensure_column(connection, table_name, column_name, ddl_sql):
    columns = [item['name'] for item in inspect(connection).get_columns(table_name)]
    if column_name not in columns:
        connection.execute(text(ddl_sql))


def _repair_device_identity_fields():
    repaired = 0
    for device in Device.query.filter_by(device_type='idrac').all():
        model, service_tag = sanitize_inventory_identity(device.model, device.service_tag)
        next_model = model or '-'
        next_service_tag = service_tag or '-'
        payload_changed = False

        try:
            payload = json.loads(device.idrac_data or '{}')
        except Exception:
            payload = {}
        if isinstance(payload, dict):
            system = payload.get('system')
            if isinstance(system, dict):
                system_model, system_service_tag = sanitize_inventory_identity(
                    system.get('model') or device.model,
                    system.get('service_tag') or device.service_tag,
                )
                if system_model:
                    system['model'] = system_model
                else:
                    system.pop('model', None)
                if system_service_tag:
                    system['service_tag'] = system_service_tag
                else:
                    system.pop('service_tag', None)
                payload_changed = True

        if (device.model or '-') != next_model or (device.service_tag or '-') != next_service_tag:
            device.model = next_model
            device.service_tag = next_service_tag
            repaired += 1
        if payload_changed:
            device.idrac_data = json.dumps(payload, ensure_ascii=False)

    if repaired:
        logger.info('Repaired %s iDRAC device identity records', repaired)


def _ensure_schema(app):
    with app.app_context():
        db.create_all()
        connection = db.session.connection()

        table_names = inspect(connection).get_table_names()

        if 'devices' in table_names:
            device_columns = {
                'location': "ALTER TABLE devices ADD COLUMN location VARCHAR(128) DEFAULT ''",
                'department': "ALTER TABLE devices ADD COLUMN department VARCHAR(64) DEFAULT ''",
                'suppressed_alerts': "ALTER TABLE devices ADD COLUMN suppressed_alerts VARCHAR(255) DEFAULT ''",
                'model': "ALTER TABLE devices ADD COLUMN model VARCHAR(64) DEFAULT '-'",
                'service_tag': "ALTER TABLE devices ADD COLUMN service_tag VARCHAR(64) DEFAULT '-'",
                'last_inventory': "ALTER TABLE devices ADD COLUMN last_inventory DATETIME",
                'snmp_username': "ALTER TABLE devices ADD COLUMN snmp_username VARCHAR(64) DEFAULT ''",
                'snmp_auth_protocol': "ALTER TABLE devices ADD COLUMN snmp_auth_protocol VARCHAR(10) DEFAULT ''",
                'snmp_auth_password': "ALTER TABLE devices ADD COLUMN snmp_auth_password VARCHAR(128) DEFAULT ''",
                'snmp_priv_protocol': "ALTER TABLE devices ADD COLUMN snmp_priv_protocol VARCHAR(10) DEFAULT ''",
                'snmp_priv_password': "ALTER TABLE devices ADD COLUMN snmp_priv_password VARCHAR(128) DEFAULT ''",
            }
            for name, ddl in device_columns.items():
                _ensure_column(connection, 'devices', name, ddl)

        if 'users' in table_names:
            _ensure_column(connection, 'users', 'role', "ALTER TABLE users ADD COLUMN role VARCHAR(20) DEFAULT 'readonly'")

        if 'alert_history' in table_names:
            alert_columns = {
                'severity': "ALTER TABLE alert_history ADD COLUMN severity VARCHAR(20) DEFAULT 'warning'",
                'detail': "ALTER TABLE alert_history ADD COLUMN detail TEXT DEFAULT ''",
                'trap_meta': "ALTER TABLE alert_history ADD COLUMN trap_meta TEXT DEFAULT '{}'",
                'notified_email': "ALTER TABLE alert_history ADD COLUMN notified_email BOOLEAN DEFAULT 0",
                'notified_wechat': "ALTER TABLE alert_history ADD COLUMN notified_wechat BOOLEAN DEFAULT 0",
                'email_notify_attempts': "ALTER TABLE alert_history ADD COLUMN email_notify_attempts INTEGER DEFAULT 0",
                'wechat_notify_attempts': "ALTER TABLE alert_history ADD COLUMN wechat_notify_attempts INTEGER DEFAULT 0",
                'last_notify_attempt_at': "ALTER TABLE alert_history ADD COLUMN last_notify_attempt_at DATETIME",
                'notify_error': "ALTER TABLE alert_history ADD COLUMN notify_error TEXT DEFAULT ''",
                'acknowledged_at': "ALTER TABLE alert_history ADD COLUMN acknowledged_at DATETIME",
                'resolved_at': "ALTER TABLE alert_history ADD COLUMN resolved_at DATETIME",
            }
            for name, ddl in alert_columns.items():
                _ensure_column(connection, 'alert_history', name, ddl)

        if 'events' in table_names:
            _ensure_column(connection, 'events', 'device_id', "ALTER TABLE events ADD COLUMN device_id INTEGER")

        if 'trap_ignore_rules' in table_names:
            trap_ignore_columns = {
                'oid_label': "ALTER TABLE trap_ignore_rules ADD COLUMN oid_label VARCHAR(128) DEFAULT ''",
                'hit_count': "ALTER TABLE trap_ignore_rules ADD COLUMN hit_count INTEGER DEFAULT 0",
                'last_hit_at': "ALTER TABLE trap_ignore_rules ADD COLUMN last_hit_at DATETIME",
                'last_source_ip': "ALTER TABLE trap_ignore_rules ADD COLUMN last_source_ip VARCHAR(64) DEFAULT ''",
                'enabled': "ALTER TABLE trap_ignore_rules ADD COLUMN enabled BOOLEAN DEFAULT 1",
            }
            for name, ddl in trap_ignore_columns.items():
                _ensure_column(connection, 'trap_ignore_rules', name, ddl)

        connection.execute(text("CREATE INDEX IF NOT EXISTS idx_alert_history_created_at ON alert_history(created_at)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS idx_alert_history_notify ON alert_history(status, notified_email, notified_wechat)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS idx_devices_status ON devices(status)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS idx_trap_ignore_rules_key ON trap_ignore_rules(key)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS idx_trap_ignore_rules_device ON trap_ignore_rules(device_id)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS idx_trap_ignore_rules_match ON trap_ignore_rules(device_id, trap_oid, enabled)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS idx_login_failures_key_time ON login_failures(failure_key, occurred_at)"))
        db.session.commit()

        for key, default in SystemConfig.KEYS.items():
            if not SystemConfig.query.filter_by(key=key).first():
                db.session.add(SystemConfig(key=key, value=default))
        db.session.commit()

        _repair_device_identity_fields()
        db.session.commit()

        old_rules = SystemConfig.get_value('trap_ignored_rules', '[]')
        try:
            old_rules = json.loads(old_rules or '[]')
        except Exception:
            old_rules = []
        if old_rules and TrapIgnoreRule.query.count() == 0:
            for item in old_rules:
                if not isinstance(item, dict) or not item.get('key') or not item.get('device_id'):
                    continue
                created_at = None
                if item.get('created_at'):
                    try:
                        created_at = datetime.fromisoformat(str(item.get('created_at')).replace(' ', 'T'))
                    except Exception:
                        created_at = None
                db.session.add(TrapIgnoreRule(
                    key=item.get('key'),
                    device_id=int(item.get('device_id')),
                    device_name=item.get('device_name', ''),
                    device_ip=item.get('device_ip', ''),
                    source_ip=item.get('source_ip', ''),
                    trap_oid=item.get('trap_oid', ''),
                    message=item.get('message', ''),
                    oid_label=item.get('oid_label', ''),
                    created_by=item.get('created_by', 'System'),
                    created_at=created_at or datetime.now(),
                ))
            db.session.commit()

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    Config.init_app(app)
    db.init_app(app)

    logger.info('Using application timezone: %s', get_app_timezone_name())

    try:
        with app.app_context():
            if str(app.config.get('SQLALCHEMY_DATABASE_URI', '')).startswith('sqlite'):
                try:
                    db.session.execute(text('PRAGMA journal_mode=WAL'))
                    db.session.execute(text('PRAGMA synchronous=NORMAL'))
                    db.session.commit()
                except Exception:
                    db.session.rollback()
            _ensure_schema(app)
    except Exception:
        logger.exception('Application initialization failed')

    from routes.api import api_bp
    from routes.views import views_bp

    app.register_blueprint(api_bp)
    app.register_blueprint(views_bp)

    @app.context_processor
    def inject_ops_context():
        return {"ops_version": OPS_VERSION}

    try:
        from scheduler import init_scheduler

        init_scheduler(app)
    except Exception:
        logger.exception('Failed to initialize scheduler')

    try:
        from trap_receiver import start_trap_listener

        trap_ok, trap_message = start_trap_listener(app)
        if trap_ok:
            logger.info('Trap listener started: %s', trap_message)
        else:
            logger.info('Trap listener not started: %s', trap_message)
    except Exception:
        logger.exception('Trap listener startup failed')

    with app.app_context():
        try:
            db.session.add(Event(level='success', source='System', message='LippiPulse started successfully'))
            db.session.commit()
        except Exception:
            db.session.rollback()

        try:
            timeout = int(SystemConfig.get_value('auth_session_timeout', '24') or 24)
        except Exception:
            timeout = 24
        app.config['AUTH_SESSION_TIMEOUT_HOURS'] = timeout

    @app.before_request
    def update_session_lifetime():
        timeout = int(app.config.get('AUTH_SESSION_TIMEOUT_HOURS', 24) or 24)
        if timeout <= 0:
            app.permanent_session_lifetime = timedelta(days=3650)
        else:
            app.permanent_session_lifetime = timedelta(hours=timeout)

        ops_user = read_ops_user_from_flask_request(request)
        if ops_user:
            user = ensure_pulse_user(User, db, ops_user)
            if not user:
                return
            session.permanent = True
            session['user_id'] = user.id
            session['username'] = user.username
            session['user_role'] = user.role

    return app
