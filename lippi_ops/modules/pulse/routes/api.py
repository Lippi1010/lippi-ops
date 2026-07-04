"""REST API routes."""

from __future__ import annotations

import csv
import io
import ipaddress
import json
import os
from datetime import datetime, timedelta
from functools import wraps

import openpyxl
import sqlalchemy as sa
from flask import Blueprint, current_app, jsonify, request, send_file, session
from openpyxl import Workbook
from lippi_ops.request_utils import resolve_client_ip

from alerts.email_alert import send_alert_email, send_email
from alerts.wechat_alert import build_alert_markdown, send_alert_wechat, send_wechat
from models import (
    AlertHistory,
    AlertNote,
    Device,
    DeviceStatusSample,
    Event,
    LoginFailure,
    MaintenanceWindow,
    SystemConfig,
    TrapIgnoreRule,
    User,
    active_maintenance_for_device,
    db,
)
from scheduler import check_device, get_device_schedule_info, get_scheduler, schedule_device, unschedule_device
from time_utils import format_local, get_app_timezone_name, now_local_naive
from trap_receiver import (
    build_trap_ignore_key,
    build_trap_ignore_rule,
    find_matching_trap_ignore,
    get_trap_status,
    load_trap_ignored_rules,
    restart_trap_listener,
)
from trap_rules import (
    CRITICAL_KEYWORDS,
    MODEL_KEYWORDS,
    RECOVERY_KEYWORDS,
    TRAP_OID_LABELS,
    WARNING_KEYWORDS,
)
from version import APP_VERSION

api_bp = Blueprint('api', __name__, url_prefix='/api')

PASSWORD_MASK = '********'
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW = timedelta(minutes=10)
ROLE_LABELS = {
    'admin': '管理员',
    'operator': '运维操作员',
    'readonly': '只读用户',
}


def cmdb_category_settings() -> dict[str, str]:
    try:
        from lippi_ops.modules.cmdb.db import category_names

        return {
            'device_groups': ','.join(category_names('asset_groups')),
            'device_departments': ','.join(category_names('departments')),
            'device_locations': ','.join(category_names('locations')),
        }
    except Exception:
        return {}


def settings_with_cmdb_categories(settings: dict) -> dict:
    merged = dict(settings or {})
    for key, value in cmdb_category_settings().items():
        merged[key] = value
    return merged


DEVICE_FIELD_LABELS = {
    'name': '设备名称',
    'ip': 'IP 地址',
    'device_type': '设备类型',
    'group_name': '分组',
    'location': '位置',
    'department': '部门',
    'description': '描述',
    'service_tag': '设备SN号',
    'snmp_version': 'SNMP 版本',
    'snmp_community': 'SNMP Community',
    'snmp_port': 'SNMP 端口',
    'snmp_username': 'SNMP 用户名',
    'snmp_auth_protocol': 'SNMP 认证协议',
    'snmp_auth_password': 'SNMP 认证密码',
    'snmp_priv_protocol': 'SNMP 加密协议',
    'snmp_priv_password': 'SNMP 加密密码',
    'check_interval': '检测间隔',
    'alert_enabled': '告警通知',
    'suppressed_alerts': '告警屏蔽',
}
IMPORT_FIELD_ALIASES = {
    '设备名称': 'name',
    'name': 'name',
    'IP 地址': 'ip',
    'IP地址': 'ip',
    'ip': 'ip',
    '设备类型': 'device_type',
    'device_type': 'device_type',
    '分组': 'group_name',
    'group_name': 'group_name',
    '位置': 'location',
    'location': 'location',
    '部门': 'department',
    'department': 'department',
    '描述': 'description',
    'description': 'description',
    '设备SN号': 'service_tag',
    '设备SN': 'service_tag',
    '设备 SN': 'service_tag',
    'SN': 'service_tag',
    'sn': 'service_tag',
    '序列号': 'service_tag',
    'service_tag': 'service_tag',
    '检测间隔(秒)': 'check_interval',
    '检测间隔': 'check_interval',
    'check_interval': 'check_interval',
    'SNMP 版本': 'snmp_version',
    'SNMP版本': 'snmp_version',
    'snmp_version': 'snmp_version',
    'SNMP Community': 'snmp_community',
    'SNMP Community/团体名': 'snmp_community',
    'snmp_community': 'snmp_community',
    'SNMP 端口': 'snmp_port',
    'SNMP端口': 'snmp_port',
    'snmp_port': 'snmp_port',
    'SNMP 用户名': 'snmp_username',
    'SNMP用户名': 'snmp_username',
    'snmp_username': 'snmp_username',
    'SNMP 认证协议': 'snmp_auth_protocol',
    'SNMP认证协议': 'snmp_auth_protocol',
    'snmp_auth_protocol': 'snmp_auth_protocol',
    'SNMP 认证密码': 'snmp_auth_password',
    'SNMP认证密码': 'snmp_auth_password',
    'snmp_auth_password': 'snmp_auth_password',
    'SNMP 加密协议': 'snmp_priv_protocol',
    'SNMP加密协议': 'snmp_priv_protocol',
    'snmp_priv_protocol': 'snmp_priv_protocol',
    'SNMP 加密密码': 'snmp_priv_password',
    'SNMP加密密码': 'snmp_priv_password',
    'snmp_priv_password': 'snmp_priv_password',
    '启用告警': 'alert_enabled',
    '告警通知': 'alert_enabled',
    'alert_enabled': 'alert_enabled',
    '告警屏蔽': 'suppressed_alerts',
    'suppressed_alerts': 'suppressed_alerts',
}
IMPORT_TEMPLATE_FIELDS = [
    '设备名称',
    'IP 地址',
    '设备类型',
    '分组',
    '位置',
    '部门',
    '描述',
    '设备SN号',
    '检测间隔(秒)',
    'SNMP 版本',
    'SNMP Community',
    'SNMP 端口',
    'SNMP 用户名',
    'SNMP 认证协议',
    'SNMP 认证密码',
    'SNMP 加密协议',
    'SNMP 加密密码',
    '启用告警',
    '告警屏蔽',
]
DEVICE_TYPE_ALIASES = {
    'icmp': 'icmp',
    'ping': 'icmp',
    '网络设备': 'icmp',
    '普通设备': 'icmp',
    'idrac': 'idrac',
    'dell idrac': 'idrac',
    '服务器idrac': 'idrac',
    '服务器 iDRAC': 'idrac',
    'trap': 'trap',
    '存储 trap': 'trap',
    '存储Trap': 'trap',
    '存储设备trap': 'trap',
}
SUPPRESSED_ALERT_ALIASES = {
    '离线': 'offline',
    '温度': 'cpu_temp',
    '风扇': 'fan',
    '电源': 'power',
    '磁盘': 'disk',
    '内存': 'memory',
    '硬件状态': 'hardware',
    'hardware': 'hardware',
    '存储 Trap': 'storage_trap',
    '存储Trap': 'storage_trap',
}
USER_FIELD_LABELS = {
    'username': '用户名',
    'role': '角色',
}
MAINTENANCE_FIELD_LABELS = {
    'name': '名称',
    'scope_type': '范围类型',
    'scope_value': '范围值',
    'start_at': '开始时间',
    'end_at': '结束时间',
    'reason': '原因',
    'enabled': '启用状态',
}
SETTING_LABELS = {
    'smtp_enabled': '邮件告警',
    'smtp_server': 'SMTP 服务器',
    'smtp_port': 'SMTP 端口',
    'smtp_ssl': 'SMTP SSL',
    'smtp_username': 'SMTP 用户名',
    'smtp_password': 'SMTP 密码',
    'smtp_from': '发件地址',
    'smtp_to': '收件地址',
    'wechat_enabled': '企业微信告警',
    'wechat_webhook_url': '企业微信 Webhook',
    'icmp_interval': 'ICMP 默认间隔',
    'snmp_interval': 'SNMP 默认间隔',
    'alert_delay_minutes': '告警通知延迟',
    'scheduler_max_workers': '调度线程数',
    'ping_timeout': 'ICMP 超时',
    'snmp_timeout': 'SNMP 超时',
    'snmp_retries': 'SNMP 重试次数',
    'auth_session_timeout': '会话有效期',
    'log_retention_days': '日志保留天数',
    'ui_theme': '界面风格',
    'trap_enabled': 'Trap 接收',
    'trap_listen_host': 'Trap 监听地址',
    'trap_listen_port': 'Trap 监听端口',
    'trap_community': 'Trap Community',
    'trap_allowed_sources': 'Trap 允许来源',
    'trap_auto_create_devices': 'Trap 自动创建设备',
    'trap_dedup_seconds': 'Trap 去重秒数',
    'trap_ignored_rules': 'Trap 忽略规则',
    'device_groups': '设备分组',
    'device_locations': '设备位置',
    'device_departments': '设备部门',
}


