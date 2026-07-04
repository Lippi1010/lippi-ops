import hashlib
import json
import smtplib
import ssl
import urllib.request
from datetime import datetime, timedelta
from email.message import EmailMessage

from sqlalchemy.orm import Session

from .collector import collect_vcenter, test_vcenter_connection
from .models import CheckRun, Finding, NotificationSetting, RiskEvent, RiskState, RuleSetting, VCenter
from .report import create_excel_report
from .security import decrypt_text


SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def run_check(db: Session, vcenter_id: int) -> CheckRun:
    vcenter = db.get(VCenter, vcenter_id)
    if not vcenter:
        raise ValueError(f"vCenter not found: {vcenter_id}")
    running = db.query(CheckRun).filter(CheckRun.vcenter_id == vcenter_id, CheckRun.status == "running").first()
    if running:
        return running

    run = CheckRun(vcenter_id=vcenter.id, status="running")
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        result = collect_vcenter(
            host=vcenter.host,
            username=vcenter.username,
            password=decrypt_text(vcenter.password),
            verify_ssl=vcenter.verify_ssl,
            rules=get_rules(db),
        )
        summary = {**result["summary"], "templates": result.get("templates", []), "inventory": result.get("inventory", {})}
        findings = []
        seen_keys = set()
        new_or_active = []

        for item in result["findings"]:
            risk = upsert_risk_state(db, vcenter.id, item)
            seen_keys.add(risk.risk_key)
            finding = Finding(run_id=run.id, risk_key=risk.risk_key, risk_status=risk.status, owner=risk.owner, **item)
            db.add(finding)
            findings.append(finding)
            new_or_active.append(risk)

        recovered = mark_recovered(db, vcenter.id, seen_keys)
        run.summary = json.dumps({**summary, "recovered": len(recovered)}, ensure_ascii=False)
        run.status = "success"
        run.finished_at = datetime.utcnow()
        db.commit()
        db.refresh(run)

        report_path = create_excel_report(run, vcenter, findings, {**summary, "recovered": len(recovered)})
        run.report_path = report_path
        db.commit()
        db.refresh(run)

        send_notifications(db, vcenter, new_or_active, recovered)
        return run
    except Exception as exc:
        run.status = "failed"
        run.error = str(exc)
        run.finished_at = datetime.utcnow()
        db.commit()
        db.refresh(run)
        return run


def get_rules(db: Session) -> dict:
    values = {}
    enabled = {}
    for row in db.query(RuleSetting).all():
        enabled[row.key] = bool(row.enabled)
        try:
            values[row.key] = int(row.value)
        except ValueError:
            values[row.key] = row.value
    values["_enabled"] = enabled
    return values


def test_connection(host: str, username: str, password: str, verify_ssl: bool = False) -> dict:
    return test_vcenter_connection(host=host, username=username, password=password, verify_ssl=verify_ssl)


def upsert_risk_state(db: Session, vcenter_id: int, item: dict) -> RiskState:
    key = _risk_key(vcenter_id, item)
    now = datetime.utcnow()
    risk = db.query(RiskState).filter(RiskState.risk_key == key).first()
    if not risk:
        risk = RiskState(
            risk_key=key,
            vcenter_id=vcenter_id,
            severity=item["severity"],
            category=item["category"],
            object_type=item["object_type"],
            object_name=item["object_name"],
            object_ip=item.get("object_ip", ""),
            message=item["message"],
            recommendation=item["recommendation"],
            status="new",
            first_seen_at=now,
            last_seen_at=now,
            occurrences=1,
        )
        db.add(risk)
        db.flush()
        db.add(RiskEvent(risk_key=risk.risk_key, username="system", action="new_risk", detail=item["message"]))
        return risk

    if risk.status in ("recovered",):
        risk.status = "new"
        risk.first_seen_at = now
        risk.occurrences = 1
        db.add(RiskEvent(risk_key=risk.risk_key, username="system", action="risk_reopen", detail=item["message"]))
    elif risk.status not in ("acknowledged", "ignored"):
        risk.status = "ongoing"
        risk.occurrences = (risk.occurrences or 0) + 1
    risk.severity = item["severity"]
    risk.object_ip = item.get("object_ip", "")
    risk.message = item["message"]
    risk.recommendation = item["recommendation"]
    risk.last_seen_at = now
    risk.recovered_at = None
    db.flush()
    return risk


