from __future__ import annotations

import csv
import json
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from openpyxl import Workbook, load_workbook

from lippi_ops.assets import resolve_asset_path
from lippi_ops.auth import SESSION_COOKIE_NAME, verify_session_token
from lippi_ops.db import get_user, log_audit
from lippi_ops.request_utils import client_ip_from_request
from lippi_ops.integration import platform_display_role

from .db import (
    ASSET_TYPE_LABELS,
    bulk_delete_assets,
    bulk_update_assets,
    cost_report,
    current_year,
    delete_asset,
    delete_category,
    delete_categories,
    delete_cluster,
    delete_datastore,
    delete_vcenter,
    get_asset,
    get_vcenter,
    grouped_categories,
    import_asset_device_rows,
    import_asset_rows,
    import_maintenance_rows,
    import_vm_candidates,
    init_cmdb_db,
    list_asset_options,
    list_assets,
    list_categories,
    list_clusters,
    list_datastore_candidates,
    list_datastores,
    list_vcenters,
    list_vm_candidates,
    mark_missing_vm_candidates,
    preview_asset_device_rows,
    save_category,
    save_cluster,
    save_datastore,
    save_vcenter,
    save_vm_cost_shares,
    sync_vm_candidates,
    update_asset,
    update_vcenter_clusters,
    update_vcenter_error,
    upsert_asset,
    upsert_maintenance_cost,
)
from .vmware_inventory import collect_vm_inventory, test_vcenter_connection


STATIC_DIR = Path(__file__).resolve().parent / "static"
router = APIRouter()
api_router = APIRouter(prefix="/api")