def current_username():
    return session.get('username', 'System')


def log_event(level, source, message, device_id=None):
    try:
        event = Event(level=level, source=source, message=f'[{current_username()}] {message}', device_id=device_id)
        db.session.add(event)
        db.session.commit()
    except Exception:
        db.session.rollback()
    try:
        from lippi_ops.db import log_audit as log_ops_audit

        log_ops_audit(
            current_username(),
            session.get('user_role', ''),
            source,
            'Lippi Pulse',
            source,
            message,
            request.remote_addr or '',
        )
    except Exception:
        pass


def login_failure_key(remote_addr: str, username: str) -> str:
    return f"{str(remote_addr or '').strip()}|{str(username or '').strip().lower()}"[:192]


def recent_login_failure_count(failure_key: str, now: datetime) -> int:
    cutoff = now - LOGIN_FAILURE_WINDOW
    try:
        LoginFailure.query.filter(LoginFailure.occurred_at < cutoff).delete(synchronize_session=False)
        count = LoginFailure.query.filter(
            LoginFailure.failure_key == failure_key,
            LoginFailure.occurred_at >= cutoff,
        ).count()
        db.session.commit()
        return count
    except Exception:
        db.session.rollback()
        return 0


def record_login_failure(failure_key: str, username: str, remote_addr: str, now: datetime) -> None:
    try:
        db.session.add(LoginFailure(
            failure_key=failure_key,
            username=str(username or '')[:64],
            remote_addr=str(remote_addr or '')[:64],
            occurred_at=now,
        ))
        db.session.commit()
    except Exception:
        db.session.rollback()


def clear_login_failures(failure_key: str) -> None:
    try:
        LoginFailure.query.filter_by(failure_key=failure_key).delete(synchronize_session=False)
        db.session.commit()
    except Exception:
        db.session.rollback()


def api_login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'error': '请先登录'}), 401
        return func(*args, **kwargs)

    return wrapper


def api_admin_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'error': '请先登录'}), 401
        if session.get('user_role') != 'admin':
            return jsonify({'error': '需要管理员权限'}), 403
        return func(*args, **kwargs)

    return wrapper


def api_operator_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'error': '请先登录'}), 401
        if session.get('user_role') not in ('admin', 'operator'):
            return jsonify({'error': '需要管理员或运维操作员权限'}), 403
        return func(*args, **kwargs)

    return wrapper


def normalize_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def normalize_csv_multiline(value):
    if value is None:
        return ''
    if isinstance(value, list):
        items = value
    else:
        items = str(value).replace('\r', '\n').replace(',', '\n').split('\n')
    return ','.join(item.strip() for item in items if str(item).strip())


def readable_value(value):
    if value in (None, ''):
        return '-'
    if isinstance(value, bool):
        return '启用' if value else '关闭'
    return str(value)


def summarize_changes(before, after, labels=None):
    labels = labels or {}
    changes = []
    for key in sorted(set(before.keys()) | set(after.keys())):
        if before.get(key) == after.get(key):
            continue
        label = labels.get(key, key)
        changes.append(f'{label}: {readable_value(before.get(key))} -> {readable_value(after.get(key))}')
    return changes


def snapshot_device(device):
    return {
        'name': device.name,
        'ip': device.ip,
        'device_type': device.device_type,
        'group_name': device.group_name,
        'location': device.location,
        'department': device.department,
        'description': device.description,
        'service_tag': device.service_tag or '',
        'snmp_version': device.snmp_version,
        'snmp_community': device.snmp_community,
        'snmp_port': device.snmp_port,
        'snmp_username': device.snmp_username,
        'snmp_auth_protocol': device.snmp_auth_protocol,
        'snmp_auth_password': '***' if device.snmp_auth_password else '',
        'snmp_priv_protocol': device.snmp_priv_protocol,
        'snmp_priv_password': '***' if device.snmp_priv_password else '',
        'check_interval': device.check_interval,
        'alert_enabled': bool(device.alert_enabled),
        'suppressed_alerts': device.suppressed_alerts or '',
    }


def snapshot_user(user):
    return {'username': user.username, 'role': user.role}


def snapshot_maintenance(window):
    return {
        'name': window.name,
        'scope_type': window.scope_type,
        'scope_value': window.scope_value,
        'start_at': window.start_at.isoformat(timespec='minutes'),
        'end_at': window.end_at.isoformat(timespec='minutes'),
        'reason': window.reason,
        'enabled': bool(window.enabled),
    }


def snapshot_settings(data):
    snapshot = {}
    for key, value in data.items():
        if key not in SETTING_LABELS:
            continue
        if 'password' in key and value:
            snapshot[key] = PASSWORD_MASK
        else:
            snapshot[key] = str(value)
    return snapshot


def append_alert_note(alert, action, note=''):
    db.session.add(
        AlertNote(
            alert_id=alert.id,
            username=current_username(),
            action=action,
            note=(note or '').strip(),
        )
    )


def refresh_trap_device_state(device):
    if not device or device.device_type != 'trap':
        return
    open_alerts = (
        AlertHistory.query.filter_by(device_id=device.id, alert_type='storage_trap')
        .filter(AlertHistory.status.in_(['active', 'acknowledged']))
        .order_by(AlertHistory.created_at.desc())
        .all()
    )
    if not open_alerts:
        device.status = 'online'
        if not device.last_online:
            device.last_online = now_local_naive()
        return

    severities = [item.severity for item in open_alerts]
    if 'critical' in severities:
        device.status = 'critical'
    elif 'warning' in severities:
        device.status = 'warning'
    else:
        device.status = 'online'


def save_trap_ignored_rules(rules):
    SystemConfig.set_value('trap_ignored_rules', json.dumps(rules, ensure_ascii=False))


def list_trap_ignored_rules():
    return [
        item.to_dict()
        for item in TrapIgnoreRule.query.filter_by(enabled=True).order_by(TrapIgnoreRule.created_at.desc()).all()
    ]


def notification_delay_minutes(config):
    try:
        return max(int(config.get('alert_delay_minutes', '0') or 0), 0)
    except Exception:
        return 0


def serialize_alert(alert, config=None, now=None):
    config = config or SystemConfig.get_all()
    now = now or now_local_naive()
    item = alert.to_dict()
    delay = notification_delay_minutes(config)
    due_at = alert.created_at + timedelta(minutes=delay) if alert.created_at else None
    email_required = config.get('smtp_enabled') == 'true'
    wechat_required = config.get('wechat_enabled') == 'true'
    sent = (not email_required or alert.notified_email) and (not wechat_required or alert.notified_wechat)
    if alert.status == 'resolved':
        notify_state = 'resolved'
    elif not email_required and not wechat_required:
        notify_state = 'disabled'
    elif sent:
        notify_state = 'sent'
    elif alert.notify_error:
        notify_state = 'failed'
    elif due_at and due_at > now:
        notify_state = 'waiting'
    else:
        notify_state = 'pending'
    item.update({
        'notify_state': notify_state,
        'notify_delay_minutes': delay,
        'notify_due_at': format_local(due_at),
    })
    return item


def parse_local_datetime(value):
    if not value:
        return None
    text = str(value).replace('Z', '')
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def validate_ip(value):
    try:
        ipaddress.ip_address(str(value).strip())
        return True
    except ValueError:
        return False


def build_trap_rule_library():
    return {
        'recovery_keywords': list(RECOVERY_KEYWORDS),
        'critical_keywords': list(CRITICAL_KEYWORDS),
        'warning_keywords': list(WARNING_KEYWORDS),
        'model_keywords': [{'match': match, 'product': product} for match, product in MODEL_KEYWORDS],
        'oid_labels': [{'prefix': prefix, 'label': label} for prefix, label in TRAP_OID_LABELS.items()],
    }


def availability_percent(up_count, total_count):
    if total_count <= 0:
        return 0.0
    return round(up_count * 100.0 / total_count, 2)