def mark_recovered(db: Session, vcenter_id: int, seen_keys: set[str]) -> list[RiskState]:
    now = datetime.utcnow()
    recovered = []
    active = db.query(RiskState).filter(RiskState.vcenter_id == vcenter_id, RiskState.status.notin_(["recovered", "ignored"])).all()
    for risk in active:
        if risk.risk_key not in seen_keys:
            risk.status = "recovered"
            risk.recovered_at = now
            db.add(RiskEvent(risk_key=risk.risk_key, username="system", action="risk_recovered", detail=risk.message))
            recovered.append(risk)
    db.flush()
    return recovered


def send_notifications(db: Session, vcenter: VCenter, risks: list[RiskState], recovered: list[RiskState]):
    setting = db.query(NotificationSetting).first()
    if not setting:
        return

    min_rank = SEVERITY_RANK.get(setting.min_severity, 4)
    repeat_delta = timedelta(hours=setting.repeat_hours or 24)
    now = datetime.utcnow()
    notify_items = []
    for risk in risks:
        if SEVERITY_RANK.get(risk.severity, 0) < min_rank:
            continue
        if risk.status in ("acknowledged", "ignored"):
            continue
        if risk.last_notified_at and now - risk.last_notified_at < repeat_delta:
            continue
        notify_items.append(risk)

    for risk in notify_items:
        text = (
            f"## Lippi vCheck Critical Alert\n"
            f"> vCenter: {vcenter.name} ({vcenter.host})\n"
            f"> Object: {risk.object_type} / {risk.object_name}\n"
            f"> Severity: {risk.severity}\n"
            f"> Status: {risk.status}\n\n"
            f"**Issue:** {risk.message}\n\n"
            f"**Recommendation:** {risk.recommendation}"
        )
        subject = f"Lippi vCheck 告警：{vcenter.name} {risk.object_name} {risk.severity}"
        _send_enabled_channels(setting, subject, text)
        risk.last_notified_at = now

    if setting.send_recovery:
        for risk in recovered:
            if risk.last_notified_at:
                text = f"## Lippi vCheck Recovery\n> vCenter: {vcenter.name}\n> Object: {risk.object_type} / {risk.object_name}\n\nRisk recovered: {risk.message}"
                _send_enabled_channels(setting, f"Lippi vCheck 恢复：{vcenter.name} {risk.object_name}", text)
    db.commit()


def send_test_notification(webhook: str, smtp: dict | None = None):
    if webhook:
        _send_wechat(webhook, "## Lippi vCheck Test\nEnterprise WeChat notification is configured successfully.")
    if smtp and smtp.get("enabled"):
        _send_smtp(
            host=smtp.get("host", ""),
            port=int(smtp.get("port") or 465),
            username=smtp.get("username", ""),
            password=smtp.get("password", ""),
            use_tls=bool(smtp.get("use_tls", True)),
            sender=smtp.get("sender", ""),
            recipients=smtp.get("recipients", ""),
            subject="Lippi vCheck SMTP 测试",
            body="Lippi vCheck SMTP notification is configured successfully.",
        )


def _send_enabled_channels(setting: NotificationSetting, subject: str, markdown: str):
    if setting.enabled and setting.webhook:
        webhook = decrypt_text(setting.webhook)
        if webhook:
            _send_wechat(webhook, markdown)
    if setting.smtp_enabled:
        _send_smtp(
            host=setting.smtp_host,
            port=setting.smtp_port or 465,
            username=setting.smtp_username,
            password=decrypt_text(setting.smtp_password) if setting.smtp_password else "",
            use_tls=setting.smtp_use_tls,
            sender=setting.smtp_from,
            recipients=setting.smtp_to,
            subject=subject,
            body=markdown.replace("## ", "").replace("> ", ""),
        )


def _send_wechat(webhook: str, markdown: str):
    payload = json.dumps({"msgtype": "markdown", "markdown": {"content": markdown}}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(webhook, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        resp.read()


def _send_smtp(host: str, port: int, username: str, password: str, use_tls: bool, sender: str, recipients: str, subject: str, body: str):
    if not host or not sender or not recipients:
        raise ValueError("SMTP host, sender and recipients are required")
    to_addrs = [item.strip() for item in recipients.replace(";", ",").split(",") if item.strip()]
    if not to_addrs:
        raise ValueError("SMTP recipients are required")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(to_addrs)
    msg.set_content(body)
    context = ssl.create_default_context()
    if use_tls:
        with smtplib.SMTP_SSL(host, port, timeout=12, context=context) as server:
            if username:
                server.login(username, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=12) as server:
            if username:
                server.starttls(context=context)
                server.login(username, password)
            server.send_message(msg)


def _risk_key(vcenter_id: int, item: dict) -> str:
    raw = "|".join([
        str(vcenter_id),
        item["category"],
        item["object_type"],
        item["object_name"],
        item["message"],
    ])
    return hashlib.sha256(raw.encode()).hexdigest()
