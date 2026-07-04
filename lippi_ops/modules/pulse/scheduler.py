"""Background monitoring scheduler."""

from __future__ import annotations

import atexit
import json
import logging
import signal
from datetime import timedelta

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
import sqlalchemy as sa

from alerts.email_alert import send_alert_email
from alerts.wechat_alert import send_alert_wechat
from inventory_identity import sanitize_inventory_identity
from time_utils import now_local_naive

logger = logging.getLogger('lippipulse.scheduler')

scheduler = None


def shutdown_scheduler():
    global scheduler
    if scheduler and scheduler.running:
        try:
            scheduler.shutdown(wait=False)
        except Exception:
            logger.exception('Failed to shut down scheduler')


atexit.register(shutdown_scheduler)


def _signal_handler(signum, frame):  # noqa: ARG001
    shutdown_scheduler()


try:
    signal.signal(signal.SIGTERM, _signal_handler)
    signal.signal(signal.SIGINT, _signal_handler)
except Exception:
    logger.debug('Signal handlers are not available in this runtime', exc_info=True)


def _safe_positive_int(value, default, minimum=1, maximum=None):
    try:
        number = int(value)
    except Exception:
        number = default
    number = max(number, minimum)
    if maximum is not None:
        number = min(number, maximum)
    return number


def get_scheduler(max_workers=None):
    global scheduler
    if scheduler is None:
        worker_count = _safe_positive_int(max_workers or 40, 40, 4, 200)
        scheduler = BackgroundScheduler(
            executors={'default': ThreadPoolExecutor(worker_count)},
            job_defaults={
                'coalesce': True,
                'max_instances': 5,
                'misfire_grace_time': 120,
            },
            daemon=True,
        )
    return scheduler


def _get_cached_config(app):
    with app.app_context():
        from models import SystemConfig

        now = now_local_naive()
        if not hasattr(app, '_lp_config_cache'):
            app._lp_config_cache = SystemConfig.get_all()
            app._lp_config_last_fetch = now
        elif (now - app._lp_config_last_fetch).total_seconds() > 60:
            app._lp_config_cache = SystemConfig.get_all()
            app._lp_config_last_fetch = now
        return app._lp_config_cache


def _maybe_send_recovery(config, device_name, device_ip, messages):
    if not messages:
        return
    email_enabled = config.get('smtp_enabled') == 'true'
    wechat_enabled = config.get('wechat_enabled') == 'true'
    for message in messages:
        if email_enabled:
            send_alert_email(config, device_name, device_ip, 'recovery', 'info', message)
        if wechat_enabled:
            send_alert_wechat(config, device_name, device_ip, 'recovery', 'info', message)


def _send_pending_notifications(device, alerts, config):
    now = now_local_naive()
    for alert in alerts:
        email_ok = bool(alert.notified_email) or config.get('smtp_enabled') != 'true'
        wechat_ok = bool(alert.notified_wechat) or config.get('wechat_enabled') != 'true'
        errors = []
        attempted = False

        if config.get('smtp_enabled') == 'true' and not alert.notified_email:
            attempted = True
            alert.email_notify_attempts = (alert.email_notify_attempts or 0) + 1
            email_ok, email_message = send_alert_email(
                config,
                device.name,
                device.ip,
                alert.alert_type,
                alert.severity,
                alert.message,
                alert.detail or '',
            )
            if not email_ok:
                errors.append(f'Email: {email_message}')
        if config.get('wechat_enabled') == 'true' and not alert.notified_wechat:
            attempted = True
            alert.wechat_notify_attempts = (alert.wechat_notify_attempts or 0) + 1
            wechat_ok, wechat_message = send_alert_wechat(
                config,
                device.name,
                device.ip,
                alert.alert_type,
                alert.severity,
                alert.message,
                alert.detail or '',
            )
            if not wechat_ok:
                errors.append(f'WeChat: {wechat_message}')

        alert.notified_email = email_ok
        alert.notified_wechat = wechat_ok
        if attempted:
            alert.last_notify_attempt_at = now
            alert.notify_error = '; '.join(errors)[:1000] if errors else ''


def _notification_delay_minutes(config):
    try:
        return max(int(config.get('alert_delay_minutes', '0') or 0), 0)
    except Exception:
        return 0


def _notification_delay_passed(alert, now, config):
    delay_minutes = _notification_delay_minutes(config)
    if delay_minutes <= 0:
        return True
    if not alert.created_at:
        return True
    return now - alert.created_at >= timedelta(minutes=delay_minutes)