def get_availability_payload(days):
    days = max(int(days or 7), 1)
    now = now_local_naive()
    since = now - timedelta(days=days)
    up_statuses = {'online', 'warning', 'critical'}

    rows = (
        db.session.query(
            DeviceStatusSample.device_id,
            Device.name,
            Device.ip,
            Device.group_name,
            DeviceStatusSample.status,
            DeviceStatusSample.checked_at,
        )
        .join(Device, Device.id == DeviceStatusSample.device_id)
        .filter(DeviceStatusSample.checked_at >= since)
        .order_by(Device.name.asc(), DeviceStatusSample.checked_at.asc())
        .all()
    )

    per_device = {}
    for row in rows:
        item = per_device.setdefault(
            row.device_id,
            {
                'device_id': row.device_id,
                'name': row.name,
                'ip': row.ip,
                'group_name': row.group_name or '未分组',
                'samples': 0,
                'up_samples': 0,
                'last_sample': None,
            },
        )
        item['samples'] += 1
        if row.status in up_statuses:
            item['up_samples'] += 1
        item['last_sample'] = row.checked_at.strftime('%Y-%m-%d %H:%M:%S')

    devices = []
    groups = {}
    total_samples = 0
    total_up = 0

    for item in per_device.values():
        item['availability'] = availability_percent(item['up_samples'], item['samples'])
        devices.append(item)
        total_samples += item['samples']
        total_up += item['up_samples']

        group = groups.setdefault(item['group_name'], {'group_name': item['group_name'], 'devices': 0, 'samples': 0, 'up_samples': 0})
        group['devices'] += 1
        group['samples'] += item['samples']
        group['up_samples'] += item['up_samples']

    group_rows = []
    for group in groups.values():
        group_rows.append({
            'group_name': group['group_name'],
            'devices': group['devices'],
            'samples': group['samples'],
            'availability': availability_percent(group['up_samples'], group['samples']),
        })

    devices.sort(key=lambda item: (item['availability'], item['name']))
    group_rows.sort(key=lambda item: item['group_name'])

    return {
        'summary': {
            'devices': len(devices),
            'samples': total_samples,
            'availability': availability_percent(total_up, total_samples),
            'from': since.strftime('%Y-%m-%d %H:%M:%S'),
            'to': now.strftime('%Y-%m-%d %H:%M:%S'),
            'days': days,
        },
        'devices': devices,
        'groups': group_rows,
    }


def build_availability_workbook(payload):
    wb = Workbook()
    ws_summary = wb.active
    ws_summary.title = 'Summary'
    ws_summary.append(['Metric', 'Value'])
    ws_summary.append(['Devices', payload['summary']['devices']])
    ws_summary.append(['Samples', payload['summary']['samples']])
    ws_summary.append(['Availability', f"{payload['summary']['availability']}%"])
    ws_summary.append(['From', payload['summary']['from']])
    ws_summary.append(['To', payload['summary']['to']])

    ws_devices = wb.create_sheet('Devices')
    ws_devices.append(['Name', 'IP', 'Group', 'Availability', 'Samples', 'Last Sample'])
    for item in payload['devices']:
        ws_devices.append([
            item['name'],
            item['ip'],
            item['group_name'],
            item['availability'],
            item['samples'],
            item['last_sample'] or '',
        ])

    ws_groups = wb.create_sheet('Groups')
    ws_groups.append(['Group', 'Devices', 'Availability', 'Samples'])
    for item in payload['groups']:
        ws_groups.append([
            item['group_name'],
            item['devices'],
            item['availability'],
            item['samples'],
        ])

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    return stream


def map_device_payload(device, data, creating=False):
    if not data.get('name'):
        return '设备名称不能为空'
    if not data.get('ip'):
        return 'IP 地址不能为空'
    if not validate_ip(data.get('ip')):
        return 'IP 地址格式无效'

    device_type = data.get('device_type', device.device_type if device else 'icmp')
    if device_type not in ('icmp', 'idrac', 'trap'):
        return '设备类型无效'

    device.name = data.get('name', '').strip()
    device.ip = data.get('ip', '').strip()
    device.device_type = device_type
    device.group_name = data.get('group_name', '').strip() or '默认分组'
    device.location = data.get('location', '').strip()
    device.department = data.get('department', '').strip()
    device.description = data.get('description', '').strip()
    if 'service_tag' in data:
        device.service_tag = str(data.get('service_tag') or '').strip() or '-'
    elif creating and not device.service_tag:
        device.service_tag = '-'
    device.check_interval = 0 if device_type == 'trap' else max(int(data.get('check_interval', device.check_interval or 60) or 60), 10)
    device.alert_enabled = normalize_bool(data.get('alert_enabled', True), True)
    device.suppressed_alerts = normalize_csv_multiline(data.get('suppressed_alerts', ''))

    device.snmp_version = data.get('snmp_version', 'v2c') or 'v2c'
    device.snmp_community = data.get('snmp_community', 'public') or 'public'
    device.snmp_port = int(data.get('snmp_port', 161) or 161)
    device.snmp_username = data.get('snmp_username', '') or ''
    device.snmp_auth_protocol = data.get('snmp_auth_protocol', '') or ''
    auth_password = data.get('snmp_auth_password', '')
    if not creating and auth_password in (None, ''):
        auth_password = device.snmp_auth_password or ''
    device.snmp_auth_password = auth_password or ''
    device.snmp_priv_protocol = data.get('snmp_priv_protocol', '') or ''
    priv_password = data.get('snmp_priv_password', '')
    if not creating and priv_password in (None, ''):
        priv_password = device.snmp_priv_password or ''
    device.snmp_priv_password = priv_password or ''

    if device.device_type != 'idrac':
        device.snmp_version = 'v2c'

    if creating and not device.status:
        device.status = 'unknown'

    return None


def load_import_rows(file_storage):
    filename = (file_storage.filename or '').lower()
    if filename.endswith('.csv'):
        text = file_storage.read().decode('utf-8-sig')
        return list(csv.DictReader(io.StringIO(text)))
    if filename.endswith('.xlsx'):
        wb = openpyxl.load_workbook(io.BytesIO(file_storage.read()))
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [str(cell).strip() if cell is not None else '' for cell in rows[0]]
        items = []
        for row in rows[1:]:
            if not any(cell not in (None, '') for cell in row):
                continue
            items.append({headers[index]: row[index] for index in range(len(headers))})
        return items
    raise ValueError('仅支持 CSV 或 XLSX 文件')


def normalize_import_choice(value, aliases):
    text = str(value or '').strip()
    if not text:
        return ''
    key = text.lower()
    for alias, target in aliases.items():
        if key == alias.lower():
            return target
    return text


def normalize_import_bool(value):
    text = str(value or '').strip().lower()
    if text in ('启用', '是', 'true', 'yes', '1', 'on'):
        return 'true'
    if text in ('关闭', '否', 'false', 'no', '0', 'off'):
        return 'false'
    return value


def normalize_import_suppressed(value):
    if not value:
        return ''
    items = str(value).replace('，', ',').replace('、', ',').replace(';', ',').split(',')
    normalized = []
    for item in items:
        text = item.strip()
        if not text:
            continue
        normalized.append(normalize_import_choice(text, SUPPRESSED_ALERT_ALIASES))
    return ','.join(normalized)


def normalize_import_row(row):
    normalized = {}
    for key, value in (row or {}).items():
        target = IMPORT_FIELD_ALIASES.get(str(key or '').strip(), str(key or '').strip())
        if not target:
            continue
        normalized[target] = '' if value is None else value
    if 'device_type' in normalized:
        normalized['device_type'] = normalize_import_choice(normalized.get('device_type'), DEVICE_TYPE_ALIASES)
    if 'alert_enabled' in normalized:
        normalized['alert_enabled'] = normalize_import_bool(normalized.get('alert_enabled'))
    if 'suppressed_alerts' in normalized:
        normalized['suppressed_alerts'] = normalize_import_suppressed(normalized.get('suppressed_alerts'))
    return normalized


@api_bp.route('/login', methods=['POST'])
def login():
    data = request.get_json(silent=True) or {}
    username = str(data.get('username', '')).strip()
    password = str(data.get('password', ''))
    if not username or not password:
        return jsonify({'error': '请输入用户名和密码'}), 400

    remote_addr = resolve_client_ip(request.remote_addr or '', request.headers.get('X-Forwarded-For', ''))
    failure_key = login_failure_key(remote_addr, username)
    now = now_local_naive()
    if recent_login_failure_count(failure_key, now) >= LOGIN_FAILURE_LIMIT:
        log_event('warning', 'Auth', f'登录失败次数过多，临时限制账号 {username} 来源 {remote_addr}')
        return jsonify({'error': '登录失败次数过多，请 10 分钟后再试'}), 429

    user = User.query.filter_by(username=username).first()
    if not user or not user.check_password(password):
        record_login_failure(failure_key, username, remote_addr, now)
        log_event('warning', 'Auth', f'登录失败: {username} 来源 {remote_addr}')
        return jsonify({'error': '用户名或密码错误'}), 401

    clear_login_failures(failure_key)
    session.permanent = True
    session['user_id'] = user.id
    session['username'] = user.username
    session['user_role'] = user.role
    log_event('success', 'Auth', '登录成功')
    return jsonify({'success': True, 'user': user.to_dict()})


@api_bp.route('/logout', methods=['POST'])
def api_logout():
    session.clear()
    return jsonify({'success': True, 'message': '已退出登录'})


@api_bp.route('/me')
@api_login_required
def me():
    user = User.query.get(session['user_id'])
    if not user:
        session.clear()
        return jsonify({'error': '用户不存在'}), 401
    return jsonify({'user': user.to_dict()})


