from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_main_supports_import_without_starting_background_runtime():
    source = (ROOT / "lippi_ops/main.py").read_text(encoding="utf-8")

    assert "SKIP_BACKGROUND_ENV = \"LIPPI_OPS_SKIP_BACKGROUND_STARTUP\"" in source
    assert "def startup_background_enabled()" in source
    assert "if startup_background_enabled():" in source
    assert "start_iam_scheduler()" in source
    assert "ensure_pulse_runtime_started()" in source
    assert "start_vcheck_scheduler()" in source


def test_install_dependency_check_skips_background_startup():
    script = (ROOT / "install.sh").read_text(encoding="utf-8")

    assert "LIPPI_OPS_SKIP_BACKGROUND_STARTUP=1" in script
    assert "lippi_ops.main" in script
    assert "timeout 60s systemctl restart" in script
    assert "==> Restarting lippi-ops service" in script
    assert "==> Waiting for lippi-ops service to become healthy" in script
    assert '--exclude "venv"' in script
    assert "ExecStart=/usr/bin/bash ${APP_DIR}/tools/start-server.sh" in script
    assert "args=(" not in script


def test_offline_requirements_include_pysnmp_mibs():
    requirements = (ROOT / "deploy/requirements-local.txt").read_text(encoding="utf-8")
    offline_dir = ROOT / "deploy/offline_packages"
    wheels = {path.name for path in offline_dir.glob("*.whl")}
    installer = (ROOT / "install.sh").read_text(encoding="utf-8")

    assert "pysnmp-mibs==0.1.6" in requirements
    if offline_dir.exists() and wheels:
        assert any(name.startswith("pysnmp_mibs-0.1.6-") for name in wheels)
    else:
        assert "installing Python requirements from PyPI" in installer


def test_core_main_has_no_known_mojibake_markers():
    text = (ROOT / "lippi_ops/main.py").read_text(encoding="utf-8")
    markers = ("鐧", "璐", "鏇", "鍒", "瀵", "閫", "澶", "淇", "绯", "鎭")

    assert not any(marker in text for marker in markers)
