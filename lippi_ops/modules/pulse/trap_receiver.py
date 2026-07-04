"""SNMP Trap receiver for storage alarms."""
import hashlib
import json
import logging
import threading
from typing import Iterable

from alerts.email_alert import send_alert_email
from alerts.wechat_alert import send_alert_wechat
from time_utils import now_local_naive
from trap_rules import classify_trap

logger = logging.getLogger('lippipulse.trap')

TRAP_META_OIDS = {
    '1.3.6.1.2.1.2.3.0',  # sysUpTimeInstance
    '1.3.6.1.6.3.1.1.4.1.0',  # snmpTrapOID.0
}

_listener = None
_listener_lock = threading.Lock()
_stats = {
    'received': 0,
    'ignored': 0,
    'last_source': '',
    'last_message': '',
    'last_received_at': '',
    'last_error': '',
    'listen': '',
}


def build_trap_ignore_key(device_id, trap_oid: str, message: str) -> str:
    payload = f'{device_id}|{trap_oid or ""}|{message or ""}'.strip()
    return hashlib.sha1(payload.encode('utf-8')).hexdigest()[:16]


def build_trap_ignore_rule(device, source_ip: str, trap_oid: str, message: str, created_by='System', created_at='') -> dict:
    return {
        'key': build_trap_ignore_key(device.id if device else '', trap_oid, message),
        'device_id': device.id if device else None,
        'device_name': device.name if device else '',
        'device_ip': device.ip if device else source_ip,
        'source_ip': source_ip or '',
        'trap_oid': trap_oid or '',
        'message': message or '',
        'oid_label': classify_trap(message, '', trap_oid).get('oid_label', ''),
        'created_by': created_by or 'System',
        'created_at': created_at or now_local_naive().strftime('%Y-%m-%d %H:%M:%S'),
    }


def load_trap_ignored_rules(config: dict | None) -> list[dict]:
    raw = (config or {}).get('trap_ignored_rules', '[]')
    try:
        items = json.loads(raw or '[]')
    except Exception:
        logger.debug('Invalid trap ignore rule JSON: %r', raw, exc_info=True)
        return []
    rules = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        key = item.get('key') or build_trap_ignore_key(
            item.get('device_id', ''),
            item.get('trap_oid', ''),
            item.get('message', ''),
        )
        rules.append({
            'key': key,
            'device_id': item.get('device_id'),
            'device_name': item.get('device_name', ''),
            'device_ip': item.get('device_ip', ''),
            'source_ip': item.get('source_ip', ''),
            'trap_oid': item.get('trap_oid', ''),
            'message': item.get('message', ''),
            'created_by': item.get('created_by', 'System'),
            'created_at': item.get('created_at', ''),
        })
    return rules


def find_matching_trap_ignore(rules: list[dict], device, source_ip: str, trap_oid: str, message: str) -> dict | None:
    device_id = device.id if device else None
    for rule in rules:
        if str(rule.get('device_id') or '') != str(device_id or ''):
            continue
        if (rule.get('trap_oid') or '') != (trap_oid or ''):
            continue
        if (rule.get('message') or '') != (message or ''):
            continue
        return rule
    return None


def _notification_delay_minutes(config: dict) -> int:
    try:
        return max(int(config.get('alert_delay_minutes', '0') or 0), 0)
    except Exception:
        return 0


def _bool_value(value, default=False):
    if value is None:
        return default
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def _csv_values(raw: str) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in str(raw).split(',') if item.strip()]


def _infer_severity(text: str) -> str:
    return classify_trap(text).get('severity', 'info')


def _bind_lines(var_binds: Iterable) -> list[dict]:
    rows = []
    for oid, value in var_binds:
        rows.append({
            'oid': oid.prettyPrint(),
            'value': value.prettyPrint(),
        })
    return rows


def _build_message(var_binds: list[dict]) -> tuple[str, str, str]:
    trap_oid = ''
    detail_lines = []
    message_parts = []

    for item in var_binds:
        oid = item['oid']
        value = item['value']
        if oid == '1.3.6.1.6.3.1.1.4.1.0':
            trap_oid = value
            continue
        detail_lines.append(f'{oid} = {value}')
        if oid not in TRAP_META_OIDS and value:
            message_parts.append(value)

    message = ' | '.join(dict.fromkeys(message_parts[:3])).strip()
    if not message:
        message = trap_oid or 'SNMP Trap received'

    detail = '\n'.join(detail_lines[:20])
    return message[:255], detail, trap_oid