@api_bp.route('/users')
@api_admin_required
def list_users():
    return jsonify({'error': '账号由 Lippi Ops 统一管理'}), 410
    users = User.query.order_by(User.created_at.asc()).all()
    return jsonify({'users': [user.to_dict() for user in users]})


@api_bp.route('/users', methods=['POST'])
@api_admin_required
def create_user():
    return jsonify({'error': '账号由 Lippi Ops 统一管理'}), 410
    data = request.get_json(silent=True) or {}
    username = str(data.get('username', '')).strip()
    password = str(data.get('password', ''))
    role = str(data.get('role', 'readonly'))

    if not username or not password:
        return jsonify({'error': '用户名和密码不能为空'}), 400
    if len(password) < 4:
        return jsonify({'error': '密码至少 4 位'}), 400
    if role not in ROLE_LABELS:
        return jsonify({'error': '角色无效'}), 400
    if User.query.filter_by(username=username).first():
        return jsonify({'error': '用户名已存在'}), 400

    user = User(username=username, role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    log_event('success', 'User', f'创建用户 {username} ({ROLE_LABELS[role]})')
    return jsonify({'success': True, 'message': '用户创建成功', 'user': user.to_dict()})


@api_bp.route('/users/<int:user_id>/password', methods=['PUT'])
@api_admin_required
def change_user_password(user_id):
    return jsonify({'error': '账号由 Lippi Ops 统一管理'}), 410
    user = User.query.get_or_404(user_id)
    data = request.get_json(silent=True) or {}
    password = str(data.get('password', ''))
    if len(password) < 4:
        return jsonify({'error': '密码至少 4 位'}), 400
    user.set_password(password)
    db.session.commit()
    log_event('warning', 'User', f'修改用户密码: {user.username}')
    return jsonify({'success': True, 'message': '密码已修改'})


@api_bp.route('/users/<int:user_id>/role', methods=['PUT'])
@api_admin_required
def change_user_role(user_id):
    return jsonify({'error': '账号由 Lippi Ops 统一管理'}), 410
    user = User.query.get_or_404(user_id)
    data = request.get_json(silent=True) or {}
    role = str(data.get('role', 'readonly'))
    if role not in ROLE_LABELS:
        return jsonify({'error': '角色无效'}), 400
    before = snapshot_user(user)
    user.role = role
    db.session.commit()
    changes = summarize_changes(before, snapshot_user(user), USER_FIELD_LABELS)
    log_event('warning', 'User', f'更新用户 {user.username}: ' + '; '.join(changes))
    return jsonify({'success': True, 'message': '角色已更新'})


@api_bp.route('/users/<int:user_id>', methods=['DELETE'])
@api_admin_required
def delete_user(user_id):
    return jsonify({'error': '账号由 Lippi Ops 统一管理'}), 410
    user = User.query.get_or_404(user_id)
    if user.id == session.get('user_id'):
        return jsonify({'error': '不能删除当前登录用户'}), 400
    username = user.username
    db.session.delete(user)
    db.session.commit()
    log_event('error', 'User', f'删除用户 {username}')
    return jsonify({'success': True, 'message': '用户已删除'})


@api_bp.route('/dashboard/stats')
@api_login_required
def dashboard_stats():
    total = Device.query.count()
    online = Device.query.filter_by(status='online').count()
    offline = Device.query.filter_by(status='offline').count()
    warning = Device.query.filter_by(status='warning').count()
    critical = Device.query.filter_by(status='critical').count()
    active_alerts = AlertHistory.query.filter(AlertHistory.status.in_(['active', 'acknowledged'])).count()

    recent_alerts = (
        AlertHistory.query.filter(AlertHistory.status.in_(['active', 'acknowledged']))
        .order_by(AlertHistory.created_at.desc())
        .limit(10)
        .all()
    )

    trend = []
    today = now_local_naive().date()
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        next_day = day + timedelta(days=1)
        count = AlertHistory.query.filter(
            AlertHistory.created_at >= datetime.combine(day, datetime.min.time()),
            AlertHistory.created_at < datetime.combine(next_day, datetime.min.time()),
        ).count()
        trend.append({'date': day.strftime('%m-%d'), 'count': count})

    latency = {'0-10ms': 0, '10-50ms': 0, '50-100ms': 0, '100ms+': 0}
    for device in Device.query.filter(Device.device_type == 'icmp').all():
        value = float(device.ping_latency or 0)
        if value < 10:
            latency['0-10ms'] += 1
        elif value < 50:
            latency['10-50ms'] += 1
        elif value < 100:
            latency['50-100ms'] += 1
        else:
            latency['100ms+'] += 1

    return jsonify({
        'stats': {
            'total': total,
            'online': online,
            'offline': offline,
            'warning': warning,
            'critical': critical,
            'active_alerts': active_alerts,
        },
        'recent_alerts': [item.to_dict() for item in recent_alerts],
        'charts': {
            'trend': trend,
            'latency': latency,
        },
        'app_version': APP_VERSION,
        'timezone': get_app_timezone_name(),
    })


@api_bp.route('/devices')
@api_login_required
def list_devices():
    query = Device.query
    keyword = request.args.get('search', '').strip()
    device_type = request.args.get('type', '').strip()
    status = request.args.get('status', '').strip()
    group = request.args.get('group', '').strip()
    department = request.args.get('department', '').strip()
    location = request.args.get('location', '').strip()

    if keyword:
        like = f'%{keyword}%'
        query = query.filter(sa.or_(Device.name.ilike(like), Device.ip.ilike(like), Device.model.ilike(like), Device.service_tag.ilike(like)))
    if device_type:
        query = query.filter(Device.device_type == device_type)
    if status:
        query = query.filter(Device.status == status)
    if group:
        query = query.filter(Device.group_name == group)
    if department:
        query = query.filter(Device.department == department)
    if location:
        query = query.filter(Device.location == location)

    sort_field = request.args.get('sort', 'device').strip()
    sort_dir = request.args.get('dir', 'asc').strip().lower()
    status_rank = sa.case(
        (Device.status == 'critical', 1),
        (Device.status == 'warning', 2),
        (Device.status == 'offline', 3),
        (Device.status == 'online', 4),
        else_=5,
    )
    sort_map = {
        'device': Device.name,
        'name': Device.name,
        'ip': Device.ip,
        'device_type': Device.device_type,
        'group_info': Device.group_name,
        'model_info': Device.model,
        'service_tag': Device.service_tag,
        'status': status_rank,
        'check_interval': Device.check_interval,
        'last_check': Device.last_check,
    }
    order_expr = sort_map.get(sort_field, Device.name)
    if sort_dir == 'desc':
        query = query.order_by(sa.desc(order_expr), Device.name.asc())
    else:
        query = query.order_by(sa.asc(order_expr), Device.name.asc())

    page_arg = request.args.get('page')
    per_page_arg = request.args.get('per_page')
    if page_arg or per_page_arg:
        page = max(int(page_arg or 1), 1)
        per_page = min(max(int(per_page_arg or 100), 1), 500)
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)
        devices = pagination.items
        payload = {
            'devices': [],
            'page': pagination.page,
            'pages': pagination.pages,
            'total': pagination.total,
        }
    else:
        devices = query.all()
        payload = {'devices': [], 'page': 1, 'pages': 1, 'total': len(devices)}

    for device in devices:
        item = device.to_summary_dict()
        item['schedule'] = get_device_schedule_info(device.id)
        payload['devices'].append(item)
    return jsonify(payload)


@api_bp.route('/devices/<int:device_id>')
@api_login_required
def get_device(device_id):
    device = Device.query.get_or_404(device_id)
    data = device.to_dict()
    trap_alerts = (
        AlertHistory.query.filter_by(device_id=device.id, alert_type='storage_trap')
        .order_by(AlertHistory.created_at.desc())
        .limit(10)
        .all()
    )
    trap_events = (
        Event.query.filter_by(device_id=device.id)
        .filter(Event.source == 'SNMP Trap')
        .order_by(Event.timestamp.desc())
        .limit(10)
        .all()
    )
    data['trap_alerts'] = [item.to_dict() for item in trap_alerts]
    data['trap_events'] = [item.to_dict() for item in trap_events]
    return jsonify({'device': data})


@api_bp.route('/devices', methods=['POST'])
@api_admin_required
def create_device():
    data = request.get_json(silent=True) or {}
    device = Device()
    error = map_device_payload(device, data, creating=True)
    if error:
        return jsonify({'error': error}), 400
    if Device.query.filter(Device.ip == device.ip).first():
        return jsonify({'error': 'IP 地址已存在'}), 400

    db.session.add(device)
    db.session.commit()
    schedule_device(current_app._get_current_object(), device)
    log_event('success', 'Device', f'创建设备 {device.name} ({device.ip})', device.id)
    return jsonify({'success': True, 'message': '设备创建成功', 'device': device.to_dict()})


