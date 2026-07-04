"""Dell iDRAC monitoring via SNMP."""

from __future__ import annotations

import asyncio
import logging

from inventory_identity import (
    clean_inventory_model,
    sanitize_inventory_identity,
)
from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData,
    ContextData,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    UdpTransportTarget,
    UsmUserData,
    get_cmd,
    usmAesCfb128Protocol,
    usmDESPrivProtocol,
    usmHMACMD5AuthProtocol,
    usmHMACSHAAuthProtocol,
    walk_cmd,
)

logger = logging.getLogger('lippipulse.snmp')

DELL_OID = {
    'global_status': '1.3.6.1.4.1.674.10892.5.2.1.0',
    'storage_status': '1.3.6.1.4.1.674.10892.5.2.3.0',
    'service_tag': '1.3.6.1.4.1.674.10892.5.1.3.2.0',
    'model': '1.3.6.1.4.1.674.10892.5.1.3.12.0',
    'model_alt': '1.3.6.1.4.1.674.10892.2.1.2.2.0',
    'bios_version': '1.3.6.1.4.1.674.10892.5.1.3.13.0',
    'idrac_version': '1.3.6.1.4.1.674.10892.5.1.1.8.0',
    'temp_reading': '1.3.6.1.4.1.674.10892.5.4.700.20.1.6',
    'temp_status': '1.3.6.1.4.1.674.10892.5.4.700.20.1.5',
    'temp_location': '1.3.6.1.4.1.674.10892.5.4.700.20.1.8',
    'fan_reading': '1.3.6.1.4.1.674.10892.5.4.700.12.1.6',
    'fan_status': '1.3.6.1.4.1.674.10892.5.4.700.12.1.5',
    'fan_location': '1.3.6.1.4.1.674.10892.5.4.700.12.1.8',
    'ps_status': '1.3.6.1.4.1.674.10892.5.4.600.12.1.5',
    'ps_location': '1.3.6.1.4.1.674.10892.5.4.600.12.1.8',
    'disk_name': '1.3.6.1.4.1.674.10892.5.5.1.20.130.4.1.2',
    'disk_state': '1.3.6.1.4.1.674.10892.5.5.1.20.130.4.1.4',
    'disk_component_status': '1.3.6.1.4.1.674.10892.5.5.1.20.130.4.1.24',
    'disk_smart_alert': '1.3.6.1.4.1.674.10892.5.5.1.20.130.4.1.31',
    'disk_fqdd': '1.3.6.1.4.1.674.10892.5.5.1.20.130.4.1.54',
    'disk_display_name': '1.3.6.1.4.1.674.10892.5.5.1.20.130.4.1.55',
    'virtual_disk_name': '1.3.6.1.4.1.674.10892.5.5.1.20.140.1.1.2',
    'virtual_disk_state': '1.3.6.1.4.1.674.10892.5.5.1.20.140.1.1.4',
    'virtual_disk_component_status': '1.3.6.1.4.1.674.10892.5.5.1.20.140.1.1.20',
    'virtual_disk_display_name': '1.3.6.1.4.1.674.10892.5.5.1.20.140.1.1.36',
    'mem_status': '1.3.6.1.4.1.674.10892.5.4.1100.50.1.5',
    'mem_location': '1.3.6.1.4.1.674.10892.5.4.1100.50.1.8',
    'mem_size': '1.3.6.1.4.1.674.10892.5.4.1100.50.1.14',
}

STATUS_MAP = {
    1: 'other',
    2: 'unknown',
    3: 'online',
    4: 'warning',
    5: 'critical',
    6: 'critical',
}

SEVERITY_MAP = {
    3: 'info',
    4: 'warning',
    5: 'critical',
    6: 'critical',
}

PHYSICAL_DISK_STATE_MAP = {
    1: 'unknown',
    2: 'ready',
    3: 'online',
    4: 'foreign',
    5: 'offline',
    6: 'blocked',
    7: 'failed',
    8: 'non_raid',
    9: 'removed',
    10: 'read_only',
}

