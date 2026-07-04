from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from openpyxl import Workbook

from lippi_ops.assets import resolve_asset_path
from lippi_ops.auth import SESSION_COOKIE_NAME, verify_session_token
from lippi_ops.db import get_user, log_audit
from lippi_ops.request_utils import client_ip_from_request
from lippi_ops.integration import platform_display_role

from .db import (
    export_rows,
    get_config,
    get_thresholds,
    init_iam_db,
    latest_sync_time,
    list_accounts,
    list_groups,
    list_risks,
    list_sync_logs,
    options,
    save_config,
    save_thresholds,
    summary,
)
from .scheduler import job_status, refresh_jobs
from .service import run_sync, test_saved_connection


STATIC_DIR = Path(__file__).resolve().parent / "static"
router = APIRouter()
api_router = APIRouter(prefix="/api")
MODULE_NAME = "Lippi IAM"


@api_router.get("/auth/me")
async def me(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return {**user, "display_role": platform_display_role(user.get("role", ""))}


@api_router.get("/summary")
async def iam_summary(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return {**summary(), "scheduler": job_status()}


@api_router.get("/options")
async def iam_options(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return options()


@api_router.get("/config")
async def iam_config(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    config = get_config(mask_secret=True)
    if user.get("role") not in {"superadmin", "admin"}:
        config = {
            "domain_host": config.get("domain_host", ""),
            "port": config.get("port", 636),
            "use_ssl": config.get("use_ssl", True),
            "base_dn": config.get("base_dn", ""),
            "schedule_cron": config.get("schedule_cron", "0 2 * * *"),
            "sync_enabled": config.get("sync_enabled", True),
            "last_test_at": config.get("last_test_at", ""),
            "last_test_status": config.get("last_test_status", ""),
            "last_test_error": config.get("last_test_error", ""),
            "has_bind_password": config.get("has_bind_password", False),
        }
    return {"config": config, "thresholds": get_thresholds()}


@api_router.post("/config")
async def save_iam_config(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        config = save_config(payload)
        refresh_jobs()
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "保存 IAM LDAP 配置", MODULE_NAME, config.get("domain_host", ""), config.get("base_dn", ""), client_ip(request))
    return {"success": True, "config": config}


@api_router.post("/config/test")
async def test_iam_config(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        result = test_saved_connection(payload)
    except Exception as exc:
        log_audit(user["username"], user["role"], "测试 IAM LDAP 连接失败", MODULE_NAME, str(payload.get("domain_host") or ""), str(exc), client_ip(request))
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "测试 IAM LDAP 连接", MODULE_NAME, str(payload.get("domain_host") or ""), "success", client_ip(request))
    return result


@api_router.get("/thresholds")
async def iam_thresholds(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return {"thresholds": get_thresholds()}


@api_router.post("/thresholds")
async def save_iam_thresholds(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    thresholds = save_thresholds(payload)
    log_audit(user["username"], user["role"], "保存 IAM 风险阈值", MODULE_NAME, "thresholds", str(thresholds), client_ip(request))
    return {"success": True, "thresholds": thresholds}


@api_router.post("/sync")
async def sync_iam(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        result = run_sync("manual", user["username"])
    except Exception as exc:
        log_audit(user["username"], user["role"], "IAM 手动同步失败", MODULE_NAME, "manual", str(exc), client_ip(request))
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "IAM 手动同步", MODULE_NAME, "manual", f"accounts={result.get('account_count', 0)}; groups={result.get('group_count', 0)}", client_ip(request))
    return result


@api_router.get("/accounts")
async def iam_accounts(
    request: Request,
    q: str = "",
    department: str = "",
    ou: str = "",
    status: str = "",
    group: str = "",
    privileged: str = "",
    risk: str = "",
    locked: str = "",
    password_policy: str = "",
    last_login: str = "",
    account_expiry: str = "",
    page: int = 1,
    page_size: int = 100,
):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return list_accounts(locals())


@api_router.get("/groups")
async def iam_groups(request: Request, q: str = "", ou: str = "", privileged: str = "", scope: str = "", member_bucket: str = "", page: int = 1, page_size: int = 100):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return list_groups(locals())


@api_router.get("/risks")
async def iam_risks(request: Request, q: str = "", severity: str = "", risk_type: str = "", privileged: str = "", enabled: str = "", due: str = "", page: int = 1, page_size: int = 100):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return list_risks(locals())


@api_router.get("/sync-logs")
async def iam_sync_logs(request: Request, limit: int = 200, status: str = ""):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return {"logs": list_sync_logs(limit=limit, status=status)}


@api_router.get("/export/{kind}")
async def iam_export(kind: str, request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        rows = export_rows(kind)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    log_audit(user["username"], user["role"], "导出 IAM 报表", MODULE_NAME, kind, f"rows={len(rows)}", client_ip(request))
    return workbook_response(kind, rows, user["username"])


router.include_router(api_router)


@router.api_route("", methods=["GET"])
async def iam_root_redirect():
    return RedirectResponse(url="/iam/", status_code=307)


@router.get("/")
async def iam_index():
    init_iam_db()
    return FileResponse(STATIC_DIR / "index.html")


@router.get("/{asset_path:path}")
async def iam_static(asset_path: str):
    if asset_path.startswith("api/"):
        return JSONResponse({"error": "not found"}, status_code=404)
    path = resolve_asset_path(asset_path or "index.html", STATIC_DIR)
    if path and path.is_file():
        return FileResponse(path)
    return FileResponse(STATIC_DIR / "index.html")


def _legacy_workbook_response(kind: str, rows: list[dict], username: str) -> StreamingResponse:
    wb = Workbook()
    ws = wb.active or wb.create_sheet("report")
    ws.title = kind[:31]
    ws.append(["报表类型", kind])
    ws.append(["导出时间", now_local_text()])
    ws.append(["操作人", username])
    ws.append(["最近同步时间", latest_sync_time() or "-"])
    ws.append([])
    headers = export_headers(kind)
    ws.append([label for label, _key in headers])
    for row in rows:
        ws.append([format_export_value(row.get(key, "")) for _label, key in headers])
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    filename = f"lippi-iam-{kind}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _legacy_export_headers(kind: str) -> list[tuple[str, str]]:
    if kind in {"accounts", "privileged"}:
        return [
            ("登录名", "sam_account_name"),
            ("显示名", "display_name"),
            ("邮箱", "mail"),
            ("部门", "department"),
            ("OU", "ou_path"),
            ("启用", "enabled"),
            ("锁定", "locked"),
            ("高权限", "is_privileged"),
            ("高权限来源", "privileged_via"),
            ("最后登录", "last_logon_at"),
            ("密码最后修改", "pwd_last_set_at"),
            ("密码永不过期", "password_never_expires"),
            ("密码到期", "password_expires_at"),
            ("账号到期", "account_expires_at"),
            ("最近同步", "last_synced_at"),
        ]
    if kind == "groups":
        return [
            ("组名", "name"),
            ("SAM 名", "sam_account_name"),
            ("作用域", "scope"),
            ("成员数", "member_count"),
            ("高权限组", "is_privileged_group"),
            ("OU", "ou_path"),
            ("DN", "dn"),
            ("最近同步", "last_synced_at"),
        ]
    if kind == "risks":
        return [
            ("账号", "sam_account_name"),
            ("显示名", "display_name"),
            ("部门", "department"),
            ("OU", "ou_path"),
            ("高权限", "is_privileged"),
            ("启用", "enabled"),
            ("风险类型", "risk_type"),
            ("级别", "severity"),
            ("说明", "description"),
            ("依据", "evidence"),
            ("最后登录", "last_logon_at"),
            ("密码到期", "password_expires_at"),
            ("账号到期", "account_expires_at"),
            ("检测时间", "detected_at"),
        ]
    return [
        ("开始时间", "started_at"),
        ("结束时间", "finished_at"),
        ("类型", "sync_type"),
        ("状态", "status"),
        ("账号数", "account_count"),
        ("组数", "group_count"),
        ("风险数", "risk_count"),
        ("触发人", "triggered_by"),
        ("错误", "error"),
    ]


def _legacy_format_export_value(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "; ".join(str(item) for item in value)
    if isinstance(value, dict):
        return "; ".join(f"{key}={item}" for key, item in value.items())
    return str(value or "")


def export_headers(kind: str) -> list[tuple[str, str]]:
    if kind in {"accounts", "privileged"}:
        return [
            ("账号", "sam_account_name"),
            ("显示名", "display_name"),
            ("中文名", "cn"),
            ("描述", "description"),
            ("邮箱", "mail"),
            ("部门", "department"),
            ("OU", "ou_path"),
            ("启用", "enabled"),
            ("锁定", "locked"),
            ("高权限", "is_privileged"),
            ("高权限来源", "privileged_via"),
            ("最后登录", "last_logon_at"),
            ("密码最后修改", "pwd_last_set_at"),
            ("密码永不过期", "password_never_expires"),
            ("密码到期", "password_expires_at"),
            ("账号到期", "account_expires_at"),
            ("最近同步", "last_synced_at"),
        ]
    if kind == "groups":
        return [
            ("组名", "name"),
            ("SAM 名", "sam_account_name"),
            ("描述", "description"),
            ("作用域", "scope"),
            ("成员数", "member_count"),
            ("高权限组", "is_privileged_group"),
            ("OU", "ou_path"),
            ("DN", "dn"),
            ("最近同步", "last_synced_at"),
        ]
    if kind == "risks":
        return [
            ("账号", "sam_account_name"),
            ("显示名", "display_name"),
            ("部门", "department"),
            ("OU", "ou_path"),
            ("高权限", "is_privileged"),
            ("启用", "enabled"),
            ("风险类型", "risk_type"),
            ("级别", "severity"),
            ("说明", "description"),
            ("依据", "evidence"),
            ("最后登录", "last_logon_at"),
            ("密码到期", "password_expires_at"),
            ("账号到期", "account_expires_at"),
            ("检测时间", "detected_at"),
        ]
    return [
        ("开始时间", "started_at"),
        ("结束时间", "finished_at"),
        ("类型", "sync_type"),
        ("状态", "status"),
        ("账号数", "account_count"),
        ("组数", "group_count"),
        ("风险数", "risk_count"),
        ("触发人", "triggered_by"),
        ("错误", "error"),
    ]


def format_export_value(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "; ".join(str(item) for item in value)
    if isinstance(value, dict):
        return "; ".join(f"{key}={item}" for key, item in value.items())
    return str(value or "")


def workbook_response(kind: str, rows: list[dict], username: str) -> StreamingResponse:
    wb = Workbook()
    ws = wb.active or wb.create_sheet("report")
    ws.title = kind[:31]
    ws.append(["报表类型", kind])
    ws.append(["导出时间", now_local_text()])
    ws.append(["操作人", username])
    ws.append(["最近同步时间", latest_sync_time() or "-"])
    ws.append([])
    headers = export_headers(kind)
    ws.append([label for label, _key in headers])
    for row in rows:
        ws.append([format_export_value(row.get(key, "")) for _label, key in headers])
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    filename = f"lippi-iam-{kind}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def require_user(request: Request) -> dict | JSONResponse:
    payload = verify_session_token(request.cookies.get(SESSION_COOKIE_NAME, ""))
    if not payload:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    user = get_user(payload["username"])
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return user


def require_admin(request: Request) -> dict | JSONResponse:
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    if user.get("role") not in {"superadmin", "admin"}:
        return JSONResponse({"error": "admin required"}, status_code=403)
    return user


def client_ip(request: Request) -> str:
    return client_ip_from_request(request)


def now_local_text() -> str:
    from datetime import datetime

    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