@api_bp.route('/devices/<int:device_id>', methods=['PUT'])
@api_admin_required
def update_device(device_id):
    device = Device.query.get_or_404(device_id)
    data = request.get_json(silent=True) or {}
    before = snapshot_device(device)
    error = map_device_payload(device, data)
    if error:
        return jsonify({'error': error}), 400
    duplicate = Device.query.filter(Device.ip == device.ip, Device.id != device.id).first()
    if duplicate:
        return jsonify({'error': 'IP 地址已存在'}), 400
    db.session.commit()
    if device.device_type == 'trap':
        unschedule_device(device.id)
    else:
        schedule_device(current_app._get_current_object(), device)
    changes = summarize_changes(before, snapshot_device(device), DEVICE_FIELD_LABELS)
    log_event('warning', 'Device', f'更新设备 {device.name}: ' + ('; '.join(changes) if changes else '无字段变化'), device.id)
    return jsonify({'success': True, 'message': '设备已更新'})


@api_bp.route('/devices/<int:device_id>', methods=['DELETE'])
@api_admin_required
def delete_device(device_id):
    device = Device.query.get_or_404(device_id)
    unschedule_device(device.id)
    name = device.name
    db.session.delete(device)
    db.session.commit()
    log_event('error', 'Device', f'删除设备 {name}')
    return jsonify({'success': True, 'message': '设备已删除'})


@api_bp.route('/devices/batch-delete', methods=['POST'])
@api_admin_required
def batch_delete_devices():
    data = request.get_json(silent=True) or {}
    ids = [int(item) for item in data.get('ids', [])]
    if not ids:
        return jsonify({'error': '未选择设备'}), 400
    devices = Device.query.filter(Device.id.in_(ids)).all()
    for device in devices:
        unschedule_device(device.id)
        db.session.delete(device)
    db.session.commit()
    log_event('error', 'Device', f'批量删除设备 {len(devices)} 台')
    return jsonify({'success': True, 'message': f'已删除 {len(devices)} 台设备'})


@api_bp.route('/devices/batch-update', methods=['POST'])
@api_admin_required
def batch_update_devices():
    data = request.get_json(silent=True) or {}
    ids = [int(item) for item in data.get('ids', [])]
    updates = data.get('updates', {}) or {}
    if not ids:
        return jsonify({'error': '未选择设备'}), 400
    if not updates:
        return jsonify({'error': '没有可更新的字段'}), 400

    devices = Device.query.filter(Device.id.in_(ids)).all()
    changed = 0
    for device in devices:
        if 'group_name' in updates:
            device.group_name = str(updates['group_name']).strip()
        if 'location' in updates:
            device.location = str(updates['location']).strip()
        if 'department' in updates:
            device.department = str(updates['department']).strip()
        if 'check_interval' in updates and device.device_type != 'trap':
            device.check_interval = max(int(updates['check_interval'] or 0), 10)
        if 'alert_enabled' in updates:
            device.alert_enabled = normalize_bool(updates['alert_enabled'], True)
        if 'suppressed_alerts' in updates:
            device.suppressed_alerts = normalize_csv_multiline(updates['suppressed_alerts'])
        changed += 1
    db.session.commit()
    for device in devices:
        if device.device_type == 'trap':
            unschedule_device(device.id)
        else:
            schedule_device(current_app._get_current_object(), device)
    log_event('warning', 'Device', f'批量更新设备 {changed} 台')
    return jsonify({'success': True, 'message': f'已更新 {changed} 台设备'})


@api_bp.route('/devices/import/template')
@api_admin_required
def download_import_template():
    headers = IMPORT_TEMPLATE_FIELDS
    sample = ['Storage-A', '192.168.1.10', 'ICMP', '默认分组', '机房A', '运维部', '', 'SN-STORAGE-001', 60, 'v2c', 'public', 161, '', '', '', '', '', '是', '']
    wb = Workbook()
    ws = wb.active
    ws.title = 'devices'
    ws.append(headers)
    ws.append(sample)
    ws.append(['iDRAC-01', '192.168.1.20', 'iDRAC', '服务器', '机房A', '运维部', '', 'SN-IDRAC-001', 120, 'v2c', 'public', 161, '', '', '', '', '', '是', '磁盘,电源'])
    ws.append(['Storage-Trap-01', '192.168.1.30', '存储 Trap', '存储', '机房B', '运维部', '', 'SN-TRAP-001', '', '', '', '', '', '', '', '', '', '是', ''])
    for cell in ws[1]:
        cell.style = 'Headline 4'
    for column_cells in ws.columns:
        width = max(len(str(cell.value or '')) for cell in column_cells) + 4
        ws.column_dimensions[column_cells[0].column_letter].width = min(max(width, 14), 28)
    data = io.BytesIO()
    wb.save(data)
    data.seek(0)
    return send_file(
        data,
        as_attachment=True,
        download_name='lippipulse-devices-template.xlsx',
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )


@api_bp.route('/devices/import', methods=['POST'])
@api_admin_required
def import_devices():
    file_storage = request.files.get('file')
    if not file_storage or not file_storage.filename:
        return jsonify({'error': '请选择导入文件'}), 400
    try:
        rows = load_import_rows(file_storage)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    imported = 0
    updated = 0
    skipped = 0
    errors = []

    for index, row in enumerate(rows, start=2):
        try:
            row = normalize_import_row(row)
            if not row.get('name') or not row.get('ip'):
                skipped += 1
                continue
            existing = Device.query.filter_by(ip=str(row.get('ip')).strip()).first()
            if existing:
                error = map_device_payload(existing, row)
                if error:
                    errors.append(f'第 {index} 行: {error}')
                    continue
                updated += 1
            else:
                device = Device()
                error = map_device_payload(device, row, creating=True)
                if error:
                    errors.append(f'第 {index} 行: {error}')
                    continue
                db.session.add(device)
                imported += 1
        except Exception as exc:
            errors.append(f'第 {index} 行: {exc}')

    db.session.commit()
    for device in Device.query.order_by(Device.id.asc()).all():
        if device.device_type == 'trap':
            unschedule_device(device.id)
        else:
            schedule_device(current_app._get_current_object(), device)

    log_event('success', 'Device', f'批量导入设备: 新增 {imported}, 更新 {updated}, 跳过 {skipped}')
    return jsonify({'success': True, 'imported': imported, 'updated': updated, 'skipped': skipped, 'errors': errors})


@api_bp.route('/devices/<int:device_id>/check', methods=['POST'])
@api_operator_required
def manual_check_device(device_id):
    device = Device.query.get_or_404(device_id)
    if device.device_type == 'trap':
        return jsonify({'error': 'Trap 设备不支持主动检测'}), 400
    app = current_app._get_current_object()
    sched = get_scheduler()
    if not sched.running:
        sched.start()
    sched.add_job(
        func=check_device,
        trigger='date',
        run_date=now_local_naive(),
        id=f'manual_device_{device.id}',
        args=[app, device.id],
        replace_existing=True,
        max_instances=1,
    )
    return jsonify({'success': True, 'message': '检测任务已执行'})


@api_bp.route('/devices/test-connection', methods=['POST'])
@api_admin_required
def test_device_connection():
    from monitors.icmp_monitor import ping_host
    from monitors.snmp_monitor import check_idrac

    data = request.get_json(silent=True) or {}
    ip = str(data.get('ip', '')).strip()
    if not ip:
        return jsonify({'error': 'IP 地址不能为空'}), 400
    if not validate_ip(ip):
        return jsonify({'error': 'IP 地址无效'}), 400

    device_type = data.get('device_type', 'icmp')
    if device_type == 'idrac':
        result = check_idrac(
            ip=ip,
            community=data.get('snmp_community', 'public'),
            port=int(data.get('snmp_port', 161) or 161),
            version=data.get('snmp_version', 'v2c'),
            username=data.get('snmp_username', ''),
            auth_protocol=data.get('snmp_auth_protocol', ''),
            auth_password=data.get('snmp_auth_password', ''),
            priv_protocol=data.get('snmp_priv_protocol', ''),
            priv_password=data.get('snmp_priv_password', ''),
        )
        if not result:
            return jsonify({'success': False, 'type': 'idrac', 'message': '检测未返回结果'})
        return jsonify({
            'success': bool(result.get('alive')),
            'type': 'idrac',
            'status': result.get('status', 'unknown'),
            'message': 'SNMP 连接成功' if result.get('alive') else 'SNMP 连接失败',
            'model': result.get('model', '-'),
            'service_tag': result.get('service_tag', '-'),
        })

    if device_type == 'trap':
        status = get_trap_status()
        return jsonify({
            'success': bool(status.get('running')),
            'type': 'trap',
            'message': 'Trap 监听中' if status.get('running') else 'Trap 未运行',
            'listener': status.get('listen', ''),
            'last_error': status.get('last_error', ''),
            'hint': '该类型为被动接收，不进行主动轮询。',
        })

    result = ping_host(ip, count=1)
    return jsonify({
        'success': bool(result.get('alive')),
        'type': 'icmp',
        'message': 'Ping 成功' if result.get('alive') else 'Ping 失败',
        'latency': result.get('latency', 0),
        'loss': result.get('loss', 100),
    })