PHYSICAL_DISK_STATE_SEVERITY = {
    1: 'warning',
    4: 'warning',
    5: 'critical',
    6: 'critical',
    7: 'critical',
    9: 'critical',
    10: 'warning',
}

VIRTUAL_DISK_STATE_MAP = {
    1: 'unknown',
    2: 'online',
    3: 'failed',
    4: 'degraded',
}

VIRTUAL_DISK_STATE_SEVERITY = {
    1: 'warning',
    3: 'critical',
    4: 'critical',
}

SEVERITY_RANK = {'info': 0, 'warning': 1, 'critical': 2}


def _safe_int(value, default=0):
    try:
        return int(float(str(value).strip()))
    except Exception:
        return default


def _is_no_such(value):
    text = str(value or '').lower()
    return 'no such' in text or 'endofmib' in text or 'end of mib' in text


def _clean_string(value):
    if value is None:
        return ''
    text = str(value).strip()
    if not text:
        return ''
    lower = text.lower()
    if 'no such' in lower:
        return ''
    if any(token in lower for token in ('kernel', 'build-', 'update ', ' patch ', ' linux ', ' esxi ')):
        return ''
    return text


async def _snmp_get(engine, auth, transport, oid, ip):
    try:
        error_indication, error_status, _, var_binds = await get_cmd(
            engine,
            auth,
            transport,
            ContextData(),
            ObjectType(ObjectIdentity(oid)),
        )
        if error_indication:
            logger.warning('SNMP GET failed for %s %s: %s', ip, oid, error_indication)
            return None
        if error_status:
            logger.warning('SNMP GET status for %s %s: %s', ip, oid, error_status.prettyPrint())
            return None
        for _, value in var_binds:
            if _is_no_such(value):
                return None
            return value
    except Exception as exc:
        logger.error('SNMP GET exception for %s %s: %s', ip, oid, exc)
    return None


async def _snmp_walk(engine, auth, transport, oid, ip):
    rows = []
    try:
        async for error_indication, error_status, _, var_binds in walk_cmd(
            engine,
            auth,
            transport,
            ContextData(),
            ObjectType(ObjectIdentity(oid)),
            lexicographicMode=False,
        ):
            if error_indication or error_status:
                break
            for item_oid, value in var_binds:
                if _is_no_such(value):
                    continue
                rows.append((str(item_oid), value))
    except Exception as exc:
        logger.error('SNMP WALK exception for %s %s: %s', ip, oid, exc)
    return rows


def _oid_index(oid, base_oid):
    prefix = f'{base_oid}.'
    text = str(oid)
    if text.startswith(prefix):
        return text[len(prefix):]
    return text.rsplit('.', 1)[-1]


def _walk_map(rows, base_oid):
    return {_oid_index(oid, base_oid): value for oid, value in rows}


def _index_sort_key(value):
    parts = []
    for part in str(value).split('.'):
        try:
            parts.append((0, int(part)))
        except Exception:
            parts.append((1, part))
    return parts


def _first_clean(*values, default=''):
    for value in values:
        cleaned = _clean_string(value)
        if cleaned:
            return cleaned
    return default


def _max_severity(*values):
    winner = ''
    for value in values:
        if not value:
            continue
        if SEVERITY_RANK.get(value, -1) > SEVERITY_RANK.get(winner, -1):
            winner = value
    return winner


def _status_from_severity(severity, default='online'):
    if severity == 'critical':
        return 'critical'
    if severity == 'warning':
        return 'warning'
    return default


def _object_status_severity(status_code):
    if status_code in (4, 5, 6):
        return SEVERITY_MAP.get(status_code, 'warning')
    return ''


def _bool_from_snmp(value):
    text = str(value or '').strip().lower()
    return text in ('1', 'true', 'yes', 'on')