def _infer_storage_model(text: str) -> str:
    return classify_trap(text).get('product', 'Storage Trap')


def _build_trap_snapshot(source_ip: str, severity: str, message: str, detail: str, trap_oid: str, rows: list[dict], now, rule: dict):
    return {
        'type': 'snmp_trap',
        'source_ip': source_ip,
        'severity': severity,
        'message': message,
        'detail': detail,
        'trap_oid': trap_oid,
        'oid_label': rule.get('oid_label', ''),
        'is_recovery': rule.get('is_recovery', False),
        'received_at': now.strftime('%Y-%m-%d %H:%M:%S'),
        'var_binds': rows[:20],
    }


def _update_trap_device_snapshot(device, source_ip: str, severity: str, message: str, detail: str, trap_oid: str, rows: list[dict], now, rule: dict):
    snapshot = _build_trap_snapshot(source_ip, severity, message, detail, trap_oid, rows, now, rule)
    if device.device_type != 'idrac':
        device.model = rule.get('product') or _infer_storage_model(f'{message}\n{detail}\n{trap_oid}')
        device.service_tag = (trap_oid or 'SNMP Trap')[:64]
        device.idrac_data = json.dumps({'trap': snapshot}, ensure_ascii=False)

    if device.device_type == 'trap' and (not device.description or device.description.startswith(('Auto-created', '最近 Trap:'))):
        device.description = f'最近 Trap: {message[:180]}'
    return snapshot


def _resolve_device(app, source_ip: str, config: dict):
    from models import Device

    return Device.query.filter_by(ip=source_ip, device_type='trap').order_by(Device.id.desc()).first()


