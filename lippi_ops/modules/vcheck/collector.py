from datetime import datetime

try:
    from lippi_ops.ssl_compat import ensure_legacy_wrap_socket
except Exception:
    def ensure_legacy_wrap_socket():
        return False

ensure_legacy_wrap_socket()

from pyVim.connect import Disconnect, SmartConnect
from pyVmomi import vim
from lippi_ops.vmware_connection import build_smart_connect_kwargs


DEFAULT_RULES = {
    "datastore_critical_free_pct": 10,
    "datastore_high_free_pct": 20,
    "snapshot_max_days": 3,
    "powered_off_days": 30,
    "severity_datastore_critical_capacity": "critical",
    "severity_datastore_high_capacity": "high",
    "severity_snapshot_age": "high",
    "severity_vmtools": "medium",
    "severity_powered_off": "low",
    "severity_host_connection": "critical",
    "severity_host_maintenance": "medium",
    "severity_host_ntp": "medium",
    "severity_cluster_ha": "high",
    "severity_cluster_drs": "medium",
}


def collect_vcenter(host: str, username: str, password: str, verify_ssl: bool = False, rules: dict | None = None) -> dict:
    rules = {**DEFAULT_RULES, **(rules or {})}
    service_instance = None
    service_instance = SmartConnect(**build_smart_connect_kwargs(host, username, password, verify_ssl))
    try:
        content = service_instance.RetrieveContent()
        hosts = _walk(content, [vim.HostSystem])
        vms = _walk(content, [vim.VirtualMachine])
        datastores = _walk(content, [vim.Datastore])
        clusters = _walk(content, [vim.ClusterComputeResource])

        findings = []
        templates = []
        vm_inventory = []
        now = datetime.utcnow()

        for ds in datastores:
            summary = ds.summary
            capacity = int(summary.capacity or 0)
            free = int(summary.freeSpace or 0)
            free_pct = (free / capacity * 100) if capacity else 0
            used_pct = 100 - free_pct if capacity else 0
            if _rule_enabled(rules, "datastore_critical_free_pct", "severity_datastore_critical_capacity") and capacity and free_pct < float(rules["datastore_critical_free_pct"]):
                findings.append(_finding(_severity(rules, "severity_datastore_critical_capacity"), "capacity", "Datastore", summary.name, f"Datastore free space is {free_pct:.1f}% (used {used_pct:.1f}%).", "Expand capacity, migrate VMs, or clean invalid files immediately."))
            elif _rule_enabled(rules, "datastore_high_free_pct", "severity_datastore_high_capacity") and capacity and free_pct < float(rules["datastore_high_free_pct"]):
                findings.append(_finding(_severity(rules, "severity_datastore_high_capacity"), "capacity", "Datastore", summary.name, f"Datastore free space is {free_pct:.1f}% (used {used_pct:.1f}%).", "Plan capacity expansion or migration before it becomes critical."))

        for host_system in hosts:
            name = host_system.name
            runtime = host_system.runtime
            if _rule_enabled(rules, "severity_host_connection") and str(runtime.connectionState) != "connected":
                findings.append(_finding(_severity(rules, "severity_host_connection"), "host", "ESXi", name, f"Host connection state is {runtime.connectionState}.", "Check host management network, hostd/vpxa agents, and vCenter connectivity."))
            if _rule_enabled(rules, "severity_host_maintenance") and runtime.inMaintenanceMode:
                findings.append(_finding(_severity(rules, "severity_host_maintenance"), "host", "ESXi", name, "Host is in maintenance mode.", "Confirm this is planned maintenance and resources are sufficient."))
            date_time_info = getattr(getattr(host_system, "config", None), "dateTimeInfo", None)
            ntp = getattr(date_time_info, "ntpConfig", None)
            if _rule_enabled(rules, "severity_host_ntp") and (not ntp or not list(ntp.server or [])):
                findings.append(_finding(_severity(rules, "severity_host_ntp"), "baseline", "ESXi", name, "Host has no NTP server configured.", "Configure unified NTP to avoid log, certificate, and event timing issues."))

        for cluster in clusters:
            cfg = cluster.configuration
            das_enabled = bool(getattr(getattr(cfg, "dasConfig", None), "enabled", False))
            drs_enabled = bool(getattr(getattr(cfg, "drsConfig", None), "enabled", False))
            if _rule_enabled(rules, "severity_cluster_ha") and not das_enabled:
                findings.append(_finding(_severity(rules, "severity_cluster_ha"), "cluster", "Cluster", cluster.name, "Cluster HA is disabled.", "Confirm business continuity requirements and enable HA when needed."))
            if _rule_enabled(rules, "severity_cluster_drs") and not drs_enabled:
                findings.append(_finding(_severity(rules, "severity_cluster_drs"), "cluster", "Cluster", cluster.name, "Cluster DRS is disabled.", "Confirm resource balancing policy for this cluster."))

        snapshot_days = int(rules["snapshot_max_days"])
        for vm in vms:
            summary = vm.summary
            name = summary.config.name
            ip_address = _vm_ip(vm)
            if _is_template(vm, summary):
                templates.append(_template_info(vm, summary, ip_address))
                continue
            vm_inventory.append(_vm_inventory(vm, summary, ip_address))
            tools = str(summary.guest.toolsStatus)
            if _rule_enabled(rules, "severity_vmtools") and tools in ("toolsNotInstalled", "toolsNotRunning", "toolsOld", "guestToolsNotInstalled", "guestToolsNotRunning", "guestToolsNeedUpgrade"):
                findings.append(_finding(_severity(rules, "severity_vmtools"), "vmtools", "VM", name, f"VMware Tools status is {tools}.", "Install or upgrade VMware Tools and verify the service is running.", ip_address))
            if _rule_enabled(rules, "severity_powered_off") and str(summary.runtime.powerState) == "poweredOff":
                findings.append(_finding(_severity(rules, "severity_powered_off"), "inventory", "VM", name, "VM is powered off.", "Confirm whether this VM is long-term idle and can be reclaimed.", ip_address))
            if _rule_enabled(rules, "snapshot_max_days", "severity_snapshot_age") and vm.snapshot:
                for snap in _snapshots(vm.snapshot.rootSnapshotList):
                    age_days = (now - snap.createTime.replace(tzinfo=None)).days
                    if age_days > snapshot_days:
                        findings.append(_finding(_severity(rules, "severity_snapshot_age"), "snapshot", "VM", name, f"Snapshot {snap.name} has existed for {age_days} days.", "Confirm backup/change status and consolidate snapshots as soon as possible.", ip_address))

        return {
            "summary": {
                "hosts": len(hosts),
                "vms": len(vms),
                "datastores": len(datastores),
                "clusters": len(clusters),
                "templates": len(templates),
                "findings": len(findings),
            },
            "findings": findings,
            "templates": templates,
            "inventory": {"vms": vm_inventory},
        }
    finally:
        if service_instance:
            Disconnect(service_instance)


