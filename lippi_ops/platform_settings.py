from __future__ import annotations

import json
import os
import base64
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .auth import data_dir, get_secret_key


PASSWORD_MASK = "********"
ENCRYPTED_PREFIX = "fernet:"
DEFAULT_SETTINGS = {
    "ui_theme": "clear",
    "backup_retention_days": "30",
    "backup_schedule": "03:15",
    "smb_enabled": "false",
    "smb_host": "",
    "smb_share": "",
    "smb_path": "",
    "smb_username": "",
    "smb_password": "",
    "smb_domain": "",
    "smb_schedule": "03:15",
}
THEMES = {"clear", "cloud", "blue", "green", "warm", "dark"}


def settings_path() -> Path:
    return data_dir() / "platform_settings.json"


def load_settings(mask_secrets: bool = True) -> dict[str, str]:
    settings = dict(DEFAULT_SETTINGS)
    path = settings_path()
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                settings.update({str(key): str(value) for key, value in raw.items()})
        except json.JSONDecodeError:
            pass
    settings["smb_password"] = _decrypt_secret(settings.get("smb_password", ""))
    settings["ui_theme"] = settings["ui_theme"] if settings["ui_theme"] in THEMES else "clear"
    if mask_secrets and settings.get("smb_password"):
        settings["smb_password"] = PASSWORD_MASK
    return settings


def save_settings(payload: dict) -> dict[str, str]:
    current = load_settings(mask_secrets=False)
    incoming = {str(key): str(value).strip() for key, value in payload.items()}
    if "ui_theme" in incoming:
        incoming["ui_theme"] = incoming["ui_theme"] if incoming["ui_theme"] in THEMES else "clear"
    if incoming.get("smb_password") == PASSWORD_MASK:
        incoming.pop("smb_password", None)
    for key in DEFAULT_SETTINGS:
        if key in incoming:
            current[key] = incoming[key]
    current["smb_enabled"] = "true" if _to_bool(current.get("smb_enabled")) else "false"
    current["backup_retention_days"] = _bounded_int(current.get("backup_retention_days"), 1, 3650, 30)
    current["smb_schedule"] = current.get("smb_schedule") or current.get("backup_schedule") or "03:15"
    current["backup_schedule"] = current["smb_schedule"]

    stored = dict(current)
    stored["smb_password"] = _encrypt_secret(stored.get("smb_password", ""))
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stored, ensure_ascii=False, indent=2), encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o600)
    return load_settings(mask_secrets=True)


def sync_archive_to_smb(archive: str | Path, settings: dict[str, str] | None = None) -> dict[str, str | bool]:
    config = settings or load_settings(mask_secrets=False)
    if not _to_bool(config.get("smb_enabled")):
        return {"enabled": False, "copied": False, "message": "SMB backup is disabled"}
    host = str(config.get("smb_host", "")).strip().strip("/\\")
    share = str(config.get("smb_share", "")).strip().strip("/\\")
    if not host or not share:
        raise ValueError("SMB host and share are required")
    archive_path = Path(archive)
    if not archive_path.exists():
        raise FileNotFoundError(f"backup archive not found: {archive_path}")
    if os.name == "nt":
        raise RuntimeError("SMB automatic copy is supported on Linux by smbclient")
    smbclient = shutil.which("smbclient")
    if not smbclient:
        raise RuntimeError("smbclient is not installed")

    remote_dir = _safe_remote_dir(config.get("smb_path", ""))
    remote_commands = []
    if remote_dir:
        remote_commands.append(f'cd "{remote_dir}"')
    remote_commands.append(f'put "{archive_path}" "{archive_path.name}"')

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as handle:
        credential_file = Path(handle.name)
        if config.get("smb_domain"):
            handle.write(f"domain = {config['smb_domain']}\n")
        handle.write(f"username = {config.get('smb_username', '')}\n")
        handle.write(f"password = {config.get('smb_password', '')}\n")
    try:
        if os.name != "nt":
            credential_file.chmod(0o600)
        subprocess.run(
            [
                smbclient,
                f"//{host}/{share}",
                "-A",
                str(credential_file),
                "-m",
                "SMB3",
                "-c",
                "; ".join(remote_commands),
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
        )
    finally:
        try:
            credential_file.unlink()
        except FileNotFoundError:
            pass
    return {"enabled": True, "copied": True, "message": f"copied to //{host}/{share}"}


def _to_bool(value: object) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _bounded_int(value: object, minimum: int, maximum: int, default: int) -> str:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        number = default
    number = max(minimum, min(maximum, number))
    return str(number)


def _safe_remote_dir(value: object) -> str:
    remote_dir = str(value or "").strip().strip("/")
    if any(char in remote_dir for char in "\r\n;"):
        raise ValueError("SMB path contains unsupported characters")
    return remote_dir


def _encrypt_secret(value: object) -> str:
    text = str(value or "")
    if not text:
        return ""
    if text.startswith(ENCRYPTED_PREFIX):
        return text
    return ENCRYPTED_PREFIX + _fernet().encrypt(text.encode("utf-8")).decode("ascii")


def _decrypt_secret(value: object) -> str:
    text = str(value or "")
    if not text:
        return ""
    if not text.startswith(ENCRYPTED_PREFIX):
        return text
    token = text[len(ENCRYPTED_PREFIX) :]
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeEncodeError):
        return ""


def _fernet() -> Fernet:
    raw = os.getenv("LIPPI_OPS_MODULE_SECRET_KEY", "").strip() or get_secret_key()
    try:
        return Fernet(raw.encode("ascii"))
    except Exception:
        digest = hashlib.sha256(raw.encode("utf-8")).digest()
        return Fernet(base64.urlsafe_b64encode(digest))