@api_bp.route('/alerts')
@api_login_required
def list_alerts():
    page = max(int(request.args.get('page', 1) or 1), 1)
    per_page = min(max(int(request.args.get('per_page', 20) or 20), 1), 100)
    query = AlertHistory.query

    status = request.args.get('status', '').strip()
    severity = request.args.get('severity', '').strip()
    alert_type = request.args.get('alert_type', '').strip()
    notify_state = request.args.get('notify_state', '').strip()
    keyword = request.args.get('keyword', '').strip()
    if status:
        query = query.filter(AlertHistory.status == status)
    if severity:
        query = query.filter(AlertHistory.severity == severity)
    if alert_type:
        query = query.filter(AlertHistory.alert_type == alert_type)
    if keyword:
        like = f'%{keyword}%'
        query = query.filter(sa.or_(AlertHistory.message.ilike(like), AlertHistory.detail.ilike(like)))

    pagination = query.order_by(AlertHistory.created_at.desc()).paginate(page=page, per_page=per_page, error_out=False)
    config = SystemConfig.get_all()
    now = now_local_naive()
    alerts = [serialize_alert(item, config, now) for item in pagination.items]
    if notify_state:
        alerts = [item for item in alerts if item.get('notify_state') == notify_state]
    return jsonify({
        'alerts': alerts,
        'page': pagination.page,
        'pages': pagination.pages,
        'total': pagination.total,
    })


@api_bp.route('/alerts/<int:alert_id>/ack', methods=['POST'])
@api_operator_required
def acknowledge_alert(alert_id):
    alert = AlertHistory.query.get_or_404(alert_id)
    if alert.status == 'resolved':
        return jsonify({'error': '告警已解决'}), 400
    data = request.get_json(silent=True) or {}
    note = data.get('note', '')
    alert.status = 'acknowledged'
    alert.acknowledged_at = now_local_naive()
    append_alert_note(alert, 'acknowledge', note)
    db.session.commit()
    log_event('warning', 'Alert', f'确认告警 #{alert.id}: {alert.message}', alert.device_id)
    return jsonify({'success': True, 'message': '告警已确认'})


@api_bp.route('/alerts/<int:alert_id>/resolve', methods=['POST'])
@api_operator_required
def resolve_alert(alert_id):
    alert = AlertHistory.query.get_or_404(alert_id)
    if alert.status == 'resolved':
        return jsonify({'error': '告警已解决'}), 400
    data = request.get_json(silent=True) or {}
    note = data.get('note', '')
    alert.status = 'resolved'
    alert.resolved_at = now_local_naive()
    append_alert_note(alert, 'resolve', note)
    refresh_trap_device_state(alert.device)
    db.session.commit()
    log_event('success', 'Alert', f'解决告警 #{alert.id}: {alert.message}', alert.device_id)
    return jsonify({'success': True, 'message': '告警已解决'})


@api_bp.route('/alerts/<int:alert_id>/note', methods=['POST'])
@api_operator_required
def add_alert_note(alert_id):
    alert = AlertHistory.query.get_or_404(alert_id)
    data = request.get_json(silent=True) or {}
    note = str(data.get('note', '')).strip()
    if not note:
        return jsonify({'error': '备注不能为空'}), 400
    append_alert_note(alert, 'note', note)
    db.session.commit()
    log_event('info', 'Alert', f'为告警 #{alert.id} 添加备注', alert.device_id)
    return jsonify({'success': True, 'message': '备注已添加'})


@api_bp.route('/alerts/clear', methods=['POST'])
@api_admin_required
def clear_resolved_alerts():
    alerts = AlertHistory.query.filter_by(status='resolved').all()
    count = len(alerts)
    for alert in alerts:
        db.session.delete(alert)
    db.session.commit()
    log_event('warning', 'Alert', f'清理已解决告警 {count} 条')
    return jsonify({'success': True, 'message': f'已清理 {count} 条已解决告警'})


@api_bp.route('/alerts/<int:alert_id>', methods=['DELETE'])
@api_admin_required
def delete_alert(alert_id):
    alert = AlertHistory.query.get_or_404(alert_id)
    if alert.status != 'resolved':
        return jsonify({'error': '只能删除已解决的告警'}), 400
    device = alert.device
    message = alert.message
    db.session.delete(alert)
    refresh_trap_device_state(device)
    db.session.commit()
    log_event('warning', 'Alert', f'删除已解决告警 #{alert_id}: {message}', device.id if device else None)
    return jsonify({'success': True, 'message': '已删除该已解决告警'})


@api_bp.route('/alerts/batch-action', methods=['POST'])
@api_operator_required
def batch_alert_action():
    data = request.get_json(silent=True) or {}
    ids = [int(item) for item in data.get('ids', [])]
    action = data.get('action')
    note = data.get('note', '')
    if not ids:
        return jsonify({'error': '未选择告警'}), 400
    if action not in ('acknowledge', 'resolve'):
        return jsonify({'error': '操作无效'}), 400

    alerts = AlertHistory.query.filter(AlertHistory.id.in_(ids)).all()
    now = now_local_naive()
    for alert in alerts:
        if action == 'acknowledge' and alert.status != 'resolved':
            alert.status = 'acknowledged'
            alert.acknowledged_at = now
            append_alert_note(alert, 'acknowledge', note)
        elif action == 'resolve' and alert.status != 'resolved':
            alert.status = 'resolved'
            alert.resolved_at = now
            append_alert_note(alert, 'resolve', note)
            refresh_trap_device_state(alert.device)
    db.session.commit()
    log_event('warning', 'Alert', f'批量处理告警 {len(alerts)} 条, 操作={action}')
    return jsonify({'success': True, 'message': f'已处理 {len(alerts)} 条告警'})


@api_bp.route('/trap/ignored')
@api_admin_required
def get_ignored_traps():
    return jsonify({'rules': list_trap_ignored_rules()})


@api_bp.route('/trap/ignored', methods=['POST'])
@api_admin_required
def ignore_trap_alert():
    data = request.get_json(silent=True) or {}
    raw_ids = data.get('alert_ids') or data.get('ids') or []
    if data.get('alert_id'):
        raw_ids.append(data.get('alert_id'))
    alert_ids = sorted({int(item) for item in raw_ids if str(item).strip().isdigit()})
    if not alert_ids:
        return jsonify({'error': '未指定 Trap 告警'}), 400

    alerts = AlertHistory.query.filter(AlertHistory.id.in_(alert_ids)).all()
    now = now_local_naive()
    affected_count = 0
    rule_count = 0
    refreshed_devices = set()

    for alert in alerts:
        if alert.alert_type != 'storage_trap' or not alert.device:
            continue
        trap = alert._trap_meta() or alert.device._trap_snapshot()
        trap_oid = trap.get('trap_oid', '')
        source_ip = trap.get('source_ip', '') or alert.device.ip
        key = build_trap_ignore_key(alert.device_id, trap_oid, alert.message)
        rule = TrapIgnoreRule.query.filter_by(key=key).first()
        if rule:
            rule.enabled = True
            rule.device_name = alert.device.name
            rule.device_ip = alert.device.ip
            rule.source_ip = source_ip
            rule.trap_oid = trap_oid
            rule.message = alert.message
            rule.oid_label = trap.get('oid_label', '') or build_trap_ignore_rule(alert.device, source_ip, trap_oid, alert.message).get('oid_label', '')
        else:
            rule = TrapIgnoreRule(
                key=key,
                device_id=alert.device_id,
                device_name=alert.device.name,
                device_ip=alert.device.ip,
                source_ip=source_ip,
                trap_oid=trap_oid,
                message=alert.message,
                oid_label=trap.get('oid_label', '') or build_trap_ignore_rule(alert.device, source_ip, trap_oid, alert.message).get('oid_label', ''),
                created_by=current_username(),
                created_at=now,
                enabled=True,
            )
            db.session.add(rule)
            rule_count += 1

        candidates = (
            AlertHistory.query.filter_by(device_id=alert.device_id, alert_type='storage_trap', message=alert.message)
            .filter(AlertHistory.status.in_(['active', 'acknowledged']))
            .all()
        )
        for item in candidates:
            item_trap = item._trap_meta() or (item.device._trap_snapshot() if item.device else {})
            if trap_oid and item_trap.get('trap_oid', '') != trap_oid:
                continue
            item.status = 'resolved'
            item.resolved_at = now
            append_alert_note(item, 'ignore', '已加入 Trap 忽略规则，后续这台设备上的同报警字段不再接收')
            affected_count += 1
        refreshed_devices.add(alert.device_id)
        log_event(
            'warning',
            'Trap Ignore',
            f'添加 Trap 忽略规则: {alert.device.name} / {trap_oid or "-"} / {alert.message}',
            alert.device_id,
        )

    for device_id in refreshed_devices:
        device = Device.query.get(device_id)
        refresh_trap_device_state(device)
    db.session.commit()

    return jsonify({
        'success': True,
        'message': f'已启用 {rule_count or len(alerts)} 条 Trap 忽略规则，已处理 {affected_count} 条当前告警',
    })


