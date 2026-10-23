# 资产台账接口与数据库操作手册

版本：2026-10-23

适用对象：前端开发人员、CMDB/资产平台开发人员、数据库管理员、运维人员

本文用于将资产台账交接给其他开发团队，涵盖 HTTP 接口、PostgreSQL 直连、字段和表、权限、并发版本、审计、错误处理、异步同步和运维操作。HTTP 和直连写入共享同一套数据库触发器及字段级历史。

---

## 1. 系统边界

正式资产台账是审核材料中的固定清单经过解析和校验后，写入 PostgreSQL `asset` Schema 的数据。它不是原始 ZIP、Excel 或 `workbook_extractions` 解析快照。外部应用读取当前资产应使用本手册中的 HTTP API 或正式台账表，不要直接依赖内部审核快照。

台账按 `system_id + review_domain + table_code` 隔离。同一系统可以有多个域，不同域的同名主机、接口和中间件不会互相覆盖。

| 域值 | 含义 | 模板 |
|---|---|---|
| `B` | B 域应用系统 | BM |
| `M` | M 域应用系统 | BM |
| `S` | S 域应用系统 | S |
| `S-OS` | S 域 OS 纳管 | OS |

正式台账只支持 PostgreSQL；SQLite 仍用于旧审核和测试。审核结束后由后台 worker 异步同步台账，台账同步失败不改变审核结论。固定模板字段有明确数据库列，不会根据未知 Sheet 自动建表。OS 账号密码、口令、Token、密钥等敏感字段不进入正式台账、API 响应或修改历史。

---

## 2. 部署和初始化

推荐 PostgreSQL 15。资产台账迁移版本是 `20261023_01`。停服并备份数据库后，在项目根目录运行：

```powershell
.\localinstall\runtime\python\python.exe -B -X utf8 .\backend\scripts\manage_database.py upgrade
.\localinstall\runtime\python\python.exe -B -X utf8 .\backend\scripts\manage_database.py check
```

应用不会在启动时自动修改数据库。若未迁移，台账接口返回 `503 ASSET_LEDGER_SCHEMA_NOT_READY`。

审核保存时创建同步任务，独立 `asset-ledger` worker 负责处理。查看状态：

```http
GET /api/asset-ledger/sync-status/{system_id}/{review_domain}
```

历史回填默认只读预检：

```powershell
.\localinstall\runtime\python\python.exe -B -X utf8 .\backend\scripts\backfill_asset_ledger.py
```

检查结果并备份后才使用 `--apply`：

```powershell
.\localinstall\runtime\python\python.exe -B -X utf8 .\backend\scripts\backfill_asset_ledger.py --system-id 12 --domain B --apply
```

回填可用 `--system-id`、`--domain B|M|S|S-OS`、`--run-id` 缩小范围。回填创建异步任务，不修改原始审核快照。

---

## 3. 清单目录

接口调用方应以 `GET /api/asset-ledger/table-catalog?domain=B` 的注册表结果作为机器可读字段目录。正式字段全部是固定列；模板增加正式字段时，必须更新注册表、PostgreSQL migration、接口文档和测试。

### 3.1 B/M/S 应用系统清单

| table_code | 中文名 / Sheet |
|---|---|
| `system_profile` | 系统基本资料 / 系统信息 |
| `system_operations` | 运维层级资料 / 系统信息 |
| `asset_overview` | 设备清单总览 / 设备清单总览 |
| `physical_host` | 物理主机清单 / 物理主机清单 |
| `cloud_host` | 云主机清单 / 云主机清单 |
| `database_server` | 数据库及特殊服务器 / 数据库及特殊服务器 |
| `filesystem_plan` | 文件系统规划 / 文件系统规划 |
| `user_plan` | 用户规划 / 用户规划 |
| `middleware` | 中间件清单 / 中间件清单 |
| `network_mapping` | 网络映射关系 / 网络映射关系 |
| `database_source` | 数据库源清单 / 数据库源清单 |
| `interface` | 接口信息 / 接口信息 |
| `k8s_service` | 容器 K8S 资产清单 / 容器K8S资产清单 |

K8S 清单可选。缺少 K8S 文件时状态为 `absent`，不会生成空记录或清理已有正式数据。

### 3.2 S-OS 清单

