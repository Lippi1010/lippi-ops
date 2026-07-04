from __future__ import annotations

import os
import re
import shutil
import tempfile
import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware

from . import __version__
from .auth import DEFAULT_SESSION_HOURS, SESSION_COOKIE_NAME, create_session_token, session_cookie_secure, verify_session_token
from .assets import resolve_platform_asset_path
from .backup import backup_catalog
from .backup import create_backup as create_core_backup
from .backup import delete_backup as delete_core_backup_archive
from .backup import describe_process_error
from .backup import inspect_backup as inspect_core_backup
from .backup import restore_backup as restore_core_backup
from .db import authenticate, create_user, delete_user, get_user, init_db, is_session_revoked, list_audit_logs, list_users, log_audit, revoke_session, update_user
from .integration import platform_display_role
from .login_guard import LoginGuard
from .modules import get_modules
from .modules.cmdb.router import router as cmdb_router
from .modules.iam.router import router as iam_router
from .modules.iam.scheduler import start_scheduler as start_iam_scheduler
from .modules.pulse.router import ensure_pulse_runtime_started, router as pulse_router
from .modules.vcheck.router import router as vcheck_router
from .modules.vcheck.db import init_db as init_vcheck_db
from .modules.vcheck.scheduler import start_scheduler as start_vcheck_scheduler
from .platform_settings import PASSWORD_MASK, load_settings, save_settings, sync_archive_to_smb
from .request_utils import client_ip_from_request


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
templates = Jinja2Templates(directory=BASE_DIR / "templates")
logger = logging.getLogger("lippi_ops.main")
login_guard = LoginGuard.from_env()
SKIP_BACKGROUND_ENV = "LIPPI_OPS_SKIP_BACKGROUND_STARTUP"


class OpsAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        protected = (
            path == "/pulse"
            or path.startswith("/pulse/")
            or path == "/vcheck"
            or path.startswith("/vcheck/")
            or path == "/cmdb"
            or path.startswith("/cmdb/")
            or path == "/iam"
            or path.startswith("/iam/")
        )
        if not protected:
            return await call_next(request)

        payload = verify_session_token(request.cookies.get(SESSION_COOKIE_NAME, ""))
        if payload and not is_session_revoked(payload.get("jti", "")):
            request.state.ops_user = payload
            response = await call_next(request)
            audit_module_request(request, payload, response.status_code)
            return response

        if "/api/" in path or request.headers.get("accept", "").lower().startswith("application/json"):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return RedirectResponse(url="/login", status_code=302)


def startup_background_enabled() -> bool:
    return os.getenv(SKIP_BACKGROUND_ENV, "").strip().lower() not in {"1", "true", "yes", "on"}


