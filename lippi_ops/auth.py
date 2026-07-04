from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path


SESSION_COOKIE_NAME = "lippi_ops_session"
DEFAULT_SESSION_HOURS = 24
TRUE_VALUES = {"1", "true", "yes", "on"}


def data_dir() -> Path:
    root = Path(os.getenv("LIPPI_OPS_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_secret_key() -> str:
    env_key = os.getenv("LIPPI_OPS_SECRET_KEY", "").strip()
    if env_key:
        return env_key

    key_file = data_dir() / ".ops_secret_key"
    if key_file.exists():
        key = key_file.read_text(encoding="utf-8").strip()
        _chmod_private(key_file)
        if key:
            return key

    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    _chmod_private(key_file)
    return key


def create_session_token(
    username: str,
    role: str,
    secret: str | None = None,
    hours: int = DEFAULT_SESSION_HOURS,
) -> str:
    payload = {
        "username": username,
        "role": role,
        "exp": int((datetime.now(timezone.utc) + timedelta(hours=hours)).timestamp()),
        "nonce": secrets.token_hex(8),
        "jti": secrets.token_urlsafe(18),
    }
    body = _b64(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    return f"{body}.{_sign(body, secret or get_secret_key())}"


def verify_session_token(token: str, secret: str | None = None) -> dict | None:
    try:
        body, signature = token.split(".", 1)
        if not hmac.compare_digest(_sign(body, secret or get_secret_key()), signature):
            return None
        payload = json.loads(base64.urlsafe_b64decode(_pad(body)))
        if int(payload.get("exp", 0)) < int(datetime.now(timezone.utc).timestamp()):
            return None
        username = str(payload.get("username") or "").strip()
        role = str(payload.get("role") or "readonly").strip()
        if not username:
            return None
        return {"username": username, "role": role, "exp": payload.get("exp"), "jti": str(payload.get("jti") or "")}
    except Exception:
        return None


def session_cookie_secure() -> bool:
    return os.getenv("LIPPI_OPS_HTTPS", "").strip().lower() in TRUE_VALUES or os.getenv("LIPPI_OPS_COOKIE_SECURE", "").strip().lower() in TRUE_VALUES


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
    return f"pbkdf2_sha256${salt}${base64.b64encode(digest).decode('ascii')}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, salt, digest = stored.split("$", 2)
        if algorithm != "pbkdf2_sha256":
            return False
        test = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
        return hmac.compare_digest(base64.b64encode(test).decode("ascii"), digest)
    except Exception:
        return False


def _sign(body: str, secret: str) -> str:
    digest = hmac.digest(secret.encode("utf-8"), body.encode("utf-8"), "sha256")
    return _b64(digest)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _pad(value: str) -> bytes:
    return (value + "=" * (-len(value) % 4)).encode("ascii")


def _chmod_private(path: Path) -> None:
    if os.name == "nt":
        return
    try:
        path.chmod(0o600)
    except OSError:
        pass
