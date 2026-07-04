"""Application-wide timezone helpers."""
import os
from datetime import datetime
from zoneinfo import ZoneInfo

DEFAULT_TIMEZONE = 'Asia/Shanghai'


def get_app_timezone_name():
    """Return the configured application timezone name."""
    return (
        os.getenv('LIPPI_OPS_PULSE_TIMEZONE')
        or os.getenv('LIPPIPULSE_TIMEZONE')
        or DEFAULT_TIMEZONE
    ).strip() or DEFAULT_TIMEZONE


def get_app_timezone():
    """Return the configured application timezone object."""
    try:
        return ZoneInfo(get_app_timezone_name())
    except Exception:
        return ZoneInfo(DEFAULT_TIMEZONE)


def now_local_naive():
    """Return local app time as naive datetime for SQLite compatibility."""
    return datetime.now(get_app_timezone()).replace(tzinfo=None)


def format_local(dt, fmt='%Y-%m-%d %H:%M:%S'):
    """Format datetimes using the application timezone."""
    if not dt:
        return None
    if dt.tzinfo is None:
        return dt.strftime(fmt)
    return dt.astimezone(get_app_timezone()).strftime(fmt)
