# Lippi Ops 3.1.3

Lippi Ops 是统一运维平台入口。本版本把 Lippi Pulse、Lippi vCheck、Lippi CMDB 和 Lippi IAM 接入为核心模块，并提供统一登录、统一首页、统一模块导航、统一备份和平台版本。

## 模块

- Lippi Pulse：设备监控、ICMP/iDRAC/SNMP Trap、告警中心、维护窗口和可用性报表。
- Lippi vCheck：vCenter 巡检、风险中心、巡检报告、策略配置和通知推送。
- Lippi CMDB：物理机、宿主机、存储、虚拟机和 NAS 资产台账，按集群、vSAN、专业存储和部门分摊年度维保费用。
- Lippi IAM：通过 LDAP/LDAPS 只读同步 AD 账号与组信息，汇总账号台账、高权限清单、风险账号和同步日志。

## 默认账号

```text
admin / admin123
```

首次登录后请立即修改默认密码。For public deployments, you must change the default password after first login.

## 一键离线部署

在一台新的 Ubuntu 24.04 服务器上解压发布包，然后执行：

```bash
sudo bash install.sh
```

安装脚本会：

- 配置 Ubuntu 24.04 阿里云 apt 源：`https://mirrors.aliyun.com/ubuntu/`
- 检查系统依赖，已安装的 apt 包会跳过，不重复安装
- 检查并安装 PostgreSQL，已安装时会直接复用
- 全新部署时询问 PostgreSQL 数据库用户名和密码，并创建 `lippi_ops_core`、`lippi_ops_pulse`、`lippi_ops_vcheck`、`lippi_ops_cmdb`、`lippi_ops_iam` 五个 database
- 检查 Python 虚拟环境，已存在且可用时会跳过创建；如果旧虚拟环境不能加载 PostgreSQL 驱动，会自动重建
- 检查包内 `deploy/offline_packages`，Python wheel 版本已满足时会跳过离线安装
- 检测已有数据库配置，升级覆盖应用文件前会自动创建一次 `pre-install` 备份；如果备份失败会停止安装，不覆盖当前应用文件
- 已有 PostgreSQL 环境会保留原数据库连接，避免升级安装时误覆盖历史数据；如果检测到非 PostgreSQL 旧数据库配置，安装脚本会在覆盖应用文件前停止并提示先备份处理
- 创建 `/opt/lippi-ops`、`/etc/lippi-ops`、`/var/lib/lippi-ops`
- 创建并启动 `lippi-ops.service` 和数据库备份定时器

安装完成后访问：

```text
http://服务器IP:8080
```

如需指定端口：

```bash
sudo LIPPI_OPS_PORT=18080 bash install.sh
```

如需非交互安装 PostgreSQL，可提前传入：

```bash
sudo LIPPI_POSTGRES_USER=lippi LIPPI_POSTGRES_PASSWORD='your-password' bash install.sh
```

## 本地开发启动

```bash
pip install -r requirements.txt
uvicorn lippi_ops.main:app --host 0.0.0.0 --port 8080
```

访问：

```text
http://服务器IP:8080
```

## 数据库备份与恢复

安装后会自动备份数据库，默认保留 30 天：

```text
/var/backups/lippi-ops
```

手动备份：

```bash
sudo bash /opt/lippi-ops/tools/backup.sh --reason manual
```

查看备份：

```bash
sudo bash /opt/lippi-ops/tools/list-backups.sh
```

恢复备份：

```bash
sudo bash /opt/lippi-ops/tools/restore.sh /var/backups/lippi-ops/<backup-file>.tar.gz --yes
```

备份包包含 Lippi Ops、Lippi Pulse、Lippi vCheck、Lippi CMDB、Lippi IAM 五套 PostgreSQL 数据库数据，会使用 `pg_dump` 生成备份，并包含 `/etc/lippi-ops/lippi-ops.env`。恢复时会停止服务、替换数据库和配置、修正权限，然后重新启动服务。

## 访问路径

- `/`：Lippi Ops 模块中心
- `/pulse/`：Lippi Pulse
- `/vcheck/`：Lippi vCheck
- `/cmdb/`：Lippi CMDB
- `/iam/`：Lippi IAM
- `/api/core/...`：Lippi Ops 平台 API
- `/pulse/api/...`：Lippi Pulse API
- `/vcheck/api/...`：Lippi vCheck API
- `/cmdb/api/...`：Lippi CMDB API
- `/iam/api/...`：Lippi IAM API

## 版本规则

平台版本从 `1.0.0` 开始。修订位到 9 后进位，例如 `1.0.9 -> 1.1.0`；`1.9.9` 之后变为 `2.0.0`。
