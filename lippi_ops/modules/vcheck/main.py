import json
import secrets
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Cookie, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from .db import get_db, init_db
from .models import AuditLog, CheckRun, Finding, NotificationSetting, RiskEvent, RiskState, RuleSetting, User, VCenter
from .schemas import FindingSeverityUpdate, IdBatch, NotificationIn, RiskBatchUpdate, RiskUpdate, RuleUpdate, VCenterIn, VCenterOut, VCenterUpdate
from .scheduler import job_status, refresh_jobs, start_scheduler
from .security import decrypt_text, encrypt_text, hash_password
from .service import send_test_notification, run_check, test_connection
from .report import create_findings_export, create_risks_export

from lippi_ops import __version__ as OPS_VERSION
from lippi_ops.auth import SESSION_COOKIE_NAME
from lippi_ops.integration import map_ops_role_to_vcheck, platform_display_role, read_ops_cookie


BASE_DIR = Path(__file__).resolve().parent
VERSION = OPS_VERSION
BEIJING_TZ = ZoneInfo("Asia/Shanghai")
router = APIRouter()


@router.on_event("startup")
def on_startup():
    init_db()
    start_scheduler()


def current_user(
    lippi_ops_session: str = Cookie(default="", alias=SESSION_COOKIE_NAME),
    db: Session = Depends(get_db),
) -> User:
    ops_user = read_ops_cookie(lippi_ops_session) if lippi_ops_session else None
    if not ops_user:
        raise HTTPException(status_code=401, detail="unauthorized")
    return _ensure_ops_user(db, ops_user["username"], ops_user.get("role", "readonly"))


def _ensure_ops_user(db: Session, username: str, role: str) -> User:
    mapped_role = map_ops_role_to_vcheck(role)
    user = db.query(User).filter(User.username == username).first()
    if not user:
        user = User(
            username=username,
            password_hash=hash_password(secrets.token_urlsafe(24)),
            role=mapped_role,
            enabled=True,
        )
        db.add(user)
    else:
        user.role = mapped_role
        user.enabled = True
    db.commit()
    db.refresh(user)
    return user


def audit(db: Session, username: str, action: str, detail: str = ""):
    db.add(AuditLog(username=username, action=action, detail=detail))
    db.commit()
    try:
        from lippi_ops.db import log_audit as log_ops_audit

        log_ops_audit(username, "", action, "Lippi vCheck", action, detail)
    except Exception:
        pass


def require_operator(user: User):
    if user.role not in {"superadmin", "admin"}:
        raise HTTPException(status_code=403, detail="readonly user cannot perform this operation")


def require_superadmin(user: User):
    if user.role != "superadmin":
        raise HTTPException(status_code=403, detail="superadmin required")


@router.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return {"username": user.username, "role": user.role, "display_role": platform_display_role(user.role)}



@router.get("/api/health")
def health():
    return {"status": "ok", "name": "Lippi vCheck", "version": VERSION}


@router.get("/api/dashboard")
def dashboard(db: Session = Depends(get_db), user: User = Depends(current_user)):
    latest_runs = db.query(CheckRun).order_by(desc(CheckRun.started_at)).limit(5).all()
    severity = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    categories = {"capacity": 0, "snapshot": 0, "vmtools": 0}
    active_risks = db.query(RiskState).filter(RiskState.status.notin_(["recovered", "ignored"])).all()
    for row in active_risks:
        severity[row.severity] = severity.get(row.severity, 0) + 1
        if row.category in categories:
            categories[row.category] += 1
    total_active = sum(severity.values())
    health_score = max(0, 100 - severity["critical"] * 12 - severity["high"] * 6 - severity["medium"] * 2 - severity["low"])
    active_risks.sort(key=lambda item: (_severity_rank(item.severity), item.last_seen_at or item.first_seen_at or datetime.min), reverse=True)
    vcenter_names = {row.id: row.name for row in db.query(VCenter).all()}
    return {
        "version": VERSION,
        "health_score": health_score,
        "vcenters": db.query(VCenter).count(),
        "enabled_vcenters": db.query(VCenter).filter(VCenter.enabled.is_(True)).count(),
        "runs": db.query(CheckRun).count(),
        "active_risks": total_active,
        "severity": severity,
        "key_categories": categories,
        "latest_runs": [_run_out(item) for item in latest_runs],
        "top_risks": [_risk_out(item) for item in active_risks[:4]],
        "worst_vcenters": _top_vcenters(active_risks, vcenter_names),
        "top_datastores": [_risk_out(item) for item in active_risks if item.object_type == "Datastore"][:5],
        "top_snapshots": [_risk_out(item) for item in active_risks if item.category == "snapshot"][:5],
    }