| table_code | 中文名 / Sheet |
|---|---|
| `os_device` | 交维设备清单 / 交维设备清单 |
| `os_host_account` | 主机账号清单 / 主机账号清单 |
| `filesystem_plan` | 文件系统规划 / 文件系统规划 |
| `user_plan` | 用户规划 / 用户规划 |
| `network_mapping` | 网络映射关系 / 网络映射关系 |

### 3.3 固定字段代码

字段代码和 Excel 中文表头对应如下。HTTP catalog 返回的 `field_code` 为数据库列名；业务字段类型目前均以 `TEXT` 暴露，数值和日期字段另有数据库生成的查询辅助列，但不是外部写入字段。

| table_code | field_code（中文含义） |
|---|---|
| `system_profile` | `system_name` 系统名称；`business_domain` 所属域；`system_level` 系统等级；`usage_status` 使用状态；`environment` 环境；`system_overview` 系统概述；`frontend_url` 前台访问地址/域名；`console_url` 控制台地址；`remarks` 备注 |
| `system_operations` | `operation_level` 层级；`handover_status` 转维情况；`department_owner` 主管&部门-科室；`vendor_contact` 厂商名-负责人&电话&邮箱；`first_line_owner` 运维一线负责人；`second_line_owner` 运维二线负责人；`remarks` 备注 |
| `asset_overview` | `sequence_no` 序号；`host_name` 主机名；`inventory_name` 所在清单；`purpose` 用途；`device` 设备；`partition_name` 分区；`configuration` 配置；`remarks` 备注 |
| `physical_host` | `host_name` 主机名；`physical_machine` 物理机；`host_type` 主机类型；`cpu_cores` CPU (颗)；`memory_gb` 内存(GB)；`internal_disk_gb` 内置盘(GB)；`vip` VIP；`business_ipv4` 业务网IPV4；`bearer_network_ip` 承载网IP；`storage_network_ip` 存储网IP；`nic_count` 网卡(块)；`hba_count` HBA卡(块)；`login_port` 登录端口；`deployed_application` 部署应用/模块；`deployment_path` 部署位置/源码位置；`room_location` 机房位置；`cabinet_location` 机柜位置；`serial_number` 序列号；`notes` 注意事项；`current_issues` 目前存在的问题 |
| `cloud_host` | `host_name` 名称；`host_type` 主机类型；`specification` 规格；`block_storage` 块存储；`vip` VIP；`business_ipv4` 业务网IPV4；`bearer_network_ip` 承载网IP；`storage_network_ip` 存储网IP；`login_port` 登录端口；`deployed_application` 部署应用/模块；`deployment_path` 部署位置/源码位置；`room_location` 机房位置；`notes` 注意事项 |
| `database_server` | `server_name` 名称；`host_type` 主机类型；`specification` 规格；`vip` VIP；`business_ipv4` 业务网IPV4；`bearer_network_ip` 承载网IP；`service_port` 端口；`instance_name` 实例名；`charset` 字符集；`login_port` 登录端口；`version_text` 版本号；`deployment_path` 部署位置/源码位置；`room_location` 机房位置；`notes` 注意事项；`current_issues` 目前存在的问题 |
| `filesystem_plan` | `host_or_group` 主机名/主机组；`mount_path` 挂载点&目录；`is_mirrored` 是否镜像；`is_shared` 是否共享；`external_storage` 外置存储；`capacity_gb` 容量(GB)；`purpose` 用途说明；`volume_group` 所属vg；`logical_volume_name` lv名称；`remarks` 备注 |
| `user_plan` | `host_or_group` 主机名/主机组；`account_name` 帐号名；`user_id_text` 用户ID；`primary_group` 主组名；`group_id_text` 组ID；`associated_groups` 关联组；`home_path` 路径目录；`purpose` 用途 |
| `middleware` | `middleware_name` 中间件名称；`version_text` 版本；`function_point` 功能点；`listen_port` 端口；`jdk_version` JDK版本；`start_command` 启动命令；`stop_command` 停止命令；`log_path` 日志路径；`server_name` 服务器 |
| `network_mapping` | `ip_network` IP网段；`mdcn_mapping_address` MDCN网映射地址 |
| `database_source` | `module_name` 模块名；`server_name` 服务器；`database_user` 数据库用户；`handler` 处理人；`handled_at_text` 处理时间；`data_source_config_path` 数据源配置文件位置 |
| `interface` | `sequence_no` 序号；`interface_name` 接口名称；`interface_type` 接口类型；`interface_purpose` 接口用途；`provider` 提供方；`consumer` 使用方；`url_or_address` URL/地址；`request_method` 请求方法；`input_parameters` 输入参数；`output_parameters` 输出参数 |
| `k8s_service` | `category` 分类；`cluster_name` 集群名称；`namespace_name` 命名空间；`service_name` 服务名称；`enabled_status` 是否启用；`mapped_port` 映射端口；`memory_limit_g` 内存最大配额(G)；`memory_request_g` 内存请求配额(G)；`cpu_limit_m` CPU最大配额(m)；`cpu_request_m` CPU请求配额(m)；`purpose` 功能用途；`business_domain` 所属域；`owner` 负责人；`image_name` 镜像名称；`image_registry` 镜像仓库；`deployment_method` 部署方式；`replica_count` 副本数量；`image_version` 镜像版本；`online_at` 上线时间 |
| `os_device` | `resource_pool` 资源池；`pod_name` 主机名/所属POD；`application_module` 所属应用模块；`outage_impact_modules` 宕机影响其他应用模块；`business_department` 业务部门；`business_system_name` 业务系统名称；`device_type` 设备类型；`os_type_version` 操作系统类型及版本；`os_maintenance_vendor` OS维保厂商；`os_vendor_contact` OS维保厂商联系人/电话；`os_maintenance_end_at` OS维保结束时间；`centralized_4a_status` 是否接入集中化4A；`business_ip` 业务IP；`management_ip` 管理IP；`storage_ip` 存储IP；`mdnc_ip` MDNC IP；`nic_count` 网卡数量；`hba_count` HBA卡数量；`login_port` 登录端口；`dmz_host_status` 是否属于DMZ域主机；`external_storage_type` 外接存储类型；`external_storage_ip` 外接存储IP；`business_cluster_info` 业务集群信息；`business_system_level` 业务系统考核等级；`owner_contact` 业务局方负责人/电话；`owner_email` 业务局方负责人邮箱；`outsourced_owner_contact` 业务代维负责人/电话；`outsourced_owner_email` 业务代维负责人邮箱；`single_point_failure_impact` 单点故障是否影响业务 |
| `os_host_account` | `host_name` 主机名；`host_ip` 主机IP；`username` 用户名；`account_type` 账号类型；`partner_contact` 责任合作方联系人；`partner_contact_phone` 责任合作方联系方式；`os_maintenance_group` OS维护组；`mobile_owner` 移动负责人；`mobile_owner_phone` 移动负责人联系方式；`purpose` 用途 |

