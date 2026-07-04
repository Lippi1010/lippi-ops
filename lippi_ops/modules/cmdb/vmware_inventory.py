from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

try:
    from lippi_ops.ssl_compat import ensure_legacy_wrap_socket
except Exception:
    def ensure_legacy_wrap_socket():
        return False


ensure_legacy_wrap_socket()
from lippi_ops.vmware_connection import build_smart_connect_kwargs


def test_vcenter_connection(host: str, username: str, password: str, verify_ssl: bool = False) -> dict:
    disconnect, smart_connect, _vim = _vmware_modules()
    service_instance = None
    started = datetime.now(timezone.utc)
    service_instance = smart_connect(**build_smart_connect_kwargs(host, username, password, verify_ssl))
    try:
        content = service_instance.RetrieveContent()
        about = getattr(content, "about", None)
        elapsed_ms = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
        return {
            "ok": True,
            "elapsed_ms": elapsed_ms,
            "name": str(getattr(about, "name", "") or ""),
            "version": str(getattr(about, "version", "") or ""),
            "build": str(getattr(about, "build", "") or ""),
        }
    finally:
        if service_instance:
            disconnect(service_instance)


def collect_vm_inventory(
    host: str,
    username: str,
    password: str,
    verify_ssl: bool = False,
    cluster_names: Iterable[str] | None = None,
) -> dict:
    disconnect, smart_connect, vim = _vmware_modules()
    service_instance = None
    wanted_clusters = {str(item).strip() for item in (cluster_names or []) if str(item).strip()}
    service_instance = smart_connect(**build_smart_connect_kwargs(host, username, password, verify_ssl))
    try:
        content = service_instance.RetrieveContent()
        clusters = _walk(content, [vim.ClusterComputeResource])
        vms = _walk(content, [vim.VirtualMachine])
        cluster_list = sorted({str(getattr(cluster, "name", "") or "") for cluster in clusters if getattr(cluster, "name", "")})
        inventory = []
        for vm in vms:
            summary = vm.summary
            if _is_template(vm, summary):
                continue
            item = _vm_inventory(vm, summary)
            if wanted_clusters and item["cluster_name"] not in wanted_clusters:
                continue
            inventory.append(item)
        return {
            "clusters": cluster_list,
            "vms": inventory,
        }
    finally:
        if service_instance:
            disconnect(service_instance)


def _vmware_modules():
    from pyVim.connect import Disconnect, SmartConnect
    from pyVmomi import vim

    return Disconnect, SmartConnect, vim


def _walk(container, vimtype):
    view = container.viewManager.CreateContainerView(container.rootFolder, vimtype, True)
    try:
        return list(view.view)
    finally:
        view.Destroy()


def _is_template(vm, summary) -> bool:
    for value in (
        getattr(getattr(summary, "config", None), "template", None),
        getattr(getattr(vm, "config", None), "template", None),
    ):
        if value is not None:
            return bool(value)
    return False


def _vm_ip(vm) -> str:
    for value in (
        getattr(getattr(vm, "guest", None), "ipAddress", ""),
        getattr(getattr(getattr(vm, "summary", None), "guest", None), "ipAddress", ""),
    ):
        if value:
            return str(value)
    return ""


def _vm_inventory(vm, summary) -> dict:
    config = getattr(summary, "config", None)
    runtime = getattr(summary, "runtime", None)
    storage = getattr(summary, "storage", None)
    vm_config = getattr(vm, "config", None)
    host = getattr(runtime, "host", None)
    cluster = getattr(host, "parent", None)
    datastores = []
    for datastore in list(getattr(vm, "datastore", []) or []):
        name = str(getattr(datastore, "name", "") or "")
        if name:
            datastores.append(name)
    disks = _vm_disks(vm)
    disk_gb = sum(item["capacity_gb"] for item in disks)
    if disk_gb <= 0:
        committed = float(getattr(storage, "committed", 0) or 0)
        uncommitted = float(getattr(storage, "uncommitted", 0) or 0)
        disk_gb = round((committed + uncommitted) / 1024 / 1024 / 1024, 2)
    return {
        "vm_name": getattr(config, "name", "") or getattr(vm, "name", ""),
        "instance_uuid": str(getattr(config, "instanceUuid", "") or getattr(vm_config, "instanceUuid", "") or ""),
        "bios_uuid": str(getattr(config, "uuid", "") or getattr(vm_config, "uuid", "") or ""),
        "management_ip": _vm_ip(vm),
        "power_state": str(getattr(runtime, "powerState", "") or ""),
        "guest_os": str(getattr(config, "guestFullName", "") or ""),
        "guest_id": str(getattr(config, "guestId", "") or ""),
        "vcpu": int(getattr(config, "numCpu", 0) or 0),
        "memory_gb": round(float(getattr(config, "memorySizeMB", 0) or 0) / 1024, 2),
        "disk_gb": round(disk_gb, 2),
        "host_name": str(getattr(host, "name", "") or ""),
        "cluster_name": str(getattr(cluster, "name", "") or ""),
        "datastore_name": datastores[0] if datastores else "",
        "datastore_names": datastores,
        "disks": disks,
    }


def _vm_disks(vm) -> list[dict]:
    disks = []
    devices = getattr(getattr(getattr(vm, "config", None), "hardware", None), "device", []) or []
    for index, device in enumerate(devices, start=1):
        capacity_kb = getattr(device, "capacityInKB", None)
        if capacity_kb is None:
            continue
        label = str(getattr(getattr(device, "deviceInfo", None), "label", "") or f"Disk {index}")
        backing = getattr(device, "backing", None)
        datastore = getattr(backing, "datastore", None)
        datastore_name = str(getattr(datastore, "name", "") or "")
        disks.append(
            {
                "label": label,
                "capacity_gb": round(float(capacity_kb or 0) / 1024 / 1024, 2),
                "backend_type": "vsan" if "vsan" in datastore_name.lower() else "storage",
                "datastore_name": datastore_name,
            }
        )
    return disks