@api_bp.route('/trap/ignored/<string:rule_key>/restore', methods=['POST'])
@api_admin_required
def restore_ignored_trap(rule_key):
    rule = TrapIgnoreRule.query.filter_by(key=rule_key, enabled=True).first()
    if not rule:
        return jsonify({'error': '未找到该忽略规则'}), 404

    rule.enabled = False
    db.session.commit()
    log_event(
        'success',
        'Trap Ignore',
        f'恢复 Trap 接收: {rule.device_name or "-"} / {rule.trap_oid or "-"} / {rule.message or "-"}',
        rule.device_id,
    )
    return jsonify({'success': True, 'message': '该 Trap 已恢复接收'})


@api_bp.route('/settings')
@api_login_required
def get_settings():
    settings = settings_with_cmdb_categories(SystemConfig.get_all())
    if session.get('user_role') != 'admin':
        settings = {
            'ui_theme': settings.get('ui_theme', 'clear'),
            'device_groups': settings.get('device_groups', ''),
            'device_departments': settings.get('device_departments', ''),
            'device_locations': settings.get('device_locations', ''),
        }
    else:
        if settings.get('smtp_password'):
            settings['smtp_password'] = PASSWORD_MASK
        if settings.get('wechat_webhook_url'):
            settings['wechat_webhook_url'] = PASSWORD_MASK
    return jsonify({'settings': settings, 'app_version': APP_VERSION, 'timezone': get_app_timezone_name()})


@api_bp.route('/settings', methods=['POST'])
@api_admin_required
def save_settings():
    data = request.get_json(silent=True) or {}
    data = dict(data)
    before = snapshot_settings(SystemConfig.get_all())

    if data.get('smtp_password') == PASSWORD_MASK:
        data.pop('smtp_password', None)
    if data.get('wechat_webhook_url') == PASSWORD_MASK:
        data.pop('wechat_webhook_url', None)

    if 'log_retention_days' in data:
        try:
            retention = int(str(data.get('log_retention_days')).strip())
        except Exception:
            return jsonify({'error': '日志保留天数必须是整数'}), 400
        if retention < 1:
            return jsonify({'error': '日志保留天数必须大于 0'}), 400

    if 'alert_delay_minutes' in data:
        try:
            delay_minutes = int(str(data.get('alert_delay_minutes')).strip() or 0)
        except Exception:
            return jsonify({'error': '告警通知延迟必须是整数'}), 400
        if delay_minutes < 0:
            return jsonify({'error': '告警通知延迟不能小于 0'}), 400

    if 'trap_listen_port' in data:
        try:
            trap_port = int(data.get('trap_listen_port'))
        except Exception:
            return jsonify({'error': 'Trap 监听端口无效'}), 400
        if trap_port <= 0 or trap_port > 65535:
            return jsonify({'error': 'Trap 监听端口必须在 1-65535'}), 400

    numeric_ranges = {
        'icmp_interval': (10, 86400, 'ICMP 默认间隔必须在 10-86400 秒之间'),
        'snmp_interval': (10, 86400, 'SNMP 默认间隔必须在 10-86400 秒之间'),
        'scheduler_max_workers': (4, 200, '调度线程数必须在 4-200 之间'),
        'ping_timeout': (1, 30, 'ICMP 超时必须在 1-30 秒之间'),
        'snmp_timeout': (1, 60, 'SNMP 超时必须在 1-60 秒之间'),
        'snmp_retries': (0, 10, 'SNMP 重试次数必须在 0-10 之间'),
        'trap_dedup_seconds': (0, 86400, 'Trap 去重秒数必须在 0-86400 之间'),
        'auth_session_timeout': (0, 87600, '会话有效期必须大于等于 0'),
    }
    for key, (minimum, maximum, message) in numeric_ranges.items():
        if key not in data:
            continue
        try:
            number = int(str(data.get(key)).strip() or 0)
        except Exception:
            return jsonify({'error': message}), 400
        if number < minimum or number > maximum:
            return jsonify({'error': message}), 400
        data[key] = str(number)

    data.pop('device_groups', None)
    data.pop('device_locations', None)
    data.pop('device_departments', None)

    for key in SystemConfig.KEYS:
        if key not in data:
            continue
        value = data[key]
        if key in ('device_groups', 'device_locations', 'device_departments', 'trap_allowed_sources'):
            value = normalize_csv_multiline(value)
        if key in ('smtp_enabled', 'smtp_ssl', 'wechat_enabled', 'trap_enabled', 'trap_auto_create_devices'):
            value = 'true' if normalize_bool(value) else 'false'
        SystemConfig.set_value(key, str(value))

    after = snapshot_settings(SystemConfig.get_all())
    changes = summarize_changes(before, after, SETTING_LABELS)
    if changes:
        log_event('warning', 'Settings', '更新系统设置: ' + '; '.join(changes))

    trap_keys = {'trap_enabled', 'trap_listen_host', 'trap_listen_port', 'trap_community'}
    if any(key in data for key in trap_keys):
        try:
            restart_trap_listener(current_app._get_current_object())
        except Exception:
            pass

    if 'auth_session_timeout' in data:
        try:
            current_app.config['AUTH_SESSION_TIMEOUT_HOURS'] = int(str(data.get('auth_session_timeout')).strip() or 24)
        except Exception:
            current_app.config['AUTH_SESSION_TIMEOUT_HOURS'] = 24

    if any(key in data for key in ('alert_delay_minutes', 'smtp_enabled', 'wechat_enabled', 'smtp_to', 'wechat_webhook_url')):
        for attr in ('_lp_config_cache', '_lp_config_last_fetch'):
            if hasattr(current_app, attr):
                delattr(current_app, attr)

    return jsonify({'success': True, 'message': '设置已保存'})


@api_bp.route('/test/email', methods=['POST'])
@api_admin_required
def test_email():
    data = request.get_json(silent=True) or {}
    smtp_password = data.get('smtp_password', '')
    if smtp_password == PASSWORD_MASK:
        smtp_password = SystemConfig.get_value('smtp_password', '')
    success, message = send_email(
        smtp_server=data.get('smtp_server', ''),
        smtp_port=data.get('smtp_port', '465'),
        smtp_ssl=data.get('smtp_ssl', 'true'),
        smtp_username=data.get('smtp_username', ''),
        smtp_password=smtp_password,
        from_addr=data.get('smtp_from', ''),
        to_addrs=data.get('smtp_to', ''),
        subject='LippiPulse Test Email',
        body_html='<div style="font-family:Segoe UI,Microsoft YaHei,sans-serif;">LippiPulse 邮件测试成功。</div>',
    )
    return jsonify({'success': success, 'message': message})


@api_bp.route('/test/wechat', methods=['POST'])
@api_admin_required
def test_wechat():
    data = request.get_json(silent=True) or {}
    webhook_url = data.get('wechat_webhook_url', '')
    if webhook_url == PASSWORD_MASK:
        webhook_url = SystemConfig.get_value('wechat_webhook_url', '')
    success, message = send_wechat(
        webhook_url,
        build_alert_markdown('LippiPulse', '127.0.0.1', 'test', 'info', '企业微信测试消息'),
    )
    return jsonify({'success': success, 'message': message})


@api_bp.route('/maintenance')
@api_admin_required
def list_maintenance():
    return jsonify({'error': '维护窗口模块已移除'}), 410
    windows = MaintenanceWindow.query.order_by(MaintenanceWindow.start_at.desc()).all()
    now = now_local_naive()
    groups = sorted({item.strip() for item in SystemConfig.get_value('device_groups', '').split(',') if item.strip()})
    devices = Device.query.order_by(Device.name.asc()).all()
    return jsonify({
        'windows': [{**item.to_dict(), 'active_now': item.is_active(now)} for item in windows],
        'groups': groups,
        'devices': [{'id': device.id, 'name': device.name, 'ip': device.ip} for device in devices],
    })