def _offline_delay_passed(device, now, config):
    delay_minutes = max(int(config.get('alert_delay_minutes', '0') or 0), 0)
    if delay_minutes <= 0:
        return True
    if device.last_online is None:
        return True
    return now - device.last_online >= timedelta(minutes=delay_minutes)


def check_device(app, device_id):
    config = _get_cached_config(app)

    with app.app_context():
        from models import (
            AlertHistory,
            Device,
            DeviceStatusSample,
            Event,
            active_maintenance_for_device,
            db,
        )

        device = Device.query.get(device_id)
        if not device or device.device_type == 'trap':
            return

        now = now_local_naive()
        try:
            if device.device_type == 'icmp':
                from monitors.icmp_monitor import ping_host

                ping_count = 1 if device.status == 'online' else 3
                ping_timeout = _safe_positive_int(config.get('ping_timeout', 4), 4, 1, 30)
                result = ping_host(device.ip, count=ping_count, timeout=ping_timeout)
                result_type = 'icmp'
            else:
                from monitors.snmp_monitor import check_idrac

                snmp_timeout = _safe_positive_int(config.get('snmp_timeout', 10), 10, 1, 60)
                snmp_retries = _safe_positive_int(config.get('snmp_retries', 2), 2, 0, 10)
                result = check_idrac(
                    ip=device.ip,
                    community=device.snmp_community,
                    port=device.snmp_port,
                    timeout=snmp_timeout,
                    retries=snmp_retries,
                    version=device.snmp_version,
                    username=device.snmp_username,
                    auth_protocol=device.snmp_auth_protocol,
                    auth_password=device.snmp_auth_password,
                    priv_protocol=device.snmp_priv_protocol,
                    priv_password=device.snmp_priv_password,
                )
                result_type = 'idrac'
        except RuntimeError as exc:
            if 'shutdown' in str(exc).lower():
                return
            logger.error('Device check runtime error for %s: %s', device.name, exc)
            return
        except Exception as exc:
            logger.error('Device check failed for %s: %s', device.name, exc)
            return

        if not result:
            return

        maintenance = active_maintenance_for_device(device, now)
        suppressed = {item.strip() for item in (device.suppressed_alerts or '').split(',') if item.strip()}
        old_status = device.status or 'unknown'
        recovery_messages = []

        try:
            if result_type == 'icmp':
                device.ping_latency = result.get('latency', 0) or 0
                device.ping_loss = result.get('loss', 100) or 0
                device.status = 'online' if result.get('alive') else 'offline'
                if result.get('alive'):
                    device.last_online = now

                existing_offline = AlertHistory.query.filter_by(
                    device_id=device.id,
                    alert_type='offline',
                ).filter(AlertHistory.status.in_(['active', 'acknowledged'])).first()

                if device.status == 'offline' and 'offline' not in suppressed:
                    if not existing_offline:
                        alert = AlertHistory(
                            device_id=device.id,
                            alert_type='offline',
                            severity='critical',
                            message=f'{device.name} ({device.ip}) offline',
                            detail=result.get('detail', ''),
                        )
                        if maintenance or not device.alert_enabled:
                            alert.notified_email = True
                            alert.notified_wechat = True
                        if maintenance:
                            alert.detail = (alert.detail or '') + f'\nSuppressed by maintenance window: {maintenance.name}'
                        db.session.add(alert)
                        db.session.add(Event(level='error', source='Monitor', message=f'Device offline: {device.name}', device_id=device.id))
                elif device.status == 'online':
                    pending = AlertHistory.query.filter_by(
                        device_id=device.id,
                        alert_type='offline',
                    ).filter(AlertHistory.status.in_(['active', 'acknowledged'])).all()
                    if pending:
                        notified_any = any(item.notified_email or item.notified_wechat for item in pending)
                        for item in pending:
                            item.status = 'resolved'
                            item.resolved_at = now
                        db.session.add(Event(level='success', source='Monitor', message=f'Device recovered: {device.name}', device_id=device.id))
                        if notified_any:
                            recovery_messages.append(f'{device.name} ({device.ip}) has recovered')

            else:
                device.status = result.get('status', 'unknown')
                if result.get('alive'):
                    device.last_online = now

                system_info = result.get('data', {}).get('system', {})
                model, service_tag = sanitize_inventory_identity(
                    system_info.get('model') or device.model,
                    system_info.get('service_tag') or device.service_tag,
                )
                device.model = model or '-'
                device.service_tag = service_tag or '-'
                device.last_inventory = now
                device.idrac_data = json.dumps(result.get('data', {}), ensure_ascii=False)

                if result.get('alive'):
                    pending_offline = AlertHistory.query.filter_by(
                        device_id=device.id,
                        alert_type='offline',
                    ).filter(AlertHistory.status.in_(['active', 'acknowledged'])).all()
                    if pending_offline:
                        notified_any = any(item.notified_email or item.notified_wechat for item in pending_offline)
                        for item in pending_offline:
                            item.status = 'resolved'
                            item.resolved_at = now
                        db.session.add(Event(level='success', source='Monitor', message=f'iDRAC reachable again: {device.name}', device_id=device.id))
                        if notified_any:
                            recovery_messages.append(f'{device.name} ({device.ip}) is reachable again')

                current_messages = set()
                for alert_input in result.get('alerts', []):
                    alert_type = alert_input.get('type', 'warning')
                    message = alert_input.get('message', 'Hardware alert')
                    current_messages.add((alert_type, message))
                    if alert_type in suppressed:
                        continue
                    existing = AlertHistory.query.filter_by(
                        device_id=device.id,
                        alert_type=alert_type,
                        message=message,
                    ).filter(AlertHistory.status.in_(['active', 'acknowledged'])).first()
                    if existing:
                        continue

                    alert = AlertHistory(
                        device_id=device.id,
                        alert_type=alert_type,
                        severity=alert_input.get('severity', 'warning'),
                        message=message,
                        detail=alert_input.get('detail', ''),
                    )
                    if maintenance or not device.alert_enabled:
                        alert.notified_email = True
                        alert.notified_wechat = True
                    if maintenance:
                        alert.detail = (alert.detail or '') + f'\nSuppressed by maintenance window: {maintenance.name}'
                    db.session.add(alert)
                    db.session.add(Event(
                        level='critical' if alert.severity == 'critical' else 'warning',
                        source='Monitor',
                        message=f'Hardware alert: {message}',
                        device_id=device.id,
                    ))

                if result.get('alive'):
                    pending_hw = AlertHistory.query.filter(
                        AlertHistory.device_id == device.id,
                        AlertHistory.alert_type != 'offline',
                        AlertHistory.status.in_(['active', 'acknowledged']),
                    ).all()
                    resolved_count = 0
                    notified_any = False
                    for item in pending_hw:
                        if (item.alert_type, item.message) in current_messages:
                            continue
                        if item.notified_email or item.notified_wechat:
                            notified_any = True
                        item.status = 'resolved'
                        item.resolved_at = now
                        resolved_count += 1
                    if resolved_count:
                        db.session.add(Event(level='success', source='Monitor', message=f'Hardware alerts cleared: {device.name}', device_id=device.id))
                        if notified_any:
                            recovery_messages.append(f'{device.name} ({device.ip}) hardware status has recovered')

            if old_status != device.status:
                db.session.add(Event(
                    level='info',
                    source='Monitor',
                    message=f'Status changed: {device.name} {old_status} -> {device.status}',
                    device_id=device.id,
                ))

            device.last_check = now
            db.session.add(DeviceStatusSample(
                device_id=device.id,
                status=device.status or 'unknown',
                latency=device.ping_latency or 0,
                loss=device.ping_loss or 0,
                checked_at=now,
            ))
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            logger.exception('Failed to persist monitoring result for %s: %s', device.name, exc)
            return

        try:
            if not maintenance and device.alert_enabled:
                pending_notify = AlertHistory.query.filter(
                    AlertHistory.device_id == device.id,
                    AlertHistory.status.in_(['active', 'acknowledged']),
                    sa.or_(AlertHistory.notified_email.is_(False), AlertHistory.notified_wechat.is_(False)),
                ).all()
                pending_notify = [alert for alert in pending_notify if _notification_delay_passed(alert, now_local_naive(), config)]
                if pending_notify:
                    _send_pending_notifications(device, pending_notify, config)
                    db.session.commit()
            _maybe_send_recovery(config, device.name, device.ip, recovery_messages)
        except Exception as exc:
            db.session.rollback()
            logger.exception('Failed to send notifications for %s: %s', device.name, exc)