---

## 4. 公共字段和工作表状态

每条正式记录还包含以下公共列：

| 字段 | 含义 | 外部可写 |
|---|---|---|
| `id` | 数据库记录 ID | 否 |
| `system_id` | 系统 ID | 否 |
| `review_domain` | 材料域 | 否 |
| `record_key` | 业务键/来源行键 | 否 |
| `record_key_quality` | `business` 或 `source_row` | 否 |
| `record_status` | `active` 或 `inactive` | 仅通过失效操作 |
| `version` | 乐观锁版本，从 1 开始 | 否，自动维护 |
| `source_extraction_id` | 来源解析快照 ID | 否 |
| `source_run_id` | 来源审核轮次 ID | 否 |
| `source_file` | 来源文件 | 否 |
| `source_sheet` | 来源 Sheet | 否 |
| `source_row_number` | 来源原始行号 | 否 |
| `source_row_hash` | 来源行哈希 | 否 |
| `created_at` / `updated_at` | 创建/更新时间 | 否 |
| `invalidated_at` | 逻辑失效时间 | 否，自动维护 |

工作表实例状态：`ready` 已同步；`absent` 本轮不存在；`stale` 使用继承或过期来源；`schema_mismatch` 表头/业务键不符合规则；`failed` 同步或解析失败；`not_created` 尚无实例记录。同步任务状态：`pending`、`building`、`succeeded`、`failed`。

`absent`、`stale`、`schema_mismatch` 不等价于数据库连接错误。应一起查看 `error_code`、`source_run_id` 和任务状态。

---

## 5. HTTP 接口公共约定

### 5.1 基础地址和鉴权

使用同源路径 `/api/asset-ledger/...`，或按部署环境使用后端地址，例如 `http://127.0.0.1:8005/api/asset-ledger/...`。当前应用本身没有登录或角色鉴权；生产访问应由内网网关、反向代理或调用方后端负责身份认证。浏览器端不得保存 PostgreSQL 密码。

