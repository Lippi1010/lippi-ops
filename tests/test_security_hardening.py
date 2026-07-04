import json
import ssl
from pathlib import Path

import pytest


def reset_core_db(monkeypatch, tmp_path):
    monkeypatch.setenv("LIPPI_OPS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LIPPI_OPS_DB", f"sqlite:///{tmp_path / 'core.db'}")
    import lippi_ops.db as db

    db._ENGINE = None
    db._ENGINE_URL = ""
    db._INITIALIZED_URL = ""
    return db


def test_login_guard_locks_and_clears_after_success():
    from lippi_ops.login_guard import LoginGuard

    now = [1000.0]
    guard = LoginGuard(max_failures=2, lock_seconds=60, window_seconds=300, now_func=lambda: now[0])

    assert guard.locked_for("admin", "10.0.0.1") == 0
    assert guard.record_failure("admin", "10.0.0.1") == 0
    assert guard.record_failure("admin", "10.0.0.1") == 60
    assert guard.locked_for("admin", "10.0.0.1") == 60

    guard.record_success("admin", "10.0.0.1")
    assert guard.locked_for("admin", "10.0.0.1") == 0


def test_authenticate_records_last_login_ip(monkeypatch, tmp_path):
    db = reset_core_db(monkeypatch, tmp_path)

    db.init_db()
    user = db.authenticate("admin", "admin123", client_ip="192.0.2.40")

    assert user is not None
    assert db.get_user("admin")["last_login_ip"] == "192.0.2.40"


def test_session_token_has_jti_and_can_be_revoked(monkeypatch, tmp_path):
    db = reset_core_db(monkeypatch, tmp_path)
    from lippi_ops.auth import create_session_token, verify_session_token

    token = create_session_token("admin", "superadmin", secret="unit-test-secret")
    payload = verify_session_token(token, secret="unit-test-secret")

    assert payload["jti"]
    db.init_db()
    assert not db.is_session_revoked(payload["jti"])
    db.revoke_session(payload["jti"], payload["exp"])
    assert db.is_session_revoked(payload["jti"])


def test_smb_password_is_encrypted_at_rest(monkeypatch, tmp_path):
    monkeypatch.setenv("LIPPI_OPS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LIPPI_OPS_MODULE_SECRET_KEY", "OWE3WUlOUXZ3NDlqWllnTEZubVBJeFN3M3haM3RQQTd3R3ZDeUNNVkx1cz0=")
    import lippi_ops.platform_settings as settings

    settings.save_settings({"smb_password": "plain-secret", "smb_enabled": "true"})
    raw = json.loads(settings.settings_path().read_text(encoding="utf-8"))

    assert raw["smb_password"] != "plain-secret"
    assert raw["smb_password"].startswith("fernet:")
    assert settings.load_settings(mask_secrets=False)["smb_password"] == "plain-secret"
    assert settings.load_settings(mask_secrets=True)["smb_password"] == settings.PASSWORD_MASK


def test_trusted_proxy_ip_resolution():
    from lippi_ops.request_utils import resolve_client_ip

    assert resolve_client_ip("10.0.0.10", "203.0.113.9, 10.0.0.10", "10.0.0.10") == "203.0.113.9"
    assert resolve_client_ip("192.0.2.40", "203.0.113.9", "10.0.0.10") == "192.0.2.40"
    assert resolve_client_ip("192.0.2.40", "", "10.0.0.10") == "192.0.2.40"


def test_vmware_connection_options_include_port_and_public_ssl_context():
    from lippi_ops.vmware_connection import build_smart_connect_kwargs

    insecure = build_smart_connect_kwargs("vc.local:8443", "user", "secret", verify_ssl=False)
    assert insecure["host"] == "vc.local"
    assert insecure["port"] == 8443
    assert insecure["sslContext"].verify_mode == ssl.CERT_NONE

    secure = build_smart_connect_kwargs("vc.local", "user", "secret", verify_ssl=True, port=9443)
    assert secure["host"] == "vc.local"
    assert secure["port"] == 9443
    assert secure["sslContext"].verify_mode == ssl.CERT_REQUIRED


def test_alert_email_escapes_external_values():
    from lippi_ops.modules.pulse.alerts.email_alert import build_alert_email

    html = build_alert_email("<script>alert(1)</script>", "10.0.0.1", "trap", "critical", "<b>bad</b>", "<img src=x>")

    assert "<script>" not in html
    assert "<b>bad</b>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&lt;b&gt;bad&lt;/b&gt;" in html


def test_icmp_monitor_rejects_option_like_targets():
    from lippi_ops.modules.pulse.monitors.icmp_monitor import validate_ping_target

    assert validate_ping_target("192.168.1.10") == "192.168.1.10"
    assert validate_ping_target("host-01.example.local") == "host-01.example.local"
    with pytest.raises(ValueError):
        validate_ping_target("-n 1 127.0.0.1")
