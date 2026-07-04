from __future__ import annotations

import secrets

from .auth import SESSION_COOKIE_NAME, verify_session_token


def platform_display_role(role: str) -> str:
    if role in {"superadmin", "admin"}:
        return "admin"
    return "readonly"


def map_ops_role_to_pulse(role: str) -> str:
    if role in {"superadmin", "admin"}:
        return "admin"
    if role == "operator":
        return "operator"
    return "readonly"


def map_ops_role_to_vcheck(role: str) -> str:
    if role == "superadmin":
        return "superadmin"
    if role in {"admin", "operator"}:
        return "admin"
    return "readonly"


def read_ops_cookie(cookie_value: str | None) -> dict | None:
    if not cookie_value:
        return None
    return verify_session_token(cookie_value)


def read_ops_user_from_flask_request(request) -> dict | None:
    return read_ops_cookie(request.cookies.get(SESSION_COOKIE_NAME))


def ensure_pulse_user(User, db, ops_user: dict):
    username = ops_user["username"]
    role = map_ops_role_to_pulse(ops_user.get("role", "readonly"))
    user = User.query.filter_by(username=username).first()
    if not user:
        user = User(username=username, role=role)
        user.set_password(secrets.token_urlsafe(24))
        db.session.add(user)
    else:
        user.role = role
    db.session.commit()
    return user