### 5.2 写入请求公共结构

```json
{
  "expected_version": 7,
  "operator": "张三",
  "source_system": "CMDB",
  "reason": "核实主机端口",
  "request_id": "cmdb-20261023-00041",
  "changes": {"listen_port": "8081"}
}
```

| 字段 | 要求 |
|---|---|
| `expected_version` | 必填；新增为 0，修改/失效为当前记录版本 |
| `operator` | 必填，最长 200 字，不能全为空格 |
| `source_system` | 必填，最长 200 字，不能全为空格 |
| `reason` | 必填，最长 1000 字，不能全为空格 |
| `request_id` | 可选，最长 128 字；建议稳定唯一，用于安全重试 |
| `changes` | 业务字段字典，最多 64 个字段；单字段最长 20000 字符 |

HTTP 业务字段使用字符串或 `null`。数值字段也建议传字符串，如 `"8080"`。额外字段会被拒绝。

### 5.3 乐观锁流程

查询记录并读取 `id`、`version`；提交修改时将该版本原样作为 `expected_version`；成功后使用响应中的新版本。若收到 `409 ASSET_VERSION_CONFLICT`，重新读取并合并，不能盲目用旧值覆盖。

---

## 6. HTTP 查询接口

### 6.1 字段目录

```http
GET /api/asset-ledger/table-catalog?domain=B
```

返回 `registry_version`、域、适用清单、`table_code`、物理表名、Sheet、业务键和字段目录。字段条目包含 `field_code`、中文 `label`、`sql_type`、`filterable`、`writable`、`sensitive`。调用方应以该接口作为字段是否存在/可写的依据。

### 6.2 系统域的清单实例和同步状态

```http
GET /api/asset-ledger/systems/12/domains/B/tables
```

每个 `items[]` 包含 `table_code`、`table_name`、活动记录 `record_count`、`instance_status`、`last_synced_run_id`、`source_run_id`、来源文件/Sheet、`last_error`、更新时间。无实例记录时状态为 `not_created`。

### 6.3 清单记录分页查询

```http
GET /api/asset-ledger/systems/12/domains/B/tables/middleware/records?keyword=Nginx&offset=0&limit=100
```

参数：`offset` 默认 0；`limit` 默认 100，范围 1～500；`keyword` 最长 200 字，在该表业务列中模糊查询；`include_inactive` 默认 false。返回 `items`、`total`、`offset`、`limit`。记录返回业务列、公共来源列、数值/日期辅助列和 `version`。辅助列由数据库从业务文本派生，不可写。

### 6.4 字段修改历史

```http
GET /api/asset-ledger/history?system_id=12&review_domain=B&table_code=middleware&record_id=41&field_code=listen_port&limit=100
```

可选过滤参数：`system_id`、`review_domain`、`table_code`、`record_id`、`field_code`、`operator`、`from`、`to`、`offset`、`limit`（默认 100，最大 500）。返回字段级旧值/新值、操作者、来源系统、原因、数据库角色、来源材料和版本。历史不可由普通接口修改或删除。

### 6.5 同步任务状态

```http
GET /api/asset-ledger/sync-status/12/B
```

返回清单实例状态以及最近 50 个同步任务的 `run_id`、`status`、`attempt_count`、`error_code`、`updated_at`。

### 6.6 手动重新排队最新轮次

```http
POST /api/asset-ledger/sync/12/B
```

返回 HTTP 202 和最新轮次任务。该操作不是重新审核，不会重新调用审核 AI，也不会重新上传材料。之后用同步状态接口查询结果。

---

## 7. HTTP 写入接口

### 7.1 新增

```http
POST /api/asset-ledger/systems/12/domains/B/tables/middleware/records
Content-Type: application/json
```

```json
{
  "expected_version": 0,
  "operator": "张三",
  "source_system": "CMDB",
  "reason": "补充中间件登记",
  "request_id": "cmdb-create-20261023-00001",
  "changes": {
    "middleware_name": "Nginx",
    "version_text": "1.24",
    "listen_port": "8080",
    "server_name": "host01",
    "start_command": "systemctl start nginx",
    "log_path": "/var/log/nginx"
  }
}
```

成功返回 HTTP 201，记录版本从 1 开始。不要提交 `id`、`version`、`record_key`、系统/域或来源字段。

### 7.2 修改