@api_bp.route('/maintenance', methods=['POST'])
@api_admin_required
def create_maintenance():
    return jsonify({'error': '维护窗口模块已移除'}), 410
    data = request.get_json(silent=True) or {}
    start_at = parse_local_datetime(data.get('start_at'))
    end_at = parse_local_datetime(data.get('end_at'))
    if not data.get('name'):
        return jsonify({'error': '维护窗口名称不能为空'}), 400
    if not start_at or not end_at or start_at >= end_at:
        return jsonify({'error': '维护时间无效'}), 400

    item = MaintenanceWindow(
        name=str(data.get('name')).strip(),
        scope_type=str(data.get('scope_type', 'all')),
        scope_value=str(data.get('scope_value', '')).strip(),
        start_at=start_at,
        end_at=end_at,
        reason=str(data.get('reason', '')).strip(),
        enabled=normalize_bool(data.get('enabled', True), True),
    )
    db.session.add(item)
    db.session.commit()
    log_event('success', 'Maintenance', f'创建维护窗口 {item.name}')
    return jsonify({'success': True, 'message': '维护窗口已创建'})


@api_bp.route('/maintenance/<int:item_id>', methods=['PUT'])
@api_admin_required
def update_maintenance(item_id):
    return jsonify({'error': '维护窗口模块已移除'}), 410
    item = MaintenanceWindow.query.get_or_404(item_id)
    data = request.get_json(silent=True) or {}
    start_at = parse_local_datetime(data.get('start_at'))
    end_at = parse_local_datetime(data.get('end_at'))
    if not data.get('name'):
        return jsonify({'error': '维护窗口名称不能为空'}), 400
    if not start_at or not end_at or start_at >= end_at:
        return jsonify({'error': '维护时间无效'}), 400

    before = snapshot_maintenance(item)
    item.name = str(data.get('name')).strip()
    item.scope_type = str(data.get('scope_type', 'all'))
    item.scope_value = str(data.get('scope_value', '')).strip()
    item.start_at = start_at
    item.end_at = end_at
    item.reason = str(data.get('reason', '')).strip()
    item.enabled = normalize_bool(data.get('enabled', True), True)
    db.session.commit()
    changes = summarize_changes(before, snapshot_maintenance(item), MAINTENANCE_FIELD_LABELS)
    log_event('warning', 'Maintenance', f'更新维护窗口 {item.name}: ' + '; '.join(changes))
    return jsonify({'success': True, 'message': '维护窗口已更新'})


@api_bp.route('/maintenance/<int:item_id>', methods=['DELETE'])
@api_admin_required
def delete_maintenance(item_id):
    return jsonify({'error': '维护窗口模块已移除'}), 410
    item = MaintenanceWindow.query.get_or_404(item_id)
    name = item.name
    db.session.delete(item)
    db.session.commit()
    log_event('error', 'Maintenance', f'删除维护窗口 {name}')
    return jsonify({'success': True, 'message': '维护窗口已删除'})


@api_bp.route('/trap/diagnostics')
@api_admin_required
def trap_diagnostics():
    status = get_trap_status()
    trap_devices = Device.query.filter_by(device_type='trap').order_by(Device.last_check.desc()).limit(20).all()
    open_trap_alerts = (
        AlertHistory.query.filter_by(alert_type='storage_trap')
        .filter(AlertHistory.status.in_(['active', 'acknowledged']))
        .order_by(AlertHistory.created_at.desc())
        .all()
    )
    recent_alerts = open_trap_alerts[:20]
    active_alerts = AlertHistory.query.filter_by(alert_type='storage_trap', status='active').count()
    acknowledged_alerts = AlertHistory.query.filter_by(alert_type='storage_trap', status='acknowledged').count()
    resolved_since = now_local_naive() - timedelta(hours=24)
    resolved_24h = (
        AlertHistory.query.filter_by(alert_type='storage_trap', status='resolved')
        .filter(AlertHistory.resolved_at >= resolved_since)
        .count()
    )
    auto_created_devices = Device.query.filter_by(device_type='trap').filter(Device.name.like('StorageTrap-%')).count()
    top_sources = (
        db.session.query(Device.ip, sa.func.count(AlertHistory.id).label('alerts'))
        .join(AlertHistory, AlertHistory.device_id == Device.id)
        .filter(AlertHistory.alert_type == 'storage_trap')
        .group_by(Device.ip)
        .order_by(sa.desc('alerts'), Device.ip.asc())
        .limit(10)
        .all()
    )
    active_device_ids = {item.device_id for item in open_trap_alerts}
    recent_events = []
    for item in (
        Event.query.filter(Event.source.in_(['SNMP Trap', 'SNMP Trap Ignore']))
        .order_by(Event.timestamp.desc())
        .limit(60)
        .all()
    ):
        if item.level == 'success' or item.device_id in active_device_ids:
            recent_events.append(item)
        if len(recent_events) >= 20:
            break

    trap_device_payload = []
    for device in trap_devices:
        open_items = [
            item for item in open_trap_alerts
            if item.device_id == device.id and item.status in ('active', 'acknowledged')
        ]
        device_payload = device.to_summary_dict()
        if open_items:
            severities = [item.severity for item in open_items]
            device_payload['status'] = 'critical' if 'critical' in severities else 'warning' if 'warning' in severities else 'online'
            device_payload['active_alert_count'] = len(open_items)
        else:
            device_payload['status'] = 'online'
            device_payload['active_alert_count'] = 0
        trap_device_payload.append(device_payload)
    return jsonify({
        'status': status,
        'summary': {
            'device_count': len(trap_devices),
            'active_alerts': active_alerts,
            'acknowledged_alerts': acknowledged_alerts,
            'resolved_24h': resolved_24h,
            'auto_created_devices': auto_created_devices,
            'last_message': status.get('last_message', ''),
            'last_source': status.get('last_source', ''),
        },
        'settings': SystemConfig.get_all(),
        'rule_library': build_trap_rule_library(),
        'recent_events': [item.to_dict() for item in recent_events],
        'recent_ignored_events': [
            item.to_dict()
            for item in Event.query.filter(Event.source == 'SNMP Trap Ignore').order_by(Event.timestamp.desc()).limit(20).all()
        ],
        'ignored_rules': list_trap_ignored_rules(),
        'trap_devices': trap_device_payload,
        'recent_alerts': [item.to_dict() for item in recent_alerts],
        'top_sources': [{'ip': ip or '-', 'alerts': alerts} for ip, alerts in top_sources],
    })


@api_bp.route('/reports/availability')
@api_login_required
def report_availability():
    return jsonify({'error': '可用率报表模块已移除'}), 410


@api_bp.route('/reports/availability/export')
@api_login_required
def export_availability():
    return jsonify({'error': '可用率报表模块已移除'}), 410


@api_bp.route('/backups')
@api_admin_required
def get_backups():
    return jsonify({'error': '数据保护由 Lippi Ops 总览统一管理，请到平台数据保护中操作'}), 410


@api_bp.route('/backups/create', methods=['POST'])
@api_admin_required
def create_backup():
    return jsonify({'error': '数据保护由 Lippi Ops 总览统一管理，请到平台数据保护中操作'}), 410


@api_bp.route('/backups/download/<path:filename>')
@api_admin_required
def download_backup(filename):
    return jsonify({'error': '数据保护由 Lippi Ops 总览统一管理，请到平台数据保护中操作'}), 410


@api_bp.route('/backups/restore', methods=['POST'])
@api_admin_required
def restore_backup():
    return jsonify({'error': '数据保护由 Lippi Ops 总览统一管理，请到平台数据保护中操作'}), 410


@api_bp.route('/events')
@api_admin_required
def list_events():
    level = request.args.get('level', '').strip()
    keyword = request.args.get('keyword', '').strip()
    limit = min(max(int(request.args.get('limit', 100) or 100), 1), 500)

    query = Event.query
    if level:
        query = query.filter(Event.level == level)
    if keyword:
        query = query.filter(Event.message.ilike(f'%{keyword}%'))
    events = query.order_by(Event.timestamp.desc()).limit(limit).all()
    return jsonify({'events': [item.to_dict() for item in events]})


@api_bp.route('/events/<int:event_id>', methods=['DELETE'])
@api_admin_required
def delete_event(event_id):
    event = Event.query.get_or_404(event_id)
    db.session.delete(event)
    db.session.commit()
    return jsonify({'success': True, 'message': '审计日志已删除'})


@api_bp.route('/events/batch-delete', methods=['POST'])
@api_admin_required
def batch_delete_events():
    data = request.get_json(silent=True) or {}
    ids = [int(item) for item in data.get('ids', [])]
    if not ids:
        return jsonify({'error': '未选择日志'}), 400
    count = Event.query.filter(Event.id.in_(ids)).delete(synchronize_session=False)
    db.session.commit()
    return jsonify({'success': True, 'message': f'已删除 {count} 条日志'})