def process_pending_notifications(app):
    config = _get_cached_config(app)
    now = now_local_naive()
    with app.app_context():
        from models import AlertHistory, db

        try:
            alerts = AlertHistory.query.filter(
                AlertHistory.status.in_(['active', 'acknowledged']),
                sa.or_(AlertHistory.notified_email.is_(False), AlertHistory.notified_wechat.is_(False)),
            ).all()
            due_by_device = {}
            for alert in alerts:
                device = alert.device
                if not device or not device.alert_enabled:
                    continue
                if not _notification_delay_passed(alert, now, config):
                    continue
                due_by_device.setdefault(device.id, {'device': device, 'alerts': []})['alerts'].append(alert)

            for item in due_by_device.values():
                _send_pending_notifications(item['device'], item['alerts'], config)

            if due_by_device:
                db.session.commit()
        except Exception as exc:
            db.session.rollback()
            logger.exception('Pending notification processing failed: %s', exc)


def rotate_logs(app):
    with app.app_context():
        from models import AlertHistory, DeviceStatusSample, Event, SystemConfig, db

        now = now_local_naive()
        try:
            retention_days = int(SystemConfig.get_value('log_retention_days', '3') or 3)
        except Exception:
            retention_days = 3
        retention_days = max(retention_days, 1)

        event_limit = now - timedelta(days=retention_days)
        sample_limit = now - timedelta(days=max(retention_days, 90))

        try:
            Event.query.filter(Event.timestamp < event_limit).delete()
            old_alerts = AlertHistory.query.filter(
                AlertHistory.status == 'resolved',
                AlertHistory.resolved_at.is_not(None),
                AlertHistory.resolved_at < event_limit,
            ).all()
            for alert in old_alerts:
                db.session.delete(alert)
            DeviceStatusSample.query.filter(DeviceStatusSample.checked_at < sample_limit).delete()
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            logger.exception('Log rotation failed: %s', exc)