```http
PATCH /api/asset-ledger/systems/12/domains/B/tables/middleware/records/41
Content-Type: application/json
```

```json
{
  "expected_version": 7,
  "operator": "张三",
  "source_system": "CMDB",
  "reason": "核实主机端口",
  "request_id": "cmdb-update-20261023-00041",
  "changes": {"listen_port": "8081"}
}
```

成功后返回记录，新 `version` 为 8。建议只提交变更字段，不要整行覆盖。

### 7.3 逻辑失效

```http
POST /api/asset-ledger/systems/12/domains/B/tables/middleware/records/41/inactivate
Content-Type: application/json
```

```json
{
  "expected_version": 8,
  "operator": "张三",
  "source_system": "CMDB",
  "reason": "主机已下线",
  "request_id": "cmdb-inactivate-20261023-00041",
  "changes": {}
}
```

失效后 `record_status=inactive`，数据库更新 `invalidated_at` 并增加版本；默认查询隐藏该记录，传 `include_inactive=true` 可查询。HTTP 不提供物理删除接口。

### 7.4 request_id 重试

相同 `request_id` 且请求内容完全相同，返回首次响应；同一 ID 携带不同内容，返回 `409 ASSET_REQUEST_ID_REUSED`。未传 ID 时服务端会生成，但客户端超时后不能可靠地用新请求重放原操作。

---

## 8. HTTP 错误码

| HTTP | code | 含义和处理 |
|---:|---|---|
| 404 | `SYSTEM_NOT_FOUND` | 检查 system_id |
| 404 | `REVIEW_RUN_NOT_FOUND` | 该系统/域没有审核轮次 |
| 409 | `ASSET_VERSION_CONFLICT` | 记录不存在或版本过期；重新查询，不要自动覆盖 |
| 409 | `ASSET_REQUEST_ID_REUSED` | request_id 复用不同请求；换新 ID |
| 409 | `ASSET_RECORD_CONFLICT` | 业务键重复或约束冲突；核对现有记录 |
| 422 | `ASSET_DOMAIN_INVALID` | 域只能是 B/M/S/S-OS |
| 422 | `ASSET_TABLE_NOT_ALLOWED` | table_code 不属于指定域；查询 catalog |
| 422 | `ASSET_FIELD_NOT_WRITABLE` | 包含未知或受保护字段 |
| 503 | `ASSET_LEDGER_REQUIRES_POSTGRESQL` | 当前数据库不是 PostgreSQL |
| 503 | `ASSET_LEDGER_SCHEMA_NOT_READY` | 需运行数据库迁移 |
| 503 | `ASSET_LEDGER_BUSY` | 锁或数据库忙；退避后重试 |
| 503 | `ASSET_LEDGER_WRITE_FAILED` | 写入已回滚；检查服务端日志、权限和结构 |

---

## 9. PostgreSQL 直接访问和修改

### 9.1 创建专用账号

数据库管理员应经密码管理系统创建和轮换凭据。不要使用超级用户、数据库 owner 或审核服务账号连接外部程序。

```sql
CREATE ROLE asset_reader LOGIN PASSWORD '从密码管理系统注入';
CREATE ROLE asset_writer LOGIN PASSWORD '从密码管理系统注入';

GRANT USAGE ON SCHEMA asset TO asset_reader, asset_writer;
GRANT SELECT ON asset.asset_middlewares TO asset_reader, asset_writer;

GRANT SELECT, INSERT, UPDATE, DELETE
ON asset.asset_middlewares
TO asset_writer;
GRANT USAGE, SELECT ON SEQUENCE asset.asset_middlewares_id_seq TO asset_writer;
```

上例只开放中间件表。接入其他清单时，应为对应正式业务表和该表的自增序列逐项授权；不要把示例扩大为 `GRANT ... ON ALL TABLES/SEQUENCES IN SCHEMA asset`，否则会额外开放历史、任务、目录等内部对象。

如果直连修改要在历史中标识为 `api` 来源，可选授予：

```sql
GRANT asset_ledger_api TO asset_writer;
```

迁移会创建 `NOLOGIN` 标记角色 `asset_ledger_importer` 和 `asset_ledger_api`。外部程序只允许加入 `asset_ledger_api`，绝不可加入 `asset_ledger_importer`。后者仅供审核材料可信导入账号使用。