def test_vcenter_connection(host: str, username: str, password: str, verify_ssl: bool = False) -> dict:
    service_instance = None
    started = datetime.utcnow()
    service_instance = SmartConnect(**build_smart_connect_kwargs(host, username, password, verify_ssl))
    try:
        content = service_instance.RetrieveContent()
        about = getattr(content, "about", None)
        elapsed_ms = int((datetime.utcnow() - started).total_seconds() * 1000)
        return {
            "ok": True,
            "elapsed_ms": elapsed_ms,
            "name": str(getattr(about, "name", "") or ""),
            "version": str(getattr(about, "version", "") or ""),
            "build": str(getattr(about, "build", "") or ""),
        }
    finally:
        if service_instance:
            Disconnect(service_instance)


def _walk(container, vimtype):
    view = container.viewManager.CreateContainerView(container.rootFolder, vimtype, True)
    try:
        return list(view.view)
    finally:
        view.Destroy()


def _snapshots(nodes):
    for node in nodes:
        yield node
        yield from _snapshots(node.childSnapshotList)


def _vm_ip(vm):
    for value in (
        getattr(getattr(vm, "guest", None), "ipAddress", ""),
        getattr(getattr(getattr(vm, "summary", None), "guest", None), "ipAddress", ""),
    ):
        if value:
            return str(value)
    return ""


def _is_template(vm, summary):
    for value in (
        getattr(getattr(summary, "config", None), "template", None),
        getattr(getattr(vm, "config", None), "template", None),
    ):
        if value is not None:
            return bool(value)
    return False


def _template_info(vm, summary, ip_address=""):
    config = getattr(summary, "config", None)
    runtime = getattr(summary, "runtime", None)
    return {
        "name": getattr(config, "name", "") or getattr(vm, "name", ""),
        "ip_address": ip_address or "",
        "power_state": str(getattr(runtime, "powerState", "")),
        "guest_full_name": str(getattr(config, "guestFullName", "") or ""),
        "guest_id": str(getattr(config, "guestId", "") or ""),
    }


def _vm_inventory(vm, summary, ip_address=""):
    config = getattr(summary, "config", None)
    runtime = getattr(summary, "runtime", None)
    storage = getattr(summary, "storage", None)
    vm_config = getattr(vm, "config", None)
    hardware = getattr(vm_config, "hardware", None)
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
        "management_ip": ip_address or "",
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


def _vm_disks(vm):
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


def _finding(severity, category, object_type, object_name, message, recommendation, object_ip=""):
    return {
        "severity": severity,
        "category": category,
        "object_type": object_type,
        "object_name": object_name,
        "object_ip": object_ip or "",
        "message": message,
        "recommendation": recommendation,
    }


def _severity(rules, key):
    value = str(rules.get(key, DEFAULT_RULES.get(key, "medium")))
    return value if value in {"critical", "high", "medium", "low"} else "medium"


def _rule_enabled(rules, *keys):
    enabled = rules.get("_enabled", {})
    return all(bool(enabled.get(key, True)) for key in keys)
