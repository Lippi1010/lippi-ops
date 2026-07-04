"""SMTP email notifications."""

from __future__ import annotations

import logging
import smtplib
import ssl
from html import escape
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger('lippipulse.email')


def send_email(
    smtp_server,
    smtp_port,
    smtp_ssl,
    smtp_username,
    smtp_password,
    from_addr,
    to_addrs,
    subject,
    body_html,
):
    try:
        recipients = to_addrs
        if isinstance(recipients, str):
            recipients = [item.strip() for item in recipients.split(',') if item.strip()]
        if not recipients:
            return False, '未配置收件人'

        msg = MIMEMultipart('alternative')
        msg['From'] = from_addr
        msg['To'] = ', '.join(recipients)
        msg['Subject'] = subject
        msg.attach(MIMEText(body_html, 'html', 'utf-8'))

        port = int(smtp_port or 465)
        ssl_enabled = str(smtp_ssl).lower() in ('1', 'true', 'yes', 'on')
        context = ssl.create_default_context()
        if ssl_enabled:
            server = smtplib.SMTP_SSL(smtp_server, port, timeout=30, context=context)
        else:
            server = smtplib.SMTP(smtp_server, port, timeout=30)
            server.starttls(context=context)

        if smtp_username and smtp_password:
            server.login(smtp_username, smtp_password)

        server.sendmail(from_addr, recipients, msg.as_string())
        server.quit()
        logger.info('Email sent: %s -> %s', subject, recipients)
        return True, '发送成功'
    except Exception as exc:
        logger.error('Email send failed: %s', exc)
        return False, str(exc)


def build_alert_email(device_name, device_ip, alert_type, severity, message, detail=''):
    colors = {
        'info': '#2563eb',
        'warning': '#d97706',
        'critical': '#dc2626',
    }
    labels = {
        'info': '信息',
        'warning': '警告',
        'critical': '严重',
    }
    color = colors.get(severity, '#6b7280')
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    safe_device_name = escape(str(device_name or ''))
    safe_device_ip = escape(str(device_ip or ''))
    safe_alert_type = escape(str(alert_type or ''))
    safe_message = escape(str(message or ''))
    safe_detail = escape(str(detail or ''))

    detail_block = (
        f"<div style='margin-top:16px;padding:12px;border-radius:10px;background:#f8fafc;color:#334155;'>"
        f"{safe_detail}</div>"
        if detail
        else ''
    )

    return f"""
    <div style="max-width:640px;margin:0 auto;font-family:'Microsoft YaHei','Segoe UI',sans-serif;">
        <div style="padding:18px 22px;background:#0f172a;color:#fff;border-radius:16px 16px 0 0;">
            <h2 style="margin:0;font-size:20px;">LippiPulse 告警通知</h2>
        </div>
        <div style="padding:22px;border:1px solid #e2e8f0;border-top:none;border-radius:0 0 16px 16px;background:#fff;">
            <div style="display:inline-block;padding:6px 12px;border-radius:999px;background:{color}16;color:{color};font-weight:700;">
                {escape(str(labels.get(severity, severity)))}
            </div>
            <table style="width:100%;margin-top:16px;border-collapse:collapse;font-size:14px;color:#1e293b;">
                <tr><td style="padding:8px 0;width:90px;color:#64748b;">设备</td><td style="padding:8px 0;">{safe_device_name}</td></tr>
                <tr><td style="padding:8px 0;color:#64748b;">IP</td><td style="padding:8px 0;">{safe_device_ip}</td></tr>
                <tr><td style="padding:8px 0;color:#64748b;">类型</td><td style="padding:8px 0;">{safe_alert_type}</td></tr>
                <tr><td style="padding:8px 0;color:#64748b;">内容</td><td style="padding:8px 0;">{safe_message}</td></tr>
                <tr><td style="padding:8px 0;color:#64748b;">时间</td><td style="padding:8px 0;">{now}</td></tr>
            </table>
            {detail_block}
        </div>
    </div>
    """


def send_alert_email(config, device_name, device_ip, alert_type, severity, message, detail=''):
    if config.get('smtp_enabled') != 'true':
        return False, '邮件告警未启用'
    if not config.get('smtp_server') or not config.get('smtp_from'):
        return False, 'SMTP 配置不完整'

    subject = f"[LippiPulse][{severity.upper()}] {device_name} - {message}"
    return send_email(
        smtp_server=config.get('smtp_server', ''),
        smtp_port=config.get('smtp_port', '465'),
        smtp_ssl=config.get('smtp_ssl', 'true'),
        smtp_username=config.get('smtp_username', ''),
        smtp_password=config.get('smtp_password', ''),
        from_addr=config.get('smtp_from', ''),
        to_addrs=config.get('smtp_to', ''),
        subject=subject,
        body_html=build_alert_email(device_name, device_ip, alert_type, severity, message, detail),
    )
