from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_pulse_dispatch_runs_flask_bridge_in_threadpool():
    source = (ROOT / "lippi_ops/modules/pulse/router.py").read_text(encoding="utf-8")

    assert "run_in_threadpool" in source
    assert "_dispatch_with_flask" in source


def test_cmdb_vcenter_form_exposes_verify_ssl_and_js_does_not_force_false():
    html = (ROOT / "lippi_ops/modules/cmdb/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "lippi_ops/modules/cmdb/static/app.js").read_text(encoding="utf-8")

    assert 'name="verify_ssl"' in html
    assert "校验证书" in html
    assert "data.verify_ssl = false" not in js
    assert "form.verify_ssl.checked" in js


def test_install_script_supports_https_runtime_flags():
    script = (ROOT / "install.sh").read_text(encoding="utf-8")
    start_script = (ROOT / "tools/start-server.sh").read_text(encoding="utf-8")

    assert "LIPPI_OPS_HTTPS" in script
    assert "LIPPI_OPS_SSL_CERTFILE" in script
    assert "LIPPI_OPS_SSL_KEYFILE" in script
    assert "--ssl-certfile" in start_script
    assert "--ssl-keyfile" in start_script


def test_no_known_mojibake_markers_in_runtime_sources():
    markers = ("鎿嶄綔", "鍏", "璧", "宸", "閫", "鐧", "鐘", "楂", "铏")
    files = [
        ROOT / "lippi_ops/db.py",
        ROOT / "lippi_ops/main.py",
        ROOT / "lippi_ops/modules/cmdb/static/app.js",
        ROOT / "lippi_ops/modules/cmdb/static/index.html",
        ROOT / "lippi_ops/modules/pulse/alerts/email_alert.py",
    ]

    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not any(marker in text for marker in markers), path