def _build_auth(version, community, username, auth_protocol, auth_password, priv_protocol, priv_password):
    if version == 'v3':
        auth_proto = None
        priv_proto = None
        if (auth_protocol or '').upper() == 'MD5':
            auth_proto = usmHMACMD5AuthProtocol
        elif (auth_protocol or '').upper() == 'SHA':
            auth_proto = usmHMACSHAAuthProtocol
        if (priv_protocol or '').upper() == 'DES':
            priv_proto = usmDESPrivProtocol
        elif (priv_protocol or '').upper() == 'AES':
            priv_proto = usmAesCfb128Protocol

        if auth_proto and priv_proto:
            return UsmUserData(
                username or '',
                auth_password or '',
                priv_password or '',
                authProtocol=auth_proto,
                privProtocol=priv_proto,
            )
        if auth_proto:
            return UsmUserData(username or '', auth_password or '', authProtocol=auth_proto)
        return UsmUserData(username or '')

    return CommunityData(community or 'public')


async def _check_idrac_async(
    ip,
    community,
    port,
    timeout,
    retries,
    version,
    username,
    auth_protocol,
    auth_password,
    priv_protocol,
    priv_password,
):
    engine = SnmpEngine()
    auth = _build_auth(version, community, username, auth_protocol, auth_password, priv_protocol, priv_password)

    data = {
        'system': {},
        'temperatures': [],
        'fans': [],
        'power_supplies': [],
        'disks': [],
        'virtual_disks': [],
        'memory': [],
    }
    alerts = []

    fast_transport = await UdpTransportTarget.create((ip, int(port)), timeout=2, retries=0)
    global_status = await _snmp_get(engine, auth, fast_transport, DELL_OID['global_status'], ip)
    storage_status = await _snmp_get(engine, auth, fast_transport, DELL_OID['storage_status'], ip)
    if global_status is None and storage_status is None:
        return {
            'alive': False,
            'status': 'offline',
            'data': data,
            'alerts': [{
                'type': 'offline',
                'severity': 'critical',
                'message': f'iDRAC {ip} unreachable',
            }],
        }

    status_code = _safe_int(global_status, 3)
    data['system']['global_status'] = STATUS_MAP.get(status_code, 'unknown')
    data['system']['global_status_code'] = status_code
    storage_status_code = _safe_int(storage_status, 3) if storage_status is not None else None
    storage_severity = ''
    if storage_status_code is not None:
        data['system']['storage_status'] = STATUS_MAP.get(storage_status_code, 'unknown')
        data['system']['storage_status_code'] = storage_status_code
        storage_severity = _object_status_severity(storage_status_code)

    transport = await UdpTransportTarget.create((ip, int(port)), timeout=timeout, retries=retries)

    sys_keys = ['service_tag', 'model', 'bios_version', 'idrac_version']
    sys_tasks = [_snmp_get(engine, auth, transport, DELL_OID[key], ip) for key in sys_keys]
    walk_tasks = {
        'temp_readings': _snmp_walk(engine, auth, transport, DELL_OID['temp_reading'], ip),
        'temp_statuses': _snmp_walk(engine, auth, transport, DELL_OID['temp_status'], ip),
        'temp_locations': _snmp_walk(engine, auth, transport, DELL_OID['temp_location'], ip),
        'fan_readings': _snmp_walk(engine, auth, transport, DELL_OID['fan_reading'], ip),
        'fan_statuses': _snmp_walk(engine, auth, transport, DELL_OID['fan_status'], ip),
        'fan_locations': _snmp_walk(engine, auth, transport, DELL_OID['fan_location'], ip),
        'ps_statuses': _snmp_walk(engine, auth, transport, DELL_OID['ps_status'], ip),
        'ps_locations': _snmp_walk(engine, auth, transport, DELL_OID['ps_location'], ip),
        'disk_names': _snmp_walk(engine, auth, transport, DELL_OID['disk_name'], ip),
        'disk_states': _snmp_walk(engine, auth, transport, DELL_OID['disk_state'], ip),
        'disk_component_statuses': _snmp_walk(engine, auth, transport, DELL_OID['disk_component_status'], ip),
        'disk_smart_alerts': _snmp_walk(engine, auth, transport, DELL_OID['disk_smart_alert'], ip),
        'disk_fqdds': _snmp_walk(engine, auth, transport, DELL_OID['disk_fqdd'], ip),
        'disk_display_names': _snmp_walk(engine, auth, transport, DELL_OID['disk_display_name'], ip),
        'virtual_disk_names': _snmp_walk(engine, auth, transport, DELL_OID['virtual_disk_name'], ip),
        'virtual_disk_states': _snmp_walk(engine, auth, transport, DELL_OID['virtual_disk_state'], ip),
        'virtual_disk_component_statuses': _snmp_walk(engine, auth, transport, DELL_OID['virtual_disk_component_status'], ip),
        'virtual_disk_display_names': _snmp_walk(engine, auth, transport, DELL_OID['virtual_disk_display_name'], ip),
        'mem_statuses': _snmp_walk(engine, auth, transport, DELL_OID['mem_status'], ip),
        'mem_locations': _snmp_walk(engine, auth, transport, DELL_OID['mem_location'], ip),
        'mem_sizes': _snmp_walk(engine, auth, transport, DELL_OID['mem_size'], ip),
    }

    sys_values = await asyncio.gather(*sys_tasks)
    walk_values = await asyncio.gather(*walk_tasks.values())
    walk_data = dict(zip(walk_tasks.keys(), walk_values))

    raw_model = None
    raw_service_tag = None
    for key, value in zip(sys_keys, sys_values):
        if key == 'model':
            raw_model = value
            continue
        if key == 'service_tag':
            raw_service_tag = value
            continue
        cleaned = _clean_string(value)
        if cleaned:
            data['system'][key] = cleaned

    if not clean_inventory_model(raw_model):
        alt_model = await _snmp_get(engine, auth, transport, DELL_OID['model_alt'], ip)
        if clean_inventory_model(alt_model):
            raw_model = alt_model

    model, service_tag = sanitize_inventory_identity(raw_model, raw_service_tag)
    if model:
        data['system']['model'] = model
    if service_tag:
        data['system']['service_tag'] = service_tag

    for index, (_, value) in enumerate(walk_data['temp_readings']):
        status = _safe_int(walk_data['temp_statuses'][index][1], 3) if index < len(walk_data['temp_statuses']) else 3
        location = str(walk_data['temp_locations'][index][1]) if index < len(walk_data['temp_locations']) else f'Sensor {index + 1}'
        temp_c = round(_safe_int(value) / 10.0, 1)
        data['temperatures'].append({'location': location, 'temp_c': temp_c, 'status': STATUS_MAP.get(status, 'unknown')})
        if status >= 4:
            alerts.append({'type': 'cpu_temp', 'severity': SEVERITY_MAP.get(status, 'warning'), 'message': f'Temperature alert: {location} {temp_c}C'})

    for index, (_, value) in enumerate(walk_data['fan_statuses']):
        status = _safe_int(value, 3)
        location = str(walk_data['fan_locations'][index][1]) if index < len(walk_data['fan_locations']) else f'Fan {index + 1}'
        rpm = _safe_int(walk_data['fan_readings'][index][1]) if index < len(walk_data['fan_readings']) else 0
        data['fans'].append({'location': location, 'rpm': rpm, 'status': STATUS_MAP.get(status, 'unknown')})
        if status >= 4:
            alerts.append({'type': 'fan', 'severity': SEVERITY_MAP.get(status, 'warning'), 'message': f'Fan alert: {location} RPM={rpm}'})

    for index, (_, value) in enumerate(walk_data['ps_statuses']):
        status = _safe_int(value, 3)
        location = str(walk_data['ps_locations'][index][1]) if index < len(walk_data['ps_locations']) else f'Power {index + 1}'
        data['power_supplies'].append({'location': location, 'status': STATUS_MAP.get(status, 'unknown')})
        if status >= 4:
            alerts.append({'type': 'power', 'severity': SEVERITY_MAP.get(status, 'warning'), 'message': f'Power supply alert: {location}'})

    disk_names = _walk_map(walk_data['disk_names'], DELL_OID['disk_name'])
    disk_states = _walk_map(walk_data['disk_states'], DELL_OID['disk_state'])
    disk_component_statuses = _walk_map(walk_data['disk_component_statuses'], DELL_OID['disk_component_status'])
    disk_smart_alerts = _walk_map(walk_data['disk_smart_alerts'], DELL_OID['disk_smart_alert'])
    disk_fqdds = _walk_map(walk_data['disk_fqdds'], DELL_OID['disk_fqdd'])
    disk_display_names = _walk_map(walk_data['disk_display_names'], DELL_OID['disk_display_name'])
    disk_indexes = sorted(
        set(disk_names) | set(disk_states) | set(disk_component_statuses) | set(disk_smart_alerts) | set(disk_fqdds) | set(disk_display_names),
        key=_index_sort_key,
    )
    for disk_index in disk_indexes:
        state_code = _safe_int(disk_states.get(disk_index), 0)
        component_code = _safe_int(disk_component_statuses.get(disk_index), 0)
        smart_alert = _bool_from_snmp(disk_smart_alerts.get(disk_index))
        name = _first_clean(
            disk_display_names.get(disk_index),
            disk_names.get(disk_index),
            disk_fqdds.get(disk_index),
            default=f'Physical Disk {disk_index}',
        )
        state_label = PHYSICAL_DISK_STATE_MAP.get(state_code, 'unknown')
        component_label = STATUS_MAP.get(component_code, 'unknown')
        severity = _max_severity(
            PHYSICAL_DISK_STATE_SEVERITY.get(state_code, ''),
            _object_status_severity(component_code),
            'warning' if smart_alert else '',
        )
        status_label = _status_from_severity(severity, state_label if state_label != 'unknown' else component_label)
        reasons = []
        if state_code and PHYSICAL_DISK_STATE_SEVERITY.get(state_code):
            reasons.append(f'state={state_label}({state_code})')
        if component_code and _object_status_severity(component_code):
            reasons.append(f'component={component_label}({component_code})')
        if smart_alert:
            reasons.append('smart=predictive_failure')
        data['disks'].append({
            'index': disk_index,
            'name': name,
            'state': state_label,
            'component_status': component_label,
            'smart_alert': smart_alert,
            'status': status_label,
        })
        if severity:
            alerts.append({
                'type': 'disk',
                'severity': severity,
                'message': f'Physical disk alert: {name}',
                'detail': '; '.join(reasons),
            })

    virtual_disk_names = _walk_map(walk_data['virtual_disk_names'], DELL_OID['virtual_disk_name'])
    virtual_disk_states = _walk_map(walk_data['virtual_disk_states'], DELL_OID['virtual_disk_state'])
    virtual_disk_component_statuses = _walk_map(walk_data['virtual_disk_component_statuses'], DELL_OID['virtual_disk_component_status'])
    virtual_disk_display_names = _walk_map(walk_data['virtual_disk_display_names'], DELL_OID['virtual_disk_display_name'])
    virtual_indexes = sorted(
        set(virtual_disk_names) | set(virtual_disk_states) | set(virtual_disk_component_statuses) | set(virtual_disk_display_names),
        key=_index_sort_key,
    )
    for virtual_index in virtual_indexes:
        state_code = _safe_int(virtual_disk_states.get(virtual_index), 0)
        component_code = _safe_int(virtual_disk_component_statuses.get(virtual_index), 0)
        name = _first_clean(
            virtual_disk_display_names.get(virtual_index),
            virtual_disk_names.get(virtual_index),
            default=f'Virtual Disk {virtual_index}',
        )
        state_label = VIRTUAL_DISK_STATE_MAP.get(state_code, 'unknown')
        component_label = STATUS_MAP.get(component_code, 'unknown')
        severity = _max_severity(
            VIRTUAL_DISK_STATE_SEVERITY.get(state_code, ''),
            _object_status_severity(component_code),
        )
        status_label = _status_from_severity(severity, state_label if state_label != 'unknown' else component_label)
        reasons = []
        if state_code and VIRTUAL_DISK_STATE_SEVERITY.get(state_code):
            reasons.append(f'state={state_label}({state_code})')
        if component_code and _object_status_severity(component_code):
            reasons.append(f'component={component_label}({component_code})')
        data['virtual_disks'].append({
            'index': virtual_index,
            'name': name,
            'state': state_label,
            'component_status': component_label,
            'status': status_label,
        })
        if severity:
            alerts.append({
                'type': 'disk',
                'severity': severity,
                'message': f'Virtual disk alert: {name}',
                'detail': '; '.join(reasons),
            })

    if storage_severity and not any(item.get('type') == 'disk' for item in alerts):
        alerts.append({
            'type': 'disk',
            'severity': storage_severity,
            'message': f'Storage status alert: {STATUS_MAP.get(storage_status_code, "unknown")}',
            'detail': f'globalStorageStatus={storage_status_code}; no physical or virtual disk detail returned',
        })

    for index, (_, value) in enumerate(walk_data['mem_statuses']):
        status = _safe_int(value, 3)
        location = str(walk_data['mem_locations'][index][1]) if index < len(walk_data['mem_locations']) else f'DIMM {index + 1}'
        size_kb = _safe_int(walk_data['mem_sizes'][index][1]) if index < len(walk_data['mem_sizes']) else 0
        size_gb = round(size_kb / 1024 / 1024, 1) if size_kb > 0 else 0
        data['memory'].append({'location': location, 'size_gb': size_gb, 'status': STATUS_MAP.get(status, 'unknown')})
        if status >= 4:
            alerts.append({'type': 'memory', 'severity': SEVERITY_MAP.get(status, 'warning'), 'message': f'Memory alert: {location} {size_gb}GB'})

    global_severity = _object_status_severity(status_code)
    specific_severity = _max_severity(*(item.get('severity', '') for item in alerts))
    if (
        global_severity
        and SEVERITY_RANK.get(global_severity, -1) > SEVERITY_RANK.get(specific_severity, -1)
    ):
        alerts.append({
            'type': 'hardware',
            'severity': global_severity,
            'message': f'iDRAC hardware status alert: {STATUS_MAP.get(status_code, "unknown")}',
            'detail': f'globalSystemStatus={status_code}',
        })

    device_severity = _max_severity(
        global_severity,
        _object_status_severity(storage_status_code),
        *(item.get('severity', '') for item in alerts),
    )
    device_status = _status_from_severity(device_severity, 'online')

    return {
        'alive': True,
        'status': device_status,
        'data': data,
        'alerts': alerts,
        'message': 'SNMP check succeeded',
        'model': data['system'].get('model', '-'),
        'service_tag': data['system'].get('service_tag', '-'),
    }


def check_idrac(
    ip,
    community='public',
    port=161,
    timeout=3,
    retries=1,
    version='v2c',
    username='',
    auth_protocol='',
    auth_password='',
    priv_protocol='',
    priv_password='',
):
    try:
        coro = _check_idrac_async(
            ip,
            community,
            port,
            timeout,
            retries,
            version,
            username,
            auth_protocol,
            auth_password,
            priv_protocol,
            priv_password,
        )
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        if running_loop and running_loop.is_running():
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(asyncio.run, coro).result()
        return asyncio.run(coro)
    except RuntimeError as exc:
        if 'shutdown' in str(exc).lower():
            return None
        raise
