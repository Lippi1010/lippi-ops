"""Application configuration."""

import os
import secrets

from version import APP_VERSION

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, '..', '..', '..'))
DEFAULT_DATA_DIR = os.path.join(ROOT_DIR, 'data', 'pulse')
DATA_DIR = os.getenv(
    'LIPPI_OPS_PULSE_DATA_DIR',
    os.getenv('LIPPIPULSE_DATA_DIR', DEFAULT_DATA_DIR),
)


def _database_uri() -> str:
    value = (
        os.getenv('LIPPI_OPS_PULSE_DB')
        or os.getenv('LIPPIPULSE_DB')
        or f"sqlite:///{os.path.join(DATA_DIR, 'lippipulse.db')}"
    )
    if value.startswith('postgres://'):
        return 'postgresql+psycopg2://' + value[len('postgres://'):]
    if value.startswith('postgresql://'):
        return 'postgresql+psycopg2://' + value[len('postgresql://'):]
    return value


def _engine_options(uri: str) -> dict:
    options = {'pool_pre_ping': True}
    if uri.startswith('sqlite'):
        options['connect_args'] = {'timeout': 30}
    return options


def _get_or_create_secret_key() -> str:
    os.makedirs(DATA_DIR, exist_ok=True)
    key_file = os.path.join(DATA_DIR, '.secret_key')
    if os.path.exists(key_file):
        with open(key_file, 'r', encoding='utf-8') as handle:
            key = handle.read().strip()
            if key:
                return key

    key = secrets.token_hex(32)
    with open(key_file, 'w', encoding='utf-8') as handle:
        handle.write(key)
    return key


def _secure_cookie_enabled() -> bool:
    return (
        os.getenv('LIPPI_OPS_HTTPS', '').strip().lower() in {'1', 'true', 'yes', 'on'}
        or os.getenv('LIPPI_OPS_COOKIE_SECURE', '').strip().lower() in {'1', 'true', 'yes', 'on'}
    )


class Config:
    APP_VERSION = APP_VERSION

    SECRET_KEY = _get_or_create_secret_key()
    DEBUG = False

    PERMANENT_SESSION_LIFETIME = 86400
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = _secure_cookie_enabled()

    DATA_DIR = DATA_DIR
    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = _engine_options(SQLALCHEMY_DATABASE_URI)

    DEFAULT_ICMP_INTERVAL = 60
    DEFAULT_SNMP_INTERVAL = 120

    ICMP_TIMEOUT = 5
    ICMP_COUNT = 3

    SNMP_PORT = 161
    SNMP_COMMUNITY = 'public'
    SNMP_TIMEOUT = 10
    SNMP_RETRIES = 2

    @staticmethod
    def init_app(app):
        os.makedirs(Config.DATA_DIR, exist_ok=True)