def schedule_device(app, device):
    sched = get_scheduler()
    job_id = f'device_{device.id}'
    try:
        sched.remove_job(job_id)
    except Exception:
        logger.debug('No existing scheduler job to remove for %s', job_id, exc_info=True)

    if device.device_type == 'trap':
        return

    interval = int(device.check_interval or 0)
    if interval <= 0:
        config = _get_cached_config(app)
        if device.device_type == 'idrac':
            interval = int(config.get('snmp_interval', '120') or 120)
        else:
            interval = int(config.get('icmp_interval', '60') or 60)
    interval = max(interval, 10)
    stagger_window = max(1, min(interval, 30))
    first_delay = ((int(device.id or 1) - 1) % stagger_window) + 1

    sched.add_job(
        func=check_device,
        trigger='interval',
        seconds=interval,
        id=job_id,
        args=[app, device.id],
        replace_existing=True,
        max_instances=1,
        jitter=min(15, max(1, interval // 6)),
        next_run_time=now_local_naive() + timedelta(seconds=first_delay),
    )


def unschedule_device(device_id):
    sched = get_scheduler()
    try:
        sched.remove_job(f'device_{device_id}')
    except Exception:
        logger.debug('No scheduler job to remove for device %s', device_id, exc_info=True)


def get_device_schedule_info(device_id):
    sched = get_scheduler()
    job = sched.get_job(f'device_{device_id}')
    if not job:
        return {'scheduled': False, 'next_run_time': ''}
    next_run = job.next_run_time
    return {
        'scheduled': True,
        'next_run_time': next_run.strftime('%Y-%m-%d %H:%M:%S') if next_run else '',
    }


def init_scheduler(app):
    with app.app_context():
        from models import SystemConfig

        max_workers = _safe_positive_int(SystemConfig.get_value('scheduler_max_workers', '40'), 40, 4, 200)

    sched = get_scheduler(max_workers=max_workers)
    if not sched.running:
        sched.start()

    with app.app_context():
        from models import Device

        for device in Device.query.order_by(Device.id.asc()).all():
            schedule_device(app, device)

    try:
        sched.add_job(
            func=rotate_logs,
            trigger='interval',
            hours=6,
            id='rotate_logs',
            args=[app],
            replace_existing=True,
        )
    except Exception:
        logger.exception('Failed to schedule log rotation job')

    try:
        sched.add_job(
            func=process_pending_notifications,
            trigger='interval',
            minutes=1,
            id='pending_notifications',
            args=[app],
            replace_existing=True,
            max_instances=1,
            next_run_time=now_local_naive() + timedelta(seconds=30),
        )
    except Exception:
        logger.exception('Failed to schedule pending notification job')

    logger.info('Scheduler initialized')