生产环境逐表授权。不要给外部账号对 `asset_change_history`、`asset_field_catalog`、`asset_ledger_workbook_instances`、`asset_ledger_sync_jobs`、`asset_write_requests`、`asset_projection_jobs` 或触发器函数的写权限，也不要不加审查地授权所有未来表。

### 9.2 只读查询

```sql
SELECT id, system_id, review_domain, middleware_name, version_text,
       listen_port, server_name, record_status, version,
       source_run_id, source_file, source_sheet, source_row_number, updated_at
FROM asset.asset_middlewares
WHERE system_id = 12
  AND review_domain = 'B'
  AND record_status = 'active'
ORDER BY id;
```

读取时始终包含 `system_id` 和 `review_domain`。不要只按 IP、主机名或系统名称过滤后将多域结果混成一组。

### 9.3 直连新增

数据库触发器生成 `id`、`record_key`、版本和时间，并写字段级历史。新增无需设置 `app.expected_version`：

```sql
BEGIN;
SELECT set_config('app.operator', '张三', true);
SELECT set_config('app.source_system', 'CMDB', true);
SELECT set_config('app.reason', '补充中间件登记', true);
SELECT set_config('app.request_id', 'direct-create-20261023-00001', true);

INSERT INTO asset.asset_middlewares
    (system_id, review_domain, middleware_name, version_text, listen_port,
     server_name, start_command, log_path)
VALUES
    (12, 'B', 'Nginx', '1.24', '8080', 'host01',
     'systemctl start nginx', '/var/log/nginx');
COMMIT;
```

不要设置公共字段或 `version`。数据库自动生成业务键；关键业务键字段不全时会生成来源行类键。

### 9.4 直连修改和 version 检查

写入前先查询当前版本，例如 `version=7`。然后在同一事务中把该值放入 `app.expected_version` 和 UPDATE 条件：

```sql
BEGIN;
SELECT set_config('app.operator', '张三', true);
SELECT set_config('app.source_system', 'CMDB', true);
SELECT set_config('app.reason', '核实主机端口', true);
SELECT set_config('app.request_id', 'direct-update-20261023-00041', true);
SELECT set_config('app.expected_version', '7', true);

UPDATE asset.asset_middlewares
SET listen_port = '8081'
WHERE id = 41
  AND system_id = 12
  AND review_domain = 'B'
  AND version = 7;
COMMIT;
```

必须检查 UPDATE 影响行数：1 行表示成功，触发器将版本递增到 8；0 行表示记录不存在、范围不匹配或版本已变化，应回滚并重新读取。不要把版本自动改成数据库当前最大值后盲目重试。

直连修改不得设置 `id`、系统/域、`record_key`、来源列、版本、创建/更新时间等公共字段。触发器会拒绝修改这些受保护列。

### 9.5 直连逻辑失效

```sql
BEGIN;
SELECT set_config('app.operator', '张三', true);
SELECT set_config('app.source_system', 'CMDB', true);
SELECT set_config('app.reason', '主机已下线', true);
SELECT set_config('app.request_id', 'direct-inactivate-20261023-00041', true);
SELECT set_config('app.expected_version', '8', true);

UPDATE asset.asset_middlewares
SET record_status = 'inactive'
WHERE id = 41 AND system_id = 12 AND review_domain = 'B' AND version = 8;
COMMIT;
```

触发器设置 `invalidated_at`、增加版本并写历史。日常停用使用逻辑失效，不使用 DELETE。

### 9.6 物理删除

外部账号可以按授权拥有 `DELETE` 权限，但业务流程不得把物理删除当作常规操作。物理删除只能通过备份恢复，台账自身不能撤销。

经审批确需物理删除时，必须在事务中提供审计信息和当前版本：

```sql
BEGIN;
SELECT set_config('app.operator', '数据库管理员', true);
SELECT set_config('app.source_system', '数据库维护流程', true);
SELECT set_config('app.reason', '按审批单 RM-20261023-001 清理错误记录', true);
SELECT set_config('app.request_id', 'direct-delete-20261023-00041', true);
SELECT set_config('app.expected_version', '8', true);

DELETE FROM asset.asset_middlewares
WHERE id = 41 AND system_id = 12 AND review_domain = 'B' AND version = 8;
COMMIT;
```

触发器写入 `direct_delete` 历史。历史表自身不可 UPDATE/DELETE。对直连 SQL，`app.request_id` 是审计关联标识，不会像 HTTP API 的 `request_id` 一样保存请求指纹并实现幂等；超时后不要盲目重放 DELETE/UPDATE，应先查询记录和历史。

