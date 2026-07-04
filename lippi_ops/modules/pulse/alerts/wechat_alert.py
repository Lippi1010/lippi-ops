"""Enterprise WeChat notifications."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from datetime import datetime
from html import escape

logger = logging.getLogger('lippipulse.wechat')


def send_wechat(webhook_url: str, content: str):
    try:
        payload = {
            'msgtype': 'markdown',
            'markdown': {'content': content},
        }
        data = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(
            webhook_url,
            data=data,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.loads(resp.read().decode('utf-8'))
        if result.get('errcode') == 0:
            logger.info('WeChat message sent')
            return True, '发送成功'
        message = result.get('errmsg', '未知错误')
        logger.warning('WeChat message failed: %s', message)
        return False, message
    except urllib.error.URLError as exc:
        logger.error('WeChat send failed: %s', exc)
        return False, f'网络错误: {exc}'
    except Exception as exc:
        logger.error('WeChat send failed: %s', exc)
        return False, str(exc)


def build_alert_markdown(device_name, device_ip, alert_type, severity, message, detail=''):
    labels = {
        'info': ('信息', 'info', 'ℹ️'),
        'warning': ('警告', 'warning', '⚠️'),
        'critical': ('严重', 'red', '🔴'),
    }
    severity_name, color, icon = labels.get(severity, (severity, 'comment', '🔔'))
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    safe_device_name = _escape_markdown(device_name)
    safe_device_ip = _escape_markdown(device_ip)
    safe_alert_type = _escape_markdown(alert_type)
    safe_message = _escape_markdown(message)
    safe_detail = _escape_markdown(detail)
    content = (
        f"{icon} **LippiPulse 告警通知**\n"
        f"> 级别: <font color=\"{color}\">{severity_name}</font>\n"
        f"> 设备: **{safe_device_name}** ({safe_device_ip})\n"
        f"> 类型: {safe_alert_type}\n"
        f"> 内容: {safe_message}\n"
        f"> 时间: {now}"
    )
    if detail:
        content += f"\n> 详情: {safe_detail}"
    return content


def send_alert_wechat(config, device_name, device_ip, alert_type, severity, message, detail=''):
    if config.get('wechat_enabled') != 'true':
        return False, '企业微信告警未启用'
    webhook_url = config.get('wechat_webhook_url', '').strip()
    if not webhook_url:
        return False, 'Webhook 未配置'
    return send_wechat(
        webhook_url,
        build_alert_markdown(device_name, device_ip, alert_type, severity, message, detail),
    )


def _escape_markdown(value) -> str:
    text = escape(str(value or ""), quote=False)
    return text.replace("`", "\\`").replace("*", "\\*").replace("_", "\\_")