@router.get("/api/vcenters", response_model=list[VCenterOut])
def list_vcenters(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return db.query(VCenter).order_by(VCenter.id).all()


@router.get("/api/vcenters/status")
def list_vcenter_status(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(VCenter).order_by(VCenter.id).all()
    return [{**_vcenter_out(item), "schedule_status": job_status(item.id)} for item in rows]


@router.post("/api/vcenters", response_model=VCenterOut)
def add_vcenter(payload: VCenterIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    vc = VCenter(
        name=payload.name,
        host=payload.host,
        username=payload.username,
        password=encrypt_text(payload.password),
        verify_ssl=payload.verify_ssl,
        enabled=payload.enabled,
        schedule_cron=payload.schedule_cron,
    )
    db.add(vc)
    db.commit()
    db.refresh(vc)
    refresh_jobs()
    audit(db, user.username, "add_vcenter", vc.host)
    return vc


@router.patch("/api/vcenters/{vcenter_id}", response_model=VCenterOut)
def update_vcenter(vcenter_id: int, payload: VCenterUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    vc = db.get(VCenter, vcenter_id)
    if not vc:
        raise HTTPException(status_code=404, detail="vCenter not found")
    vc.name = payload.name
    vc.host = payload.host
    vc.username = payload.username
    if payload.password:
        vc.password = encrypt_text(payload.password)
    vc.verify_ssl = payload.verify_ssl
    vc.enabled = payload.enabled
    vc.schedule_cron = payload.schedule_cron
    db.commit()
    db.refresh(vc)
    refresh_jobs()
    audit(db, user.username, "update_vcenter", vc.host)
    return vc


@router.post("/api/vcenters/test")
def test_vcenter_payload(payload: VCenterIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    result = test_connection(payload.host, payload.username, payload.password, payload.verify_ssl)
    audit(db, user.username, "test_vcenter", payload.host)
    return result


@router.post("/api/vcenters/{vcenter_id}/test")
def test_vcenter_saved(vcenter_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    vc = db.get(VCenter, vcenter_id)
    if not vc:
        raise HTTPException(status_code=404, detail="vCenter not found")
    result = test_connection(vc.host, vc.username, decrypt_text(vc.password), vc.verify_ssl)
    audit(db, user.username, "test_vcenter", vc.host)
    return result


@router.delete("/api/vcenters/{vcenter_id}")
def delete_vcenter(vcenter_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    vc = db.get(VCenter, vcenter_id)
    if not vc:
        raise HTTPException(status_code=404, detail="vCenter not found")
    detail = vc.host
    try:
        for run in db.query(CheckRun).filter(CheckRun.vcenter_id == vcenter_id).all():
            _delete_run_row(db, run)
        db.query(RiskState).filter(RiskState.vcenter_id == vcenter_id).delete(synchronize_session=False)
        db.query(VCenter).filter(VCenter.id == vcenter_id).delete(synchronize_session=False)
        db.add(AuditLog(username=user.username, action="delete_vcenter", detail=detail))
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"delete failed: {exc}") from exc
    refresh_jobs()
    return {"ok": True}


@router.post("/api/vcenters/run-batch")
def run_vcenters(payload: IdBatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    if not payload.ids:
        raise HTTPException(status_code=400, detail="ids required")
    rows = db.query(VCenter).filter(VCenter.id.in_(payload.ids), VCenter.enabled.is_(True)).all()
    results = []
    for vc in rows:
        run = run_check(db, vc.id)
        results.append(_run_out(run))
    audit(db, user.username, "run_check_batch", f"count={len(results)}")
    return {"ok": True, "runs": results}


@router.post("/api/vcenters/{vcenter_id}/run")
def run_vcenter(vcenter_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    vc = db.get(VCenter, vcenter_id)
    if not vc:
        raise HTTPException(status_code=404, detail="vCenter not found")
    if not vc.enabled:
        raise HTTPException(status_code=400, detail="vCenter is disabled")
    run = run_check(db, vcenter_id)
    audit(db, user.username, "run_check", str(vcenter_id))
    return _run_out(run)


@router.get("/api/runs")
def list_runs(page: int = 1, page_size: int = 50, db: Session = Depends(get_db), user: User = Depends(current_user)):
    page = max(page, 1)
    page_size = min(max(page_size, 10), 200)
    query = db.query(CheckRun).order_by(desc(CheckRun.started_at))
    total = query.count()
    runs = query.offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [_run_out(item) for item in runs], "total": total, "page": page, "page_size": page_size}


@router.delete("/api/runs/{run_id}")
def delete_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    run = db.get(CheckRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    _delete_run_row(db, run)
    db.commit()
    audit(db, user.username, "delete_run", str(run_id))
    return {"ok": True}


@router.post("/api/runs/delete")
def delete_runs(payload: IdBatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    if not payload.ids:
        raise HTTPException(status_code=400, detail="ids required")
    rows = db.query(CheckRun).filter(CheckRun.id.in_(payload.ids)).all()
    for run in rows:
        _delete_run_row(db, run)
    db.commit()
    audit(db, user.username, "delete_runs", f"count={len(rows)}")
    return {"ok": True, "deleted": len(rows)}


@router.get("/api/runs/{run_id}/findings")
def list_findings(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    run = db.get(CheckRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    return [_finding_out(item) for item in run.findings]


@router.get("/api/runs/{run_id}/detail")
def run_detail(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    run = db.get(CheckRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    findings = [_finding_out(item) for item in run.findings]
    run_summary = _safe_summary(run.summary)
    by_severity = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    by_object_type = {}
    by_category = {}
    for item in findings:
        by_severity[item["severity"]] = by_severity.get(item["severity"], 0) + 1
        by_object_type[item["object_type"]] = by_object_type.get(item["object_type"], 0) + 1
        by_category[item["category"]] = by_category.get(item["category"], 0) + 1
    return {
        "run": _run_out(run),
        "summary": {
            "total": len(findings),
            "by_severity": by_severity,
            "by_object_type": by_object_type,
            "by_category": by_category,
            "templates": len(run_summary.get("templates", [])),
        },
        "findings": findings,
        "vm_findings": [item for item in findings if item["object_type"].lower() == "vm"],
        "host_findings": [item for item in findings if item["object_type"].lower() == "esxi"],
        "datastore_findings": [item for item in findings if item["object_type"].lower() == "datastore"],
        "cluster_findings": [item for item in findings if item["object_type"].lower() == "cluster"],
        "templates": run_summary.get("templates", []),
    }


@router.get("/api/runs/{run_id}/report")
def download_report(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    run = db.get(CheckRun, run_id)
    if not run or not run.report_path:
        raise HTTPException(status_code=404, detail="report not found")
    path = Path(run.report_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="report file not found")
    return FileResponse(path, filename=path.name)


@router.get("/api/runs/{run_id}/findings/export")
def export_findings(run_id: int, severity: str = "", ids: str = "", db: Session = Depends(get_db), user: User = Depends(current_user)):
    run = db.get(CheckRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")

    query = db.query(Finding).filter(Finding.run_id == run_id)
    selected_ids = _parse_int_list(ids)
    if selected_ids:
        query = query.filter(Finding.id.in_(selected_ids))
    selected_severities = _parse_csv(severity)
    if selected_severities:
        allowed = {"critical", "high", "medium", "low"}
        invalid = [item for item in selected_severities if item not in allowed]
        if invalid:
            raise HTTPException(status_code=400, detail="invalid severity")
        query = query.filter(Finding.severity.in_(selected_severities))

    findings = query.order_by(desc(Finding.severity), Finding.category, Finding.object_name).all()
    title = "选择性问题导出"
    if selected_ids:
        title = "勾选问题导出"
    elif selected_severities:
        title = "级别筛选导出"
    content = create_findings_export(run, run.vcenter, findings, title)
    filename = f"lippi-vcheck-findings-{run_id}-{datetime.now(BEIJING_TZ).strftime('%Y%m%d%H%M%S')}.xlsx"
    audit(db, user.username, "export_findings", f"run={run_id}, count={len(findings)}")
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/risks")
def list_risks(status: str = "active", severity: str = "", q: str = "", sort: str = "severity", category: str = "", page: int = 1, page_size: int = 50, db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = _risk_rows(db, status, severity, q, sort, category)
    page = max(page, 1)
    page_size = min(max(page_size, 10), 200)
    start = (page - 1) * page_size
    return {"items": [_risk_out(item) for item in rows[start:start + page_size]], "total": len(rows), "page": page, "page_size": page_size}


@router.get("/api/risks/export")
def export_risks(status: str = "active", severity: str = "", q: str = "", sort: str = "severity", category: str = "", ids: str = "", db: Session = Depends(get_db), user: User = Depends(current_user)):
    selected_ids = _parse_int_list(ids)
    if selected_ids:
        rows = db.query(RiskState).filter(RiskState.id.in_(selected_ids)).all()
        rows = _sort_risks(rows, sort)
        title = "勾选风险导出"
    else:
        rows = _risk_rows(db, status, severity, q, sort, category)
        title = "风险中心全部导出"
    content = create_risks_export(rows, title)
    filename = f"lippi-vcheck-risks-{datetime.now(BEIJING_TZ).strftime('%Y%m%d%H%M%S')}.xlsx"
    audit(db, user.username, "export_risks", f"count={len(rows)}")
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.patch("/api/risks/{risk_id}")
def update_risk(risk_id: int, payload: RiskUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    risk = db.get(RiskState, risk_id)
    if not risk:
        raise HTTPException(status_code=404, detail="risk not found")
    allowed = {"new", "ongoing", "acknowledged", "ignored", "recovered"}
    if payload.status not in allowed:
        raise HTTPException(status_code=400, detail="invalid status")
    risk.status = payload.status
    risk.owner = payload.owner
    risk.note = payload.note
    db.add(RiskEvent(risk_key=risk.risk_key, username=user.username, action="update_risk", detail=f"status={payload.status}, owner={payload.owner}, note={payload.note}"))
    db.commit()
    audit(db, user.username, "update_risk", f"{risk_id}:{payload.status}")
    return _risk_out(risk)


@router.get("/api/risks/{risk_id}/events")
def risk_events(risk_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    risk = db.get(RiskState, risk_id)
    if not risk:
        raise HTTPException(status_code=404, detail="risk not found")
    rows = db.query(RiskEvent).filter(RiskEvent.risk_key == risk.risk_key).order_by(desc(RiskEvent.created_at)).limit(50).all()
    return [{"id": row.id, "username": row.username, "action": row.action, "detail": row.detail, "created_at": format_bj(row.created_at)} for row in rows]


@router.patch("/api/risks-batch")
def batch_update_risks(payload: RiskBatchUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    if not payload.ids:
        raise HTTPException(status_code=400, detail="ids required")
    allowed_status = {"new", "ongoing", "acknowledged", "ignored", "recovered"}
    allowed_severity = {"critical", "high", "medium", "low"}
    if payload.status and payload.status not in allowed_status:
        raise HTTPException(status_code=400, detail="invalid status")
    if payload.severity and payload.severity not in allowed_severity:
        raise HTTPException(status_code=400, detail="invalid severity")
    risks = db.query(RiskState).filter(RiskState.id.in_(payload.ids)).all()
    for risk in risks:
        if payload.status:
            risk.status = payload.status
        if payload.severity:
            risk.severity = payload.severity
            db.query(Finding).filter(Finding.risk_key == risk.risk_key).update({"severity": payload.severity}, synchronize_session=False)
        if payload.owner:
            risk.owner = payload.owner
        if payload.clear_owner:
            risk.owner = ""
        if payload.note:
            risk.note = payload.note
        if payload.clear_note:
            risk.note = ""
        db.add(RiskEvent(risk_key=risk.risk_key, username=user.username, action="batch_update_risk", detail=f"status={payload.status or ''}, severity={payload.severity or ''}, owner={payload.owner}, note={payload.note}, clear_owner={payload.clear_owner}, clear_note={payload.clear_note}"))
    db.commit()
    audit(db, user.username, "batch_update_risks", f"count={len(risks)}")
    return {"ok": True, "updated": len(risks)}


@router.patch("/api/findings/{finding_id}/severity")
def update_finding_severity(finding_id: int, payload: FindingSeverityUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    allowed = {"critical", "high", "medium", "low"}
    if payload.severity not in allowed:
        raise HTTPException(status_code=400, detail="invalid severity")
    finding = db.get(Finding, finding_id)
    if not finding:
        raise HTTPException(status_code=404, detail="finding not found")
    finding.severity = payload.severity
    if finding.risk_key:
        risk = db.query(RiskState).filter(RiskState.risk_key == finding.risk_key).first()
        if risk:
            risk.severity = payload.severity
            db.add(RiskEvent(risk_key=risk.risk_key, username=user.username, action="update_finding_severity", detail=f"finding={finding_id}, severity={payload.severity}"))
    db.commit()
    audit(db, user.username, "update_finding_severity", f"{finding_id}:{payload.severity}")
    return _finding_out(finding)


@router.get("/api/rules")
def get_rules(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return [{"key": r.key, "value": r.value, "label": r.label, "enabled": r.enabled} for r in db.query(RuleSetting).order_by(RuleSetting.id).all()]


@router.put("/api/rules")
def update_rules(payload: list[RuleUpdate], db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    for item in payload:
        row = db.query(RuleSetting).filter(RuleSetting.key == item.key).first()
        if row:
            row.value = item.value
            row.enabled = item.enabled
    db.commit()
    audit(db, user.username, "update_rules", str(len(payload)))
    return {"ok": True}


@router.get("/api/notification")
def get_notification(db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.query(NotificationSetting).first()
    if not row:
        return {}
    webhook = decrypt_text(row.webhook)
    return {
        "enabled": row.enabled,
        "webhook_masked": mask_secret(webhook),
        "min_severity": row.min_severity,
        "repeat_hours": row.repeat_hours,
        "send_recovery": row.send_recovery,
        "smtp_enabled": row.smtp_enabled,
        "smtp_host": row.smtp_host,
        "smtp_port": row.smtp_port,
        "smtp_username": row.smtp_username,
        "smtp_password_masked": mask_secret(decrypt_text(row.smtp_password) if row.smtp_password else ""),
        "smtp_use_tls": row.smtp_use_tls,
        "smtp_from": row.smtp_from,
        "smtp_to": row.smtp_to,
    }


@router.put("/api/notification")
def update_notification(payload: NotificationIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    row = db.query(NotificationSetting).first()
    if not row:
        row = NotificationSetting(name="Enterprise WeChat")
        db.add(row)
    if payload.webhook:
        row.webhook = encrypt_text(payload.webhook)
    row.enabled = payload.enabled
    row.min_severity = payload.min_severity
    row.repeat_hours = payload.repeat_hours
    row.send_recovery = payload.send_recovery
    row.smtp_enabled = payload.smtp_enabled
    row.smtp_host = payload.smtp_host
    row.smtp_port = payload.smtp_port
    row.smtp_username = payload.smtp_username
    if payload.smtp_password:
        row.smtp_password = encrypt_text(payload.smtp_password)
    row.smtp_use_tls = payload.smtp_use_tls
    row.smtp_from = payload.smtp_from
    row.smtp_to = payload.smtp_to
    db.commit()
    audit(db, user.username, "update_notification", f"enabled={payload.enabled}")
    return {"ok": True}


@router.post("/api/notification/test")
def test_notification(payload: NotificationIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_operator(user)
    row = db.query(NotificationSetting).first()
    webhook = payload.webhook or (decrypt_text(row.webhook) if row and row.webhook else "")
    smtp_password = payload.smtp_password or (decrypt_text(row.smtp_password) if row and row.smtp_password else "")
    smtp = {
        "enabled": payload.smtp_enabled,
        "host": payload.smtp_host,
        "port": payload.smtp_port,
        "username": payload.smtp_username,
        "password": smtp_password,
        "use_tls": payload.smtp_use_tls,
        "sender": payload.smtp_from,
        "recipients": payload.smtp_to,
    }
    if not webhook and not payload.smtp_enabled:
        raise HTTPException(status_code=400, detail="webhook or smtp required")
    send_test_notification(webhook, smtp)
    audit(db, user.username, "test_notification", "notification")
    return {"ok": True}


@router.post("/api/notification/preview")
def notification_preview(payload: NotificationIn, user: User = Depends(current_user)):
    return {
        "subject": "Lippi vCheck 告警：vCenter01 Demo-VM critical",
        "wechat": (
            "## Lippi vCheck Critical Alert\n"
            "> vCenter: vCenter01 (10.0.0.10)\n"
            "> Object: VM / Demo-VM\n"
            f"> Severity: {payload.min_severity}\n"
            "> Status: new\n\n"
            "**Issue:** Datastore 剩余空间不足或 VMware Tools 异常。\n\n"
            "**Recommendation:** 请按风险中心处理建议完成闭环。"
        ),
        "smtp": "主题、vCenter、对象、级别、状态、问题信息和处理建议会通过邮件正文发送。",
    }


@router.get("/api/audit")
def list_audit(db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_superadmin(user)
    rows = db.query(AuditLog).order_by(desc(AuditLog.created_at)).limit(100).all()
    return [{"id": r.id, "username": r.username, "action": r.action, "detail": r.detail, "created_at": format_bj(r.created_at)} for r in rows]


@router.delete("/api/audit/{audit_id}")
def delete_audit(audit_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_superadmin(user)
    row = db.get(AuditLog, audit_id)
    if not row:
        raise HTTPException(status_code=404, detail="audit not found")
    db.delete(row)
    db.commit()
    db.add(AuditLog(username=user.username, action="delete_audit", detail=str(audit_id)))
    db.commit()
    return {"ok": True}


@router.post("/api/audit/delete")
def delete_audits(payload: IdBatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_superadmin(user)
    if not payload.ids:
        raise HTTPException(status_code=400, detail="ids required")
    deleted = db.query(AuditLog).filter(AuditLog.id.in_(payload.ids)).delete(synchronize_session=False)
    db.commit()
    db.add(AuditLog(username=user.username, action="delete_audits", detail=f"count={deleted}"))
    db.commit()
    return {"ok": True, "deleted": deleted}


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 14:
        return "***"
    return f"{value[:10]}...{value[-4:]}"


def _run_out(run: CheckRun):
    summary = _safe_summary(run.summary)
    severity = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for item in run.findings or []:
        if item.severity in severity:
            severity[item.severity] += 1
    summary.setdefault("severity", severity)
    return {
        "id": run.id,
        "vcenter_id": run.vcenter_id,
        "vcenter_name": run.vcenter.name if run.vcenter else "",
        "status": run.status,
        "started_at": format_bj(run.started_at),
        "finished_at": format_bj(run.finished_at),
        "summary": summary,
        "error": run.error,
        "has_report": bool(run.report_path),
    }


def _safe_summary(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _finding_out(item: Finding):
    return {
        "id": item.id,
        "severity": item.severity,
        "category": item.category,
        "object_type": item.object_type,
        "object_name": item.object_name,
        "object_ip": item.object_ip,
        "message": item.message,
        "recommendation": item.recommendation,
        "risk_key": item.risk_key,
        "risk_status": item.risk_status,
        "owner": item.owner,
    }


def _parse_csv(value: str):
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def _parse_int_list(value: str):
    ids = []
    for item in _parse_csv(value):
        try:
            ids.append(int(item))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid ids") from exc
    return ids


def _risk_rows(db: Session, status: str = "active", severity: str = "", q: str = "", sort: str = "severity", category: str = ""):
    query = db.query(RiskState)
    if status == "active":
        query = query.filter(RiskState.status.notin_(["recovered", "ignored"]))
    elif status != "all":
        query = query.filter(RiskState.status == status)
    if severity and severity != "all":
        query = query.filter(RiskState.severity == severity)
    if category:
        query = query.filter(RiskState.category == category)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(or_(
            RiskState.object_name.ilike(pattern),
            RiskState.object_ip.ilike(pattern),
            RiskState.message.ilike(pattern),
            RiskState.recommendation.ilike(pattern),
            RiskState.category.ilike(pattern),
            RiskState.object_type.ilike(pattern),
            RiskState.owner.ilike(pattern),
            RiskState.note.ilike(pattern),
        ))
    return _sort_risks(query.all(), sort)


def _sort_risks(rows: list[RiskState], sort: str):
    if sort == "name":
        return sorted(rows, key=lambda item: (item.object_name or "").lower())
    if sort == "ip":
        return sorted(rows, key=lambda item: _ip_sort_key(item.object_ip or ""))
    if sort == "last_seen":
        return sorted(rows, key=lambda item: item.last_seen_at or item.first_seen_at or datetime.min, reverse=True)
    return sorted(rows, key=lambda item: (_severity_rank(item.severity), item.last_seen_at or item.first_seen_at or datetime.min), reverse=True)


def _ip_sort_key(value: str):
    parts = str(value or "").split(".")
    if len(parts) == 4:
        try:
            return tuple(int(part) for part in parts)
        except ValueError:
            pass
    return (999, 999, 999, 999, value or "")


def _risk_out(item: RiskState):
    return {
        "id": item.id,
        "risk_key": item.risk_key,
        "vcenter_id": item.vcenter_id,
        "severity": item.severity,
        "category": item.category,
        "object_type": item.object_type,
        "object_name": item.object_name,
        "object_ip": item.object_ip,
        "message": item.message,
        "recommendation": item.recommendation,
        "status": item.status,
        "owner": item.owner,
        "note": item.note,
        "first_seen_at": format_bj(item.first_seen_at),
        "last_seen_at": format_bj(item.last_seen_at),
        "recovered_at": format_bj(item.recovered_at),
        "occurrences": item.occurrences,
        "age_days": (datetime.utcnow() - item.first_seen_at).days if item.first_seen_at else 0,
    }


def _top_vcenters(risks: list[RiskState], names: dict[int, str]):
    scores = {}
    counts = {}
    for risk in risks:
        scores[risk.vcenter_id] = scores.get(risk.vcenter_id, 0) + _severity_rank(risk.severity)
        counts[risk.vcenter_id] = counts.get(risk.vcenter_id, 0) + 1
    rows = sorted(scores, key=lambda vid: (scores[vid], counts[vid]), reverse=True)[:5]
    return [{"vcenter_id": vid, "name": names.get(vid, str(vid)), "score": scores[vid], "risks": counts[vid]} for vid in rows]


def _vcenter_out(item: VCenter):
    return {
        "id": item.id,
        "name": item.name,
        "host": item.host,
        "username": item.username,
        "verify_ssl": item.verify_ssl,
        "enabled": item.enabled,
        "schedule_cron": item.schedule_cron,
    }


def _delete_run_row(db: Session, run: CheckRun):
    report_path = Path(run.report_path) if run.report_path else None
    db.query(Finding).filter(Finding.run_id == run.id).delete(synchronize_session=False)
    db.delete(run)
    if report_path and report_path.exists():
        try:
            report_path.unlink()
        except OSError:
            pass


def _user_out(item: User):
    return {
        "id": item.id,
        "username": item.username,
        "role": item.role,
        "enabled": item.enabled,
        "created_at": format_bj(item.created_at),
        "last_login_at": format_bj(item.last_login_at),
        "last_login_ip": item.last_login_ip or "",
        "password_changed_at": format_bj(item.password_changed_at),
    }


def _severity_rank(value: str) -> int:
    return {"critical": 4, "high": 3, "medium": 2, "low": 1}.get(value, 0)


def format_bj(value: datetime | None) -> str:
    if not value:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo("UTC"))
    return value.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")