---

## 10. 审计和版本机制

每次写操作至少记录：操作者、来源系统、原因。HTTP 对应 `operator`、`source_system`、`reason`；直连对应事务级 `app.operator`、`app.source_system`、`app.reason`。

数据库触发器负责：

- 新增时生成业务键/版本/时间；
- 修改时检查 `app.expected_version`；
- 真实变更时递增 `version`；
- 逻辑失效时更新 `invalidated_at`；
- 逐字段写入旧值、新值、操作者、来源、原因和版本；
- 拒绝缺少审计信息或越权修改公共字段；
- 拒绝修改或删除历史表记录。

历史字段包括系统名称快照、域、表代码、记录 ID、字段代码/名称、旧值/新值、操作类型、来源类型、审核轮次/文件/Sheet/行号、操作者、来源系统、原因、数据库角色、request_id、version 和时间。

---

## 11. 同步错误排查

先调用：

```http
GET /api/asset-ledger/sync-status/{system_id}/{review_domain}
```

不要只看任务总状态 `failed`，还要看每个清单的 `instance_status`、`last_error` 和来源轮次。

| 状态/错误码 | 含义 | 建议处理 |
|---|---|---|
| `stale / SOURCE_NOT_CURRENT` | 使用继承或过期快照 | 提交包含该清单的有效新材料；不要手改为 ready |
| `schema_mismatch / HEADER_MISMATCH` | 表头缺失、重复、顺序或模板不匹配 | 修正模板材料，或经评审更新注册表和 migration |
| `schema_mismatch / DUPLICATE_BUSINESS_KEY` | 同一清单中业务键重复 | 检查重复行；例如接口清单按接口名称、提供方、使用方识别重复 |
| `absent` | 本轮未提供该清单 | 对可选 K8S 清单属于正常情况 |
| `failed / TABLE_SYNC_ERRORS` | 至少一张适用清单失败 | 查同一响应中的工作表错误详情 |
| `not_created` | 尚无工作表实例状态记录 | 查审核轮次和同步队列是否已建立 |

正式台账的工作表状态列使用 `ready`、`absent`、`stale`、`schema_mismatch`、`failed`，另有接口计算出来的 `not_created`；**正式台账状态没有 `error` 这个枚举值**。同步任务状态使用 `pending`、`building`、`succeeded`、`failed`。如果数据库管理工具显示某行 `status=error`，先确认查的是哪张表/视图以及该列属于正式台账还是审核提取快照；不要直接把值改成 `ready`。正式台账出错时优先查看 `asset_ledger_sync_jobs.error_code`、`asset_ledger_workbook_instances.error_code`、来源轮次和日志，再修复材料或代码后重新排队。

确认修正后可重新排队最新轮次：

```http
POST /api/asset-ledger/sync/{system_id}/{review_domain}
```

该操作仅重新同步保存的快照，不会重新审核或重新上传。

---

## 12. 推荐接入流程

### 只读展示

1. 获取 `table-catalog`；
2. 查询系统域下的清单状态；
3. 按需分页查询记录；
4. 仅组合相同 `system_id + review_domain` 的数据；
5. 展示来源轮次、文件、Sheet、原行号、版本和更新时间；
6. 对 stale、失败或表头不匹配清单显示来源告警。

### 新增/修改

1. 读取当前记录及版本；
2. 由业务人员确认修改字段和原因；
3. 提交操作者、来源系统、原因、request_id 和 expected_version；
4. 成功后刷新记录和版本；
5. 409 后重新读取并让调用方处理冲突，不自动覆盖；
6. 下线时逻辑失效；
7. 需要审计时查询 history 接口。

---

## 13. 安全、权限和备份

- 应用没有内置用户鉴权，需由网关或调用方服务进行身份校验。
- PostgreSQL 外部账号按最小权限创建，生产建议按表授权。
- 账号密码通过密码管理系统注入，不放入源码、前端或工单文本。
- OS 密码、数据库密码、Token、密钥不得写入资产列或修改原因。
- 不得向外部账号授予 `asset_ledger_importer` 角色。
- 不得让外部程序修改审核轮次、审核结果或来源快照。
- migration、批量回填、物理删除前必须备份，并验证恢复方案。
- 物理 DELETE 有审计但不可从台账撤销；日常变更优先逻辑失效。