def _record_trap(app, source_ip: str, var_binds: Iterable):
    from models import db, AlertHistory, DeviceStatusSample, Event, SystemConfig, TrapIgnoreRule, active_maintenance_for_device

    with app.app_context():
        config = SystemConfig.get_all()
        if config.get('trap_enabled') != 'true':
            _stats['ignored'] += 1
            return

        rows = _bind_lines(var_binds)
        message, detail, trap_oid = _build_message(rows)
        rule = classify_trap(message, detail, trap_oid)
        severity = rule.get('severity', _infer_severity(f'{message}\n{detail}'))
        now = now_local_naive()
        _stats['received'] += 1
        _stats['last_source'] = source_ip
        _stats['last_message'] = message
        _stats['last_received_at'] = now.strftime('%Y-%m-%d %H:%M:%S')

        try:
            device = _resolve_device(app, source_ip, config)
            if not device:
                _stats['ignored'] += 1
                _stats['last_source'] = source_ip
                _stats['last_message'] = '来源 IP 未在设备管理中配置为 Trap 设备'
                db.session.add(Event(
                    level='info',
                    source='SNMP Trap Ignore',
                    message=f'Ignored trap from unregistered source {source_ip}: {message}',
                ))
                db.session.commit()
                logger.info('Ignored trap from %s because no trap device is configured for this source', source_ip)
                return

            ignored_rule = TrapIgnoreRule.query.filter_by(
                device_id=device.id,
                trap_oid=trap_oid or '',
                message=message or '',
                enabled=True,
            ).first()
            if ignored_rule and not rule.get('is_recovery'):
                _stats['ignored'] += 1
                _stats['last_source'] = source_ip
                _stats['last_message'] = f'已忽略 Trap: {message}'
                ignored_rule.hit_count = (ignored_rule.hit_count or 0) + 1
                ignored_rule.last_hit_at = now
                ignored_rule.last_source_ip = source_ip
                db.session.add(Event(
                    level='info',
                    source='SNMP Trap Ignore',
                    message=f'Ignored trap by rule {ignored_rule.key}: {message}',
                    device_id=device.id,
                ))
                db.session.commit()
                logger.info(
                    'Ignored trap from %s for device %s by ignore rule %s',
                    source_ip,
                    device.name,
                    ignored_rule.get('key', ''),
                )
                return

            dedup_seconds = max(int(config.get('trap_dedup_seconds', '300') or 300), 0)
            maintenance = active_maintenance_for_device(device, now) if device else None

            existing = None
            duplicate_trap = False
            if device:
                query = AlertHistory.query.filter_by(
                    device_id=device.id,
                    alert_type='storage_trap',
                    message=message,
                ).filter(AlertHistory.status.in_(['active', 'acknowledged']))
                if dedup_seconds > 0:
                    from datetime import timedelta
                    query = query.filter(AlertHistory.created_at >= now - timedelta(seconds=dedup_seconds))
                existing = query.order_by(AlertHistory.created_at.desc()).first()
                duplicate_trap = existing is not None

            event_message = f'Trap from {source_ip}: {message}'
            db.session.add(Event(
                level='error' if severity == 'critical' else 'warning' if severity == 'warning' else 'info',
                source='SNMP Trap',
                message=event_message,
                device_id=device.id if device else None,
            ))

            alert = None
            suppressed = False
            if device:
                suppressed = 'storage_trap' in (device.suppressed_alerts or '').split(',')
            trap_snapshot = _build_trap_snapshot(source_ip, severity, message, detail, trap_oid, rows, now, rule) if device else {}

            if device and rule.get('is_recovery'):
                pending = AlertHistory.query.filter_by(
                    device_id=device.id,
                    alert_type='storage_trap',
                ).filter(AlertHistory.status.in_(['active', 'acknowledged'])).all()
                for item in pending:
                    item.status = 'resolved'
                    item.resolved_at = now
                if pending:
                    db.session.add(Event(
                        level='success',
                        source='SNMP Trap',
                        message=f'Trap recovery from {source_ip}: 自动解决 {len(pending)} 条存储 Trap 告警',
                        device_id=device.id,
                    ))

            if device and not existing and not suppressed and not rule.get('is_recovery'):
                alert = AlertHistory(
                    device_id=device.id,
                    alert_type='storage_trap',
                    severity=severity,
                    message=message,
                    detail=detail,
                    trap_meta=json.dumps(trap_snapshot, ensure_ascii=False),
                    status='active',
                )
                if maintenance or not device.alert_enabled:
                    alert.notified_email = True
                    alert.notified_wechat = True
                if maintenance:
                    alert.detail = (alert.detail or '') + f'\n维护窗口内抑制通知: {maintenance.name}'
                db.session.add(alert)
            elif device and duplicate_trap and not rule.get('is_recovery'):
                db.session.add(Event(
                    level='info',
                    source='SNMP Trap',
                    message=f'Duplicate trap suppressed from {source_ip}: {message}',
                    device_id=device.id,
                ))

            if device:
                _update_trap_device_snapshot(device, source_ip, severity, message, detail, trap_oid, rows, now, rule)
                device.status = 'critical' if severity == 'critical' else 'warning' if severity == 'warning' else 'online'
                device.last_check = now
                device.last_online = now
                db.session.add(DeviceStatusSample(
                    device_id=device.id,
                    status=device.status,
                    latency=0,
                    loss=0,
                    checked_at=now,
                ))

            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            _stats['last_error'] = str(exc)
            logger.exception('Failed to persist SNMP trap from %s: %s', source_ip, exc)
            return

        if device and not existing and alert and not maintenance and _notification_delay_minutes(config) <= 0:
            email_enabled = config.get('smtp_enabled') == 'true'
            wechat_enabled = config.get('wechat_enabled') == 'true'
            e_ok = True if not email_enabled else False
            w_ok = True if not wechat_enabled else False
            errors = []
            attempted = False
            if email_enabled:
                attempted = True
                e_ok, e_message = send_alert_email(config, device.name, device.ip, 'storage_trap', severity, message, detail)
                if not e_ok:
                    errors.append(f'Email: {e_message}')
            if wechat_enabled:
                attempted = True
                w_ok, w_message = send_alert_wechat(config, device.name, device.ip, 'storage_trap', severity, message, detail)
                if not w_ok:
                    errors.append(f'WeChat: {w_message}')
            try:
                from models import db as db2, AlertHistory as AlertHistory2
                stored = AlertHistory2.query.get(alert.id)
                if stored:
                    if attempted:
                        stored.last_notify_attempt_at = now_local_naive()
                    if email_enabled:
                        stored.email_notify_attempts = (stored.email_notify_attempts or 0) + 1
                    if wechat_enabled:
                        stored.wechat_notify_attempts = (stored.wechat_notify_attempts or 0) + 1
                    stored.notified_email = e_ok
                    stored.notified_wechat = w_ok
                    stored.notify_error = '; '.join(errors)[:1000] if errors else ''
                    db2.session.commit()
            except Exception:
                db.session.rollback()
                logger.exception('Failed to update trap notification status for alert %s', getattr(alert, 'id', ''))


