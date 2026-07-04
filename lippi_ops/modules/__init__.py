from __future__ import annotations

from lippi_ops import __version__


def get_modules() -> list[dict[str, str]]:
    return [
        {
            "key": "pulse",
            "name": "Lippi Pulse",
            "subtitle": "设备监控与告警运营",
            "summary": "设备监控告警",
            "description": "ICMP、iDRAC、SNMP Trap、告警处理、维护窗口和设备可用性报表。",
            "url": "/pulse/",
            "path": "/pulse/",
            "accent": "teal",
            "status": "online",
            "module_version": __version__,
        },
        {
            "key": "vcheck",
            "name": "Lippi vCheck",
            "subtitle": "VMware 巡检与风险闭环",
            "summary": "虚拟化巡检",
            "description": "多 vCenter 巡检、风险中心、策略配置、报告下载和通知推送。",
            "url": "/vcheck/",
            "path": "/vcheck/",
            "accent": "blue",
            "status": "online",
            "module_version": __version__,
        },
        {
            "key": "cmdb",
            "name": "Lippi CMDB",
            "subtitle": "资产台账、资源关系与维保分摊",
            "summary": "资产成本分账",
            "description": "统一管理物理机、宿主机、存储、虚拟机和 NAS，支持 Pulse/vCheck 导入、批量配置和年度维保成本分摊。",
            "url": "/cmdb/",
            "path": "/cmdb/",
            "accent": "green",
            "status": "online",
            "module_version": __version__,
        },
        {
            "key": "iam",
            "name": "Lippi IAM",
            "subtitle": "AD 域账号只读审计",
            "summary": "AD 账号风险汇总",
            "description": "通过 LDAP/LDAPS 只读同步 AD 账号与组信息，汇总账号台账、高权限清单、风险账号和同步日志。",
            "url": "/iam/",
            "path": "/iam/",
            "accent": "amber",
            "status": "online",
            "module_version": __version__,
        },
    ]


def platform_version() -> str:
    return __version__