@api_router.get("/auth/me")
async def me(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return {**user, "display_role": platform_display_role(user.get("role", ""))}


@api_router.get("/summary")
async def summary(request: Request, year: int | None = None):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    selected_year = year or current_year()
    report = cost_report(selected_year)
    return {
        "year": selected_year,
        "counts": report["counts"],
        "labels": ASSET_TYPE_LABELS,
        "totals": report["totals"],
    }


@api_router.get("/options")
async def options(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    storages = list_asset_options("storage")
    hosts = list_asset_options("host")
    categories = grouped_categories()
    return {
        "asset_types": [{"key": key, "label": label} for key, label in ASSET_TYPE_LABELS.items()],
        "categories": categories,
        "departments": categories.get("departments", []),
        "clusters": list_clusters(),
        "storages": storages,
        "hosts": hosts,
        "datastores": list_datastores(),
        "datastore_candidates": list_datastore_candidates(),
        "current_year": current_year(),
    }


@api_router.get("/categories")
async def categories(request: Request, category_type: str = ""):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        return {"categories": grouped_categories() if not category_type else {category_type: list_categories(category_type)}}
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@api_router.post("/categories")
async def create_or_update_category(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        item = save_category(payload)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "保存CMDB分类", "资产运营中心", item["category_type_label"], item["name"], client_ip(request))
    return {"success": True, "category": item}


@api_router.delete("/categories/{category_id}")
async def delete_category_endpoint(category_id: int, request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        delete_category(category_id)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "删除CMDB分类", "资产运营中心", str(category_id), "", client_ip(request))
    return {"success": True}


@api_router.post("/categories/bulk-delete")
async def bulk_delete_categories_endpoint(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        deleted = delete_categories(payload.get("ids") or [])
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "批量删除CMDB分类", "资产运营中心", str(deleted), "", client_ip(request))
    return {"success": True, "deleted": deleted}


@api_router.get("/clusters")
async def clusters(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return {"clusters": list_clusters()}


@api_router.post("/clusters")
async def create_or_update_cluster(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        item = save_cluster(payload)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "保存CMDB集群", "资产运营中心", item["name"], "", client_ip(request))
    return {"success": True, "cluster": item}


@api_router.delete("/clusters/{cluster_id}")
async def delete_cluster_endpoint(cluster_id: int, request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        delete_cluster(cluster_id)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    log_audit(user["username"], user["role"], "删除CMDB集群", "资产运营中心", str(cluster_id), "", client_ip(request))
    return {"success": True}


@api_router.get("/datastores")
async def datastores(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return {"datastores": list_datastores()}


@api_router.post("/datastores")
async def create_or_update_datastore(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        item = save_datastore(payload)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    saved_items = item.get("items") if isinstance(item, dict) else None
    target_name = f"{len(saved_items)} 个Datastore" if saved_items else item["name"]
    log_audit(user["username"], user["role"], "保存Datastore映射", "资产运营中心", target_name, "", client_ip(request))
    return {"success": True, "datastore": item, "datastores": saved_items or [item]}


@api_router.delete("/datastores/{datastore_id}")
async def delete_datastore_endpoint(datastore_id: int, request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        delete_datastore(datastore_id)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    log_audit(user["username"], user["role"], "删除Datastore映射", "资产运营中心", str(datastore_id), "", client_ip(request))
    return {"success": True}


@api_router.get("/assets")
async def assets(request: Request, asset_type: str = "", q: str = "", year: int | None = None, include_vms: bool = True):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        rows = list_assets(asset_type=asset_type, q=q, year=year or current_year(), include_vms=include_vms)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"assets": rows}


@api_router.post("/assets")
async def create_asset_endpoint(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        item, created = upsert_asset(payload)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    action = "新建CMDB资产" if created else "更新重复CMDB资产"
    log_audit(user["username"], user["role"], action, "资产运营中心", item["name"], item["asset_type_label"], client_ip(request))
    return JSONResponse({"success": True, "asset": item, "created": created}, status_code=201 if created else 200)


@api_router.get("/assets/{asset_id}")
async def get_asset_endpoint(asset_id: int, request: Request, year: int | None = None):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        item = get_asset(asset_id, year=year or current_year())
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    return {"asset": item}


@api_router.patch("/assets/{asset_id}")
async def update_asset_endpoint(asset_id: int, request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        item = update_asset(asset_id, payload)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "更新CMDB资产", "资产运营中心", item["name"], item["asset_type_label"], client_ip(request))
    return {"success": True, "asset": item}


@api_router.patch("/assets/{asset_id}/cost-shares")
async def update_vm_cost_shares_endpoint(asset_id: int, request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        item = save_vm_cost_shares(asset_id, payload.get("cost_shares") or [])
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "更新VM成本分摊", "资产运营中心", str(asset_id), str(item.get("cost_shares", [])), client_ip(request))
    return {"success": True, **item}


@api_router.post("/assets/bulk-update")
async def bulk_update_assets_endpoint(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        result = bulk_update_assets(payload.get("ids") or [], payload.get("fields") or {}, year=payload.get("year") or current_year())
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "批量更新CMDB资产", "资产运营中心", str(result.get("updated", 0)), "", client_ip(request))
    return {"success": True, **result}


@api_router.post("/assets/bulk-delete")
async def bulk_delete_assets_endpoint(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        result = bulk_delete_assets(payload.get("ids") or [])
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "批量删除CMDB资产", "资产运营中心", str(result.get("deleted", 0)), "", client_ip(request))
    return {"success": True, **result}


@api_router.delete("/assets/{asset_id}")
async def delete_asset_endpoint(asset_id: int, request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        asset = next((item for item in list_assets() if item["id"] == asset_id), None)
        delete_asset(asset_id)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    log_audit(user["username"], user["role"], "删除CMDB资产", "资产运营中心", str(asset_id), asset["name"] if asset else "", client_ip(request))
    return {"success": True}


@api_router.post("/maintenance")
async def save_maintenance(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        item = upsert_maintenance_cost(
            int(payload.get("asset_id")),
            int(payload.get("year") or current_year()),
            float(payload.get("annual_cost") or 0),
            vendor=str(payload.get("vendor") or ""),
            start_date=str(payload.get("start_date") or ""),
            end_date=str(payload.get("end_date") or ""),
            note=str(payload.get("note") or ""),
        )
    except (LookupError, ValueError, TypeError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "导入CMDB维保费用", "资产运营中心", str(item["asset_id"]), f"year={item['year']}", client_ip(request))
    return {"success": True, "maintenance": item}


@api_router.get("/cost-report")
async def cost_report_endpoint(request: Request, year: int | None = None):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return cost_report(year or current_year())


@api_router.post("/assets/import")
async def import_assets_endpoint(request: Request, file: UploadFile = File(...)):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        rows = await rows_from_upload(file)
        result = import_asset_rows(rows)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "导入CMDB资产", "资产运营中心", file.filename or "", str(result), client_ip(request))
    return {"success": True, **result}


@api_router.post("/asset-devices/preview")
async def preview_asset_devices_endpoint(request: Request, file: UploadFile = File(...), year: int | None = Form(None)):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        rows = await rows_from_upload(file)
        result = preview_asset_device_rows(rows, year=year or current_year())
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"success": True, **result}


@api_router.post("/asset-devices/import")
async def import_asset_devices_endpoint(
    request: Request,
    file: UploadFile = File(...),
    selected_serials: str = Form("[]"),
    year: int | None = Form(None),
):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        rows = await rows_from_upload(file)
        try:
            selected = json.loads(selected_serials or "[]")
        except json.JSONDecodeError:
            selected = []
        result = import_asset_device_rows(rows, selected_serials=selected, year=year or current_year())
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "导入CMDB资产设备", "资产运营中心", file.filename or "", str(result), client_ip(request))
    return {"success": True, **result}


@api_router.post("/maintenance/import")
async def import_maintenance_endpoint(request: Request, file: UploadFile = File(...)):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        rows = await rows_from_upload(file)
        result = import_maintenance_rows(rows)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "导入CMDB年度维保", "资产运营中心", file.filename or "", str(result), client_ip(request))
    return {"success": True, **result}


@api_router.get("/export/assets")
async def export_assets(request: Request, year: int | None = None, ids: str = "", asset_type: str = "", q: str = "", include_vms: bool = True):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    selected_year = year or current_year()
    assets = list_assets(asset_type=asset_type, q=q, year=selected_year, include_vms=include_vms)
    selected_ids = {int(item) for item in ids.split(",") if item.strip().isdigit()}
    if selected_ids:
        assets = [item for item in assets if int(item["id"]) in selected_ids]
    wb = Workbook()
    ws = wb.active
    if asset_type == "vm":
        ws.title = "vms"
        cost_by_id = {int(row["id"]): row for row in cost_report(selected_year).get("assets", [])}
        ws.append(["虚拟机", "IP", "vCenter", "集群", "Datastore", "vCPU", "内存GB", "磁盘GB", "维保价格", "部门", "业务系统"])
        for item in assets:
            cost_row = cost_by_id.get(int(item["id"]), {})
            ws.append(
                [
                    item["name"],
                    item["management_ip"],
                    item["vcenter_name"],
                    item["cluster_name"],
                    item["datastore_name"],
                    item["vcpu"],
                    item["memory_gb"],
                    item["disk_gb"],
                    cost_row.get("total_cost", 0),
                    item["department"],
                    item["business_system"],
                ]
            )
        return workbook_response(wb, f"lippi-cmdb-vms-{selected_year}.xlsx")
    ws.title = "assets"
    ws.append(["分组", "名称", "所属部门", "型号", "设备SN号", "管理IP", "位置", "所属集群", "年维保费用"])
    for item in assets:
        ws.append(
            [
                item["asset_type_label"],
                item["name"],
                item["department"],
                item["model"],
                item["serial_number"],
                item["management_ip"],
                item["location"],
                item["cluster_name"],
                item.get("annual_maintenance_cost", 0),
            ]
        )
    return workbook_response(wb, f"lippi-cmdb-assets-{selected_year}.xlsx")


@api_router.get("/export/cost-report")
async def export_cost_report(request: Request, year: int | None = None):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    report = cost_report(year or current_year())
    wb = Workbook()
    ws = wb.active
    ws.title = "department-cost"
    ws.append(["部门", "物理机", "宿主机", "专用存储", "虚拟机", "存储", "合计"])
    for row in report["departments"]:
        ws.append([row["department"], row["physical_cost"], row["host_cost"], row["dedicated_storage_cost"], row["vm_cost"], row["storage_cost"], row["total_cost"]])
    totals = report.get("department_totals") or {}
    ws.append(["合计", totals.get("physical_cost", 0), totals.get("host_cost", 0), totals.get("dedicated_storage_cost", 0), totals.get("vm_cost", 0), totals.get("storage_cost", 0), totals.get("total_cost", 0)])
    asset_ws = wb.create_sheet("asset-cost")
    asset_ws.append(["资产", "分组", "部门", "直接费用", "CPU费用", "内存费用", "vSAN费用", "专业存储费用", "计算费用", "存储费用", "合计", "VM成本分摊"])
    for row in report["assets"]:
        shares = "; ".join(f"{item.get('department', '')} {item.get('ratio_percent', 0)}%" for item in row.get("cost_shares", []))
        asset_ws.append([row["name"], row["asset_type_label"], row["department"], row["direct_cost"], row.get("cpu_cost", 0), row.get("memory_cost", 0), row.get("vsan_cost", 0), row.get("external_storage_cost", 0), row["compute_cost"], row["storage_cost"], row["total_cost"], shares])
    pending_ws = wb.create_sheet("pending-cost")
    pending_ws.append(["来源类型", "来源", "费用类型", "金额", "原因", "建议处理"])
    for row in report.get("unallocated_items", []):
        pending_ws.append([row.get("source_type", ""), row.get("source_name", ""), row.get("cost_type", ""), row.get("amount", 0), row.get("reason", ""), row.get("action", "")])
    return workbook_response(wb, f"lippi-cmdb-cost-{report['year']}.xlsx")


@api_router.get("/templates/assets")
async def asset_template(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    wb = Workbook()
    ws = wb.active
    ws.title = "assets"
    ws.append(["分组", "资产名称", "所属部门", "型号", "设备SN号", "管理IP", "位置", "所属集群"])
    ws.append(["宿主机", "ESXi-01", "IT部", "Dell R740", "SN001", "10.0.0.11", "机房A", "Cluster-A"])
    ws.append(["存储", "Storage-01", "IT部", "Dell Storage", "SN-STO-001", "10.0.0.21", "机房A", ""])
    return workbook_response(wb, "lippi-cmdb-assets-template.xlsx")


@api_router.get("/templates/maintenance")
async def maintenance_template(request: Request, year: int | None = None):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    selected_year = year or current_year()
    assets = list_assets(year=selected_year, include_vms=False)
    wb = Workbook()
    ws = wb.active
    ws.title = "maintenance"
    ws.append(["分组", "资产名称", "所属部门", "型号", "设备SN号", "管理IP", "位置", "所属集群", "年份", "年维保费用", "维保供应商", "维保开始", "维保结束", "备注"])
    for item in assets:
        if not item.get("serial_number"):
            continue
        ws.append(
            [
                item["asset_type_label"],
                item["name"],
                item["department"],
                item["model"],
                item["serial_number"],
                item["management_ip"],
                item["location"],
                item["cluster_name"],
                selected_year,
                item.get("annual_maintenance_cost", 0),
                item.get("maintenance_vendor", ""),
                item.get("maintenance_start", ""),
                item.get("maintenance_end", ""),
                item.get("maintenance_note", ""),
            ]
        )
    return workbook_response(wb, f"lippi-cmdb-maintenance-{selected_year}.xlsx")


@api_router.get("/vcenters")
async def cmdb_vcenters(request: Request):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    return {"vcenters": list_vcenters()}


@api_router.post("/vcenters")
async def create_or_update_cmdb_vcenter(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        item = save_vcenter(payload)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "保存CMDB vCenter", "资产运营中心", item["name"], item["host"], client_ip(request))
    return {"success": True, "vcenter": item}


@api_router.delete("/vcenters/{vcenter_id}")
async def delete_cmdb_vcenter(vcenter_id: int, request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        delete_vcenter(vcenter_id)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    log_audit(user["username"], user["role"], "删除CMDB vCenter", "资产运营中心", str(vcenter_id), "", client_ip(request))
    return {"success": True}


@api_router.post("/vcenters/test")
async def test_cmdb_vcenter_payload(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        result = test_vcenter_connection(
            host=str(payload.get("host") or ""),
            username=str(payload.get("username") or ""),
            password=str(payload.get("password") or ""),
            verify_ssl=bool(payload.get("verify_ssl")),
        )
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "测试CMDB vCenter", "资产运营中心", str(payload.get("host") or ""), "", client_ip(request))
    return result


@api_router.post("/vcenters/{vcenter_id}/test")
async def test_saved_cmdb_vcenter(vcenter_id: int, request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        vcenter = get_vcenter(vcenter_id, include_secret=True)
        result = test_vcenter_connection(vcenter["host"], vcenter["username"], vcenter["password"], vcenter["verify_ssl"])
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    log_audit(user["username"], user["role"], "测试CMDB vCenter", "资产运营中心", vcenter["name"], vcenter["host"], client_ip(request))
    return result


@api_router.get("/vm-candidates")
async def cmdb_vm_candidates(request: Request, q: str = "", imported: str = ""):
    user = require_user(request)
    if isinstance(user, JSONResponse):
        return user
    try:
        return {"vms": list_vm_candidates(q=q, imported=imported)}
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@api_router.post("/vm-candidates/discover")
async def discover_cmdb_vm_candidates(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    requested_ids = [int(item) for item in payload.get("vcenter_ids") or [] if int(item or 0) > 0]
    vcenters = list_vcenters(include_secret=True)
    if requested_ids:
        wanted = set(requested_ids)
        vcenters = [item for item in vcenters if int(item["id"]) in wanted]
    if not vcenters:
        return JSONResponse({"error": "请选择要检查的 vCenter"}, status_code=400)
    rows: list[dict[str, Any]] = []
    errors = []
    successful_vcenter_ids: list[int] = []
    seen_source_refs: list[str] = []
    for vcenter in vcenters:
        try:
            collected = collect_vm_inventory(vcenter["host"], vcenter["username"], vcenter["password"], vcenter["verify_ssl"], cluster_names=[])
            update_vcenter_clusters(vcenter["id"], collected.get("clusters") or [])
            successful_vcenter_ids.append(int(vcenter["id"]))
            for item in collected.get("vms") or []:
                instance_uuid = str(item.get("instance_uuid") or item.get("bios_uuid") or item.get("vm_name") or "").strip()
                source_ref = f"cmdb-vcenter:{vcenter['id']}:{instance_uuid}"
                seen_source_refs.append(source_ref)
                rows.append(
                    {
                        **item,
                        "vcenter_id": vcenter["id"],
                        "vcenter_name": vcenter["name"],
                        "vcenter_host": vcenter["host"],
                        "source_ref": source_ref,
                        "last_seen_at": "",
                    }
                )
        except Exception as exc:
            update_vcenter_error(vcenter["id"], str(exc))
            errors.append({"vcenter": vcenter["name"], "error": str(exc)})
    result = sync_vm_candidates(rows) if rows else {"synced": 0, "skipped": []}
    result["missing"] = mark_missing_vm_candidates(successful_vcenter_ids, seen_source_refs) if successful_vcenter_ids else 0
    candidates = list_vm_candidates(q="")
    if requested_ids:
        wanted = set(requested_ids)
        candidates = [item for item in candidates if int(item.get("vcenter_id") or 0) in wanted]
    log_audit(user["username"], user["role"], "检查CMDB vCenter虚拟机", "资产运营中心", str(len(vcenters)), str(result), client_ip(request))
    return {"success": True, **result, "discovered": len(rows), "vms": candidates, "errors": errors}


@api_router.post("/vm-candidates/import")
async def import_cmdb_vm_candidates(request: Request):
    user = require_admin(request)
    if isinstance(user, JSONResponse):
        return user
    payload = await request.json()
    try:
        result = import_vm_candidates(payload.get("ids") or [])
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)
    log_audit(user["username"], user["role"], "导入CMDB虚拟机清单", "资产运营中心", "vCenter", str(result), client_ip(request))
    return {"success": True, **result}


router.include_router(api_router)


@router.api_route("", methods=["GET"])
async def cmdb_root_redirect():
    return RedirectResponse(url="/cmdb/", status_code=307)


@router.get("/")
async def cmdb_index():
    init_cmdb_db()
    return FileResponse(STATIC_DIR / "index.html")


@router.get("/{asset_path:path}")
async def cmdb_static(asset_path: str):
    if asset_path.startswith("api/"):
        return JSONResponse({"error": "not found"}, status_code=404)
    path = resolve_asset_path(asset_path or "index.html", STATIC_DIR)
    if path and path.is_file():
        return FileResponse(path)
    return FileResponse(STATIC_DIR / "index.html")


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


async def rows_from_upload(file: UploadFile) -> list[dict[str, Any]]:
    data = await file.read()
    filename = (file.filename or "").lower()
    if filename.endswith(".xlsx"):
        workbook = load_workbook(BytesIO(data), data_only=True)
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [str(value or "").strip() for value in rows[0]]
        return [
            {headers[index]: cell for index, cell in enumerate(row) if index < len(headers) and headers[index]}
            for row in rows[1:]
            if any(cell not in (None, "") for cell in row)
        ]
    text_data = decode_text(data)
    reader = csv.DictReader(StringIO(text_data))
    return [dict(row) for row in reader]


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def workbook_response(workbook: Workbook, filename: str) -> StreamingResponse:
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )
