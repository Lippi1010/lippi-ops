import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta

from cryptography.fernet import Fernet

from .config import settings


def _fernet() -> Fernet:
    if not settings.secret_key:
        raise RuntimeError("LIPPI_OPS_MODULE_SECRET_KEY is not configured")
    return Fernet(settings.secret_key.encode())


def encrypt_text(value: str) -> str:
    if not value:
        return ""
    return _fernet().encrypt(value.encode()).decode()


def decrypt_text(value: str) -> str:
    if not value:
        return ""
    return _fernet().decrypt(value.encode()).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return f"pbkdf2_sha256${salt}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, salt, digest = stored.split("$", 2)
        if algorithm != "pbkdf2_sha256":
            return False
        test = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
        return hmac.compare_digest(base64.b64encode(test).decode(), digest)
    except Exception:
        return False


def create_token(username: str, hours: int = 12) -> str:
    payload = {
        "sub": username,
        "exp": int((datetime.utcnow() + timedelta(hours=hours)).timestamp()),
        "nonce": secrets.token_hex(8),
    }
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = _sign(body)
    return f"{body}.{sig}"


def verify_token(token: str) -> str | None:
    try:
        body, sig = token.split(".", 1)
        if not hmac.compare_digest(_sign(body), sig):
            return None
        payload = json.loads(base64.urlsafe_b64decode(_pad(body)))
        if int(payload.get("exp", 0)) < int(datetime.utcnow().timestamp()):
            return None
        return str(payload.get("sub") or "")
    except Exception:
        return None


def _sign(body: str) -> str:
    digest = hmac.digest(settings.secret_key.encode(), body.encode(), "sha256")
    return _b64(digest)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _pad(value: str) -> bytes:
    return (value + "=" * (-len(value) % 4)).encode()