def create_app() -> FastAPI:
    init_db()
    if startup_background_enabled():
        start_iam_scheduler()
        try:
            ensure_pulse_runtime_started()
        except Exception:
            logger.exception("Failed to initialize Lippi Pulse runtime during Ops startup")
        try:
            init_vcheck_db()
            start_vcheck_scheduler()
        except Exception:
            logger.exception("Failed to initialize Lippi vCheck scheduler during Ops startup")
    app = FastAPI(title="Lippi Ops", version=__version__)
    app.add_middleware(OpsAuthMiddleware)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        if session_cookie_secure():
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.get("/ops-assets/{asset_path:path}")
    async def ops_asset(asset_path: str):
        path = resolve_platform_asset_path(asset_path, STATIC_DIR, BASE_DIR.parent)
        if not path:
            return JSONResponse({"error": "asset not found"}, status_code=404)
        return FileResponse(path)

    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request):
        user = current_ops_user(request)
        if not user:
            return RedirectResponse(url="/login", status_code=302)
        return templates.TemplateResponse(
            "dashboard.html",
            {
                "request": request,
                "user": user,
                "display_role": display_role(user),
                "is_ops_admin": is_ops_admin(user),
                "modules": get_modules(),
                "version": __version__,
                "backup_retention_days": load_settings().get(
                    "backup_retention_days",
                    os.getenv("LIPPI_OPS_BACKUP_RETENTION_DAYS", "30"),
                ),
            },
        )

    @app.get("/audit", response_class=HTMLResponse)
    async def audit_page(request: Request):
        user = current_ops_user(request)
        if not user:
            return RedirectResponse(url="/login", status_code=302)
        if not is_ops_admin(user):
            return RedirectResponse(url="/", status_code=302)
        return templates.TemplateResponse(
            "audit.html",
            {
                "request": request,
                "user": user,
                "display_role": display_role(user),
                "is_ops_admin": True,
                "modules": get_modules(),
                "version": __version__,
            },
        )

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        if current_ops_user(request):
            return RedirectResponse(url="/", status_code=302)
        return templates.TemplateResponse("login.html", {"request": request, "version": __version__})

    @app.post("/api/core/login")
    async def login(request: Request):
        payload = await read_payload(request)
        username = str(payload.get("username", "")).strip()
        password = str(payload.get("password", ""))
        ip = client_ip(request)
        locked_seconds = login_guard.locked_for(username, ip)
        if locked_seconds:
            log_audit(username or "-", "-", "登录失败", "Ops", "login", f"登录暂时锁定，剩余 {locked_seconds} 秒", ip)
            return JSONResponse({"error": "登录失败次数过多，请稍后再试", "retry_after": locked_seconds}, status_code=429)
        user = authenticate(username, password, client_ip=ip)
        if not user:
            locked_seconds = login_guard.record_failure(username, ip)
            log_audit(username or "-", "-", "登录失败", "Ops", "login", "账号或密码错误", ip)
            if locked_seconds:
                return JSONResponse({"error": "登录失败次数过多，请稍后再试", "retry_after": locked_seconds}, status_code=429)
            return JSONResponse({"error": "账号或密码错误"}, status_code=401)
        login_guard.record_success(username, ip)
        log_audit(user["username"], user["role"], "登录成功", "Ops", "login", "登录 Lippi Ops", ip)
        token = create_session_token(user["username"], user["role"], hours=DEFAULT_SESSION_HOURS)
        response = JSONResponse({"success": True, "user": user})
        response.set_cookie(
            SESSION_COOKIE_NAME,
            token,
            max_age=DEFAULT_SESSION_HOURS * 3600,
            httponly=True,
            samesite="lax",
            secure=session_cookie_secure(),
        )
        return response

    @app.post("/api/core/logout")
    async def logout(request: Request):
        user = current_ops_user(request)
        if user:
            log_audit(user["username"], user["role"], "退出登录", "Ops", "logout", "退出 Lippi Ops", client_ip(request))
        payload = verify_session_token(request.cookies.get(SESSION_COOKIE_NAME, ""))
        if payload and payload.get("jti"):
            revoke_session(payload["jti"], payload.get("exp", 0))
        response = JSONResponse({"success": True})
        response.delete_cookie(SESSION_COOKIE_NAME, secure=session_cookie_secure(), samesite="lax")
        return response

    @app.get("/api/core/me")
    async def me(request: Request):
        user = current_ops_user(request)
        if not user:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return {"user": user}

    @app.get("/api/core/modules")
    async def modules(request: Request):
        if not current_ops_user(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return {"modules": get_modules(), "version": __version__}

    @app.get("/api/core/settings")
    async def core_settings(request: Request):
        user = current_ops_user(request)
        if not user:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        settings = load_settings(mask_secrets=True)
        if not is_ops_admin(user):
            settings = {"ui_theme": settings.get("ui_theme", "clear")}
        return {"settings": settings, "version": __version__}

    @app.post("/api/core/settings")
    async def update_core_settings(request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        payload = await read_payload(request)
        settings = save_settings(payload)
        log_audit(user["username"], user["role"], "更新系统设置", "Ops", "settings", "保存平台系统设置", client_ip(request))
        return {"success": True, "settings": settings, "message": "settings saved"}

    @app.get("/api/core/users")
    async def core_users(request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        return {"users": list_users()}

    @app.post("/api/core/users")
    async def create_core_user(request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        payload = await read_payload(request)
        try:
            created = create_user(
                str(payload.get("username", "")).strip(),
                str(payload.get("password", "")),
                str(payload.get("role", "readonly")),
            )
        except ValueError as exc:
            status = 409 if "already exists" in str(exc) else 400
            return JSONResponse({"error": str(exc)}, status_code=status)
        log_audit(user["username"], user["role"], "新建用户", "Ops", created["username"], f"role={created['role']}", client_ip(request))
        return JSONResponse({"success": True, "user": created}, status_code=201)

    @app.patch("/api/core/users/{user_id}")
    async def update_core_user(user_id: int, request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        payload = await read_payload(request)
        try:
            updated = update_user(
                user_id,
                password=str(payload.get("password", "") or "") or None,
                role=str(payload.get("role", "") or "") or None,
                enabled=payload.get("enabled") if isinstance(payload.get("enabled"), bool) else None,
            )
        except LookupError as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        log_audit(user["username"], user["role"], "更新用户", "Ops", updated["username"], f"role={updated['role']}; enabled={updated['enabled']}", client_ip(request))
        return {"success": True, "user": updated}

    @app.delete("/api/core/users/{user_id}")
    async def delete_core_user(user_id: int, request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        try:
            delete_user(user_id, current_username=user["username"])
        except LookupError as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        log_audit(user["username"], user["role"], "删除用户", "Ops", str(user_id), "删除平台账号", client_ip(request))
        return {"success": True}

    @app.get("/api/core/audit-logs")
    async def core_audit_logs(request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        params = request.query_params
        return {
            "logs": list_audit_logs(
                limit=int(params.get("limit", "200") or 200),
                module=str(params.get("module", "") or ""),
                keyword=str(params.get("keyword", "") or ""),
            )
        }

    @app.get("/api/core/backups")
    async def core_backups(request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        backup_dir = os.getenv("LIPPI_OPS_BACKUP_DIR") or "/var/backups/lippi-ops"
        return {"backups": backup_catalog(backup_dir), "backup_dir": backup_dir}

    @app.post("/api/core/backups/create")
    async def create_core_backup_endpoint(request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        settings = load_settings(mask_secrets=False)
        try:
            result = create_core_backup(
                env_file=os.getenv("LIPPI_OPS_ENV_FILE", "/etc/lippi-ops/lippi-ops.env"),
                backup_dir=os.getenv("LIPPI_OPS_BACKUP_DIR") or None,
                reason="manual",
                retention_days=backup_retention_days(settings),
            )
        except Exception as exc:
            return JSONResponse({"error": f"创建本机备份包失败：{describe_process_error(exc)}"}, status_code=400)
        smb = {"enabled": False, "copied": False, "message": ""}
        try:
            smb = sync_archive_to_smb(result.archive, settings)
        except Exception as exc:
            smb = {"enabled": True, "copied": False, "message": str(exc)}
        try:
            log_audit(user["username"], user["role"], "创建备份", "Ops", result.archive.name, ",".join(result.included_databases), client_ip(request))
        except Exception:
            pass
        return {
            "success": True,
            "filename": result.archive.name,
            "download_url": f"/api/core/backups/download/{result.archive.name}",
            "included_databases": list(result.included_databases),
            "smb": smb,
        }

    @app.post("/api/core/backups/import")
    async def import_core_backup_endpoint(request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        try:
            path = await import_backup_package_from_request(request)
            inspected = inspect_core_backup(path)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        databases = [
            str(record.get("name", ""))
            for record in inspected.get("manifest", {}).get("databases", [])
            if record.get("exists")
        ]
        log_audit(user["username"], user["role"], "导入备份包", "Ops", path.name, ",".join(databases), client_ip(request))
        return {"success": True, "filename": path.name, "included_databases": databases}

    @app.get("/api/core/backups/download/{filename}")
    async def download_core_backup(filename: str, request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        path = resolve_backup_filename(filename)
        if not path:
            return JSONResponse({"error": "backup not found"}, status_code=404)
        return FileResponse(path, filename=path.name)

    @app.delete("/api/core/backups/{filename}")
    async def delete_core_backup(filename: str, request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        try:
            deleted = delete_core_backup_archive(filename, os.getenv("LIPPI_OPS_BACKUP_DIR") or None)
        except FileNotFoundError:
            return JSONResponse({"error": "backup not found"}, status_code=404)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        log_audit(user["username"], user["role"], "删除备份", "Ops", deleted.name, "删除平台备份文件", client_ip(request))
        return {"success": True, "filename": deleted.name}

    @app.post("/api/core/backups/restore")
    async def restore_core_backup_endpoint(request: Request):
        user = require_ops_admin(request)
        if isinstance(user, JSONResponse):
            return user
        try:
            source = await backup_source_from_request(request)
            result = restore_core_backup(
                source,
                env_file=os.getenv("LIPPI_OPS_ENV_FILE", "/etc/lippi-ops/lippi-ops.env"),
                restore_config=False,
            )
        except FileNotFoundError as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        log_audit(user["username"], user["role"], "恢复备份", "Ops", source.name, ",".join(result.restored_databases), client_ip(request))
        return {
            "success": True,
            "restored_databases": list(result.restored_databases),
            "restored_config": result.restored_config,
        }

    app.include_router(pulse_router, prefix="/pulse")
    app.include_router(vcheck_router, prefix="/vcheck")
    app.include_router(cmdb_router, prefix="/cmdb")
    app.include_router(iam_router, prefix="/iam")
    return app


async def read_payload(request: Request) -> dict:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        return await request.json()
    form = await request.form()
    return dict(form)


def current_ops_user(request: Request) -> dict | None:
    payload = verify_session_token(request.cookies.get(SESSION_COOKIE_NAME, ""))
    if not payload or is_session_revoked(payload.get("jti", "")):
        return None
    user = get_user(payload["username"])
    if not user:
        return None
    return user


def is_ops_admin(user: dict | None) -> bool:
    return bool(user and user.get("role") in {"superadmin", "admin"})


def display_role(user: dict | None) -> str:
    return platform_display_role(user.get("role", "") if user else "")


def client_ip(request: Request) -> str:
    return client_ip_from_request(request)


def backup_retention_days(settings: dict[str, str]) -> int:
    try:
        value = int(str(settings.get("backup_retention_days", "30") or "30").strip())
    except (TypeError, ValueError):
        value = 30
    return max(1, min(3650, value))


def module_from_path(path: str) -> str:
    if path == "/pulse" or path.startswith("/pulse/"):
        return "Lippi Pulse"
    if path == "/vcheck" or path.startswith("/vcheck/"):
        return "Lippi vCheck"
    if path == "/cmdb" or path.startswith("/cmdb/"):
        return "资产运营中心"
    if path == "/iam" or path.startswith("/iam/"):
        return "Lippi IAM"
    return "Ops"


def audit_module_request(request: Request, user: dict, status_code: int) -> None:
    if status_code >= 400:
        return
    path = request.url.path
    method = request.method.upper()
    module = module_from_path(path)
    action = ""
    detail = ""
    if method == "GET" and path.rstrip("/") in {"/pulse", "/vcheck", "/cmdb", "/iam"}:
        action = "进入功能"
        detail = f"打开 {module}"
    elif method in {"POST", "PUT", "PATCH", "DELETE"} and "/api/" in path:
        action = "功能操作"
        detail = f"{method} {path}"
    if not action:
        return
    try:
        log_audit(
            user.get("username", "-"),
            user.get("role", "-"),
            action,
            module,
            path,
            detail,
            client_ip(request),
        )
    except Exception:
        pass


def require_ops_admin(request: Request) -> dict | JSONResponse:
    user = current_ops_user(request)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    if not is_ops_admin(user):
        return JSONResponse({"error": "admin required"}, status_code=403)
    return user


def resolve_backup_filename(filename: str) -> Path | None:
    if "/" in filename or "\\" in filename or not filename:
        return None
    backup_dir = Path(os.getenv("LIPPI_OPS_BACKUP_DIR", "/var/backups/lippi-ops"))
    path = backup_dir / filename
    try:
        backup_root = backup_dir.resolve()
        resolved = path.resolve()
    except FileNotFoundError:
        return None
    if backup_root not in (resolved, *resolved.parents):
        return None
    return resolved if resolved.exists() and resolved.is_file() else None


async def backup_source_from_request(request: Request) -> Path:
    content_type = request.headers.get("content-type", "")
    backup_dir = Path(os.getenv("LIPPI_OPS_BACKUP_DIR", "/var/backups/lippi-ops"))
    backup_dir.mkdir(parents=True, exist_ok=True)
    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        if not upload or not getattr(upload, "filename", ""):
            raise ValueError("backup file is required")
        suffix = Path(str(upload.filename)).suffix or ".tar.gz"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix, dir=backup_dir) as handle:
            shutil.copyfileobj(upload.file, handle)
            return Path(handle.name)

    payload = await read_payload(request)
    filename = str(payload.get("filename", "")).strip()
    path = resolve_backup_filename(filename)
    if not path:
        raise FileNotFoundError("backup not found")
    return path


async def import_backup_package_from_request(request: Request) -> Path:
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" not in content_type:
        raise ValueError("backup file is required")
    form = await request.form()
    upload = form.get("file")
    if not upload or not getattr(upload, "filename", ""):
        raise ValueError("backup file is required")
    original_name = Path(str(upload.filename)).name
    if not original_name.lower().endswith((".tar.gz", ".tgz", ".gz")):
        raise ValueError("backup file must be a tar.gz archive")
    backup_dir = Path(os.getenv("LIPPI_OPS_BACKUP_DIR", "/var/backups/lippi-ops"))
    backup_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(delete=False, suffix=".tar.gz", dir=backup_dir) as handle:
        shutil.copyfileobj(upload.file, handle)
        temp_path = Path(handle.name)
    try:
        inspect_core_backup(temp_path)
        destination = allocate_import_backup_path(backup_dir, original_name)
        shutil.move(str(temp_path), destination)
        if os.name != "nt":
            destination.chmod(0o600)
        return destination
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def allocate_import_backup_path(backup_dir: Path, original_name: str) -> Path:
    stem = original_name
    lowered = stem.lower()
    if lowered.endswith(".tar.gz"):
        stem = stem[:-7]
    elif lowered.endswith(".tgz"):
        stem = stem[:-4]
    elif lowered.endswith(".gz"):
        stem = stem[:-3]
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", stem).strip(".-")[:80] or "backup"
    if cleaned.startswith("lippi-ops-backup-"):
        base = f"{cleaned}.tar.gz"
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        base = f"lippi-ops-backup-{stamp}-imported-{cleaned}.tar.gz"
    candidate = backup_dir / base
    if not candidate.exists():
        return candidate
    suffix = ".tar.gz"
    prefix = base[:-len(suffix)] if base.endswith(suffix) else base
    for index in range(1, 1000):
        candidate = backup_dir / f"{prefix}-{index}{suffix}"
        if not candidate.exists():
            return candidate
    raise FileExistsError("could not allocate imported backup archive name")


app = create_app()
