from __future__ import annotations

from pathlib import Path


def resolve_asset_path(asset_path: str, static_root: Path) -> Path | None:
    if not asset_path or "\x00" in asset_path:
        return None
    root = static_root.resolve()
    candidate = (root / asset_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    try:
        is_file = candidate.is_file()
    except OSError:
        return None
    if not is_file:
        return None
    return candidate


def resolve_platform_asset_path(asset_path: str, static_root: Path, app_root: Path | None = None) -> Path | None:
    path = resolve_asset_path(asset_path, static_root)
    if path:
        return path

    normalized = asset_path.strip("/").replace("\\", "/") if asset_path else ""
    if normalized != "img/lippi-ops-logo.png":
        return None

    root = app_root.resolve() if app_root else static_root.resolve().parents[1]
    fallback = (root / "logo.png").resolve()
    try:
        fallback.relative_to(root)
    except ValueError:
        return None
    try:
        return fallback if fallback.is_file() else None
    except OSError:
        return None
