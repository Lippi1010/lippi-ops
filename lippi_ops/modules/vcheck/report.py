from datetime import datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .config import settings


SEVERITY_LABELS = {
    "critical": "Critical",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
}

CN_SEVERITY_LABELS = {
    "critical": "严重",
    "high": "高",
    "medium": "中",
    "low": "低",
}

CN_STATUS_LABELS = {
    "new": "新发现",
    "ongoing": "持续中",
    "acknowledged": "已确认",
    "ignored": "已忽略",
    "recovered": "已恢复",
}

CN_OBJECT_LABELS = {
    "VM": "虚拟机",
    "ESXi": "主机",
    "Datastore": "存储",
    "Cluster": "集群",
}

CN_CATEGORY_LABELS = {
    "capacity": "容量",
    "snapshot": "快照",
    "vmtools": "VMware Tools",
    "inventory": "资产",
    "host": "主机",
    "cluster": "集群",
    "baseline": "基线",
}


def create_excel_report(run, vcenter, findings, summary: dict) -> str:
    settings.report_dir.mkdir(parents=True, exist_ok=True)
    filename = f"lippi-vcheck-{vcenter.name}-{run.id}-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}.xlsx"
    path = Path(settings.report_dir) / filename

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Lippi vCheck Inspection Report"])
    ws["A1"].font = Font(size=16, bold=True)
    ws.append(["vCenter", vcenter.name])
    ws.append(["Address", vcenter.host])
    ws.append(["Started At", _format_bj(run.started_at)])
    ws.append(["Finished At", _format_bj(run.finished_at)])
    ws.append(["ESXi Hosts", summary.get("hosts", 0)])
    ws.append(["Clusters", summary.get("clusters", 0)])
    ws.append(["Datastores", summary.get("datastores", 0)])
    ws.append(["VMs", summary.get("vms", 0)])
    ws.append(["VM Templates", len(summary.get("templates", []))])
    ws.append(["Findings", len(findings)])
    ws.append(["Recovered Risks", summary.get("recovered", 0)])

    detail = wb.create_sheet("Findings")
    headers = ["Severity", "Status", "Owner", "Category", "Object Type", "Object Name", "IP Address", "Issue", "Recommendation"]
    detail.append(headers)
    for cell in detail[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9EAF7")

    for item in findings:
        detail.append([
            SEVERITY_LABELS.get(item.severity, item.severity),
            item.risk_status or "new",
            item.owner or "",
            item.category,
            item.object_type,
            item.object_name,
            getattr(item, "object_ip", "") or "",
            item.message,
            item.recommendation,
        ])

    templates = summary.get("templates", [])
    if templates:
        template_sheet = wb.create_sheet("VM Templates")
        template_sheet.append(["Name", "IP Address", "Power State", "Guest OS", "Guest ID"])
        for cell in template_sheet[1]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="D9EAF7")
        for item in templates:
            template_sheet.append([
                item.get("name", ""),
                item.get("ip_address", ""),
                item.get("power_state", ""),
                item.get("guest_full_name", ""),
                item.get("guest_id", ""),
            ])

    for sheet in wb.worksheets:
        for column_cells in sheet.columns:
            max_len = max(len(str(cell.value or "")) for cell in column_cells)
            sheet.column_dimensions[column_cells[0].column_letter].width = min(max(max_len + 2, 12), 72)

    wb.save(path)
    return str(path)


def create_findings_export(run, vcenter, findings, title: str = "选择性问题导出") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "问题清单"
    ws.append(["Lippi vCheck", title])
    ws["A1"].font = Font(size=16, bold=True)
    ws.append(["vCenter", vcenter.name])
    ws.append(["地址", vcenter.host])
    ws.append(["巡检编号", run.id])
    ws.append(["开始时间", _format_bj(run.started_at)])
    ws.append(["导出时间", datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")])
    ws.append(["问题数量", len(findings)])
    ws.append([])

    headers = ["级别", "状态", "责任人", "问题分类", "对象类型", "对象名称", "IP 地址", "问题信息", "处理建议"]
    ws.append(headers)
    header_row = ws.max_row
    for cell in ws[header_row]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9EAF7")

    for item in findings:
        ws.append([
            CN_SEVERITY_LABELS.get(item.severity, item.severity),
            CN_STATUS_LABELS.get(item.risk_status or "new", item.risk_status or "new"),
            item.owner or "",
            CN_CATEGORY_LABELS.get(item.category, item.category),
            CN_OBJECT_LABELS.get(item.object_type, item.object_type),
            item.object_name,
            getattr(item, "object_ip", "") or "",
            item.message,
            item.recommendation,
        ])

    for column_cells in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in column_cells)
        ws.column_dimensions[column_cells[0].column_letter].width = min(max(max_len + 2, 12), 72)

    stream = BytesIO()
    wb.save(stream)
    return stream.getvalue()


def create_risks_export(risks, title: str = "风险中心导出") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "风险中心"
    ws.append(["Lippi vCheck", title])
    ws["A1"].font = Font(size=16, bold=True)
    ws.append(["导出时间", datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")])
    ws.append(["风险数量", len(risks)])
    ws.append([])

    headers = ["级别", "状态", "vCenter ID", "对象类型", "对象名称", "IP 地址", "问题分类", "问题信息", "处理建议", "责任人", "备注", "首次发现", "最近发现", "次数"]
    ws.append(headers)
    header_row = ws.max_row
    for cell in ws[header_row]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9EAF7")

    for item in risks:
        ws.append([
            CN_SEVERITY_LABELS.get(item.severity, item.severity),
            CN_STATUS_LABELS.get(item.status, item.status),
            item.vcenter_id,
            CN_OBJECT_LABELS.get(item.object_type, item.object_type),
            item.object_name,
            item.object_ip or "",
            CN_CATEGORY_LABELS.get(item.category, item.category),
            item.message,
            item.recommendation,
            item.owner or "",
            item.note or "",
            _format_bj(item.first_seen_at),
            _format_bj(item.last_seen_at),
            item.occurrences or 1,
        ])

    for column_cells in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in column_cells)
        ws.column_dimensions[column_cells[0].column_letter].width = min(max(max_len + 2, 12), 72)

    stream = BytesIO()
    wb.save(stream)
    return stream.getvalue()


def _format_bj(value):
    if not value:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo("UTC"))
    return value.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
