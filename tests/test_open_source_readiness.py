from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEXT_SUFFIXES = {".css", ".html", ".js", ".md", ".py", ".sh", ".txt"}
TEXT_NAMES = {".gitattributes", ".gitignore", "LICENSE", "VERSION"}


def _repo_text_files():
    for path in ROOT.rglob("*"):
        if ".git" in path.parts or not path.is_file():
            continue
        if path.suffix in TEXT_SUFFIXES or path.name in TEXT_NAMES:
            yield path


def test_mit_license_is_present():
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")

    assert "MIT License" in license_text
    assert "Permission is hereby granted, free of charge" in license_text


def test_third_party_notices_cover_bundled_echarts():
    notice_text = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")

    assert "ECharts" in notice_text
    assert "Apache License 2.0" in notice_text
    assert "lippi_ops/modules/pulse/static/js/echarts.min.js" in notice_text


def test_readme_warns_to_change_default_password():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert "admin / admin123" in readme
    assert "must change the default password" in readme


def test_public_support_placeholder_is_removed():
    placeholder = "support" + "@example.com"
    offenders = []
    for path in _repo_text_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        if placeholder in text:
            offenders.append(path.relative_to(ROOT).as_posix())

    assert offenders == []