class TrapListenerThread(threading.Thread):
    """Background listener thread for SNMP traps."""

    def __init__(self, app, listen_host: str, listen_port: int, community: str):
        super().__init__(daemon=True, name='lippipulse-snmp-trap')
        self.app = app
        self.listen_host = listen_host
        self.listen_port = listen_port
        self.community = community or 'public'
        self._ready = threading.Event()
        self._stopped = threading.Event()
        self._error = None
        self._engine = None

    @property
    def error(self):
        return self._error

    def stop(self):
        self._stopped.set()
        if self._engine is not None:
            try:
                dispatcher = self._engine.transport_dispatcher
                if dispatcher and dispatcher.loop.is_running():
                    dispatcher.loop.call_soon_threadsafe(dispatcher.loop.stop)
            except Exception:
                logger.debug('Failed to stop SNMP trap dispatcher cleanly', exc_info=True)

    def run(self):
        try:
            import asyncio

            from pysnmp.carrier.asyncio.dgram import udp
            from pysnmp.entity import config as snmp_config
            from pysnmp.entity.engine import SnmpEngine
            from pysnmp.entity.rfc3413 import ntfrcv

            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            snmp_engine = SnmpEngine()
            self._engine = snmp_engine

            transport = udp.UdpTransport().open_server_mode((self.listen_host, self.listen_port))
            snmp_config.add_transport(
                snmp_engine,
                udp.DOMAIN_NAME,
                transport
            )
            if getattr(transport, '_lport', None) is not None:
                loop.run_until_complete(transport._lport)
            snmp_config.add_v1_system(snmp_engine, 'lippipulse-v1', self.community)

            def callback(snmp_engine, state_reference, context_engine_id, context_name, var_binds, cb_ctx):
                try:
                    transport_domain, transport_address = snmp_engine.message_dispatcher.get_transport_info(state_reference)
                    source_ip = transport_address[0] if transport_address else 'unknown'
                    _record_trap(self.app, source_ip, var_binds)
                except Exception:
                    logger.exception('Unhandled error while processing trap')

            ntfrcv.NotificationReceiver(snmp_engine, callback)
            snmp_engine.transport_dispatcher.job_started(1)
            self._ready.set()
            _stats['listen'] = f'{self.listen_host}:{self.listen_port}'
            _stats['last_error'] = ''
            logger.info('SNMP trap listener started on %s:%s', self.listen_host, self.listen_port)
            snmp_engine.transport_dispatcher.run_dispatcher()
        except Exception as exc:
            self._error = exc
            _stats['last_error'] = str(exc)
            logger.exception('SNMP trap listener failed to start: %s', exc)
        finally:
            self._ready.set()
            self._stopped.set()
            if self._engine is not None:
                try:
                    self._engine.transport_dispatcher.close_dispatcher()
                except Exception:
                    logger.debug('Failed to close SNMP trap dispatcher cleanly', exc_info=True)
            logger.info('SNMP trap listener stopped')


def start_trap_listener(app):
    from models import SystemConfig

    with _listener_lock:
        global _listener
        if _listener and _listener.is_alive():
            return True, 'already running'

        with app.app_context():
            config = SystemConfig.get_all()

        if config.get('trap_enabled') != 'true':
            _stats['listen'] = 'disabled'
            return False, 'disabled'

        host = config.get('trap_listen_host', '0.0.0.0') or '0.0.0.0'
        port = int(config.get('trap_listen_port', '162') or 162)
        community = config.get('trap_community', 'public') or 'public'

        listener = TrapListenerThread(app, host, port, community)
        listener.start()
        listener._ready.wait(timeout=5)
        if listener.error:
            _listener = None
            return False, str(listener.error)

        _listener = listener
        return True, f'{host}:{port}'


def stop_trap_listener():
    with _listener_lock:
        global _listener
        if _listener:
            _listener.stop()
            _listener.join(timeout=3)
            _listener = None
            _stats['listen'] = 'stopped'


def restart_trap_listener(app):
    stop_trap_listener()
    return start_trap_listener(app)


def get_trap_status():
    with _listener_lock:
        running = bool(_listener and _listener.is_alive())
        return {
            **_stats,
            'running': running,
            'thread': _listener.name if running else '',
        }
