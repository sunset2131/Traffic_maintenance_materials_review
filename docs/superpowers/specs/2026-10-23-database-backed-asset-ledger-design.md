# 数据库化资产台账设计

日期：2026-10-23

状态：已确认并实施（2026-10-23）

## 1. 目标

将“信息提取”从当前按审核轮次读取 XLSX 快照，升级为可查询、可维护、可被外部系统安全更新的 PostgreSQL 资产台账。

每次审核仍然先解析交维材料并保存不可变的原始提取快照；解析成功后，再把已识别的固定工作表同步到正式台账。后续前端的资产展示、资产检索和资产问答读取正式台账，不再把 XLSX 快照作为当前资产的唯一来源。

同时支持两种写入方式：后端 HTTP API，以及授权外部系统受限的 PostgreSQL 直连。两种写入方式共用版本控制、字段保护和字段级修改历史，不能出现“API 有历史、直连没有历史”的分叉行为。

本设计不改变审核评分逻辑，不让 AI 决定表结构，不修改历史审核结论，也不在设计阶段连接或修改真实业务数据库。

## 2. 已确认边界

- 一个实际数据 Sheet 视为一种清单；`系统信息` 按业务含义拆为“系统基本资料”和“运维层级资料”两张正式表。
- `填写说明` 只保留在原始审核快照，不进入正式台账。
- 正式模板表头固定：每个正式表头建立明确的 PostgreSQL 列，使用稳定 ASCII `snake_case` 字段名。
- 正式业务字段不使用 JSONB，也不预留未知字段 JSONB。模板增列必须更新字段注册表、Alembic migration、API 契约、外部接入文档和测试。
- 可选 Sheet 不存在时不创建空记录，也不清空旧数据。只有本轮明确提交、识别成功且确认该表为空时，才允许把当前域该表旧记录逻辑失效。
- `B`、`M`、`S`、`S-OS` 以 `system_id + review_domain` 隔离。一个系统可以同时拥有多个域的材料和台账。
- OS 账号清单中的密码列永不写入台账、接口响应、日志、修改历史或导出文件。
- 原始快照继续保留，作为审核证据、历史追溯和台账回填来源；资产维护接口不能修改快照。
- SQLite 继续兼容既有审核和测试；正式资产台账写入只支持 PostgreSQL。
- 同业务键的最新一轮有效审核材料覆盖既有台账业务值，包括此前由 API 或数据库直连修改的值；每个被覆盖字段均保留修改前后的历史。
- 授权外部数据库账号拥有固定台账表 `DELETE` 权限，但集成程序不应主动执行物理删除。日常下线使用逻辑失效；实际发生的物理删除必须审计。
- 每张成功识别的工作表按完整快照对账：本轮未再出现的旧记录逻辑失效。缺表、缺 Sheet、解析失败、表头不匹配或继承快照不触发行级清理。
- `asset_system_profiles.system_name` 保存材料中的系统名称原文，可由审核材料导入更新；外部台账写入方不可修改该列，也不能借此修改系统登记簿名称或身份。
- 直接 SQL 写入的必填审计上下文为操作者、来源系统和修改原因；request ID 可省略，由数据库生成。登录角色和发生时间由数据库自动记录。

## 3. 数据分层

### 3.1 不可变审核提取快照

继续使用现有 `workbook_extractions`、`k8s_workbook_extractions` 等表保存每轮材料的解析结果，包括来源轮次、文件、Sheet、原行号、解析状态和原始值。快照保存后不可变。每条正式台账记录必须保存来源快照、文件、Sheet 和行号，便于追溯。

### 3.2 工作表实例登记

新增 `asset_ledger_workbook_instances`，使用 `system_id + review_domain + table_code` 唯一标识一个域下的标准工作表实例。登记状态包括 `ready`、`absent`、`unmapped`、`schema_mismatch`、`failed`、`stale`，并记录标准/实际文件路径、实际 Sheet 名、表头签名、注册表版本、首次发现轮次、最近成功同步轮次、行数、错误码和更新时间。

此表回答“这个系统、这个域是否存在某类清单”和“为什么没有导入”，不承载资产业务字段。

### 3.3 正式资产表的公共列

每种稳定清单使用固定 PostgreSQL 表，不按系统或 Sheet 动态建表。每张表都有下列公共列，另加该清单专属的固定字段列：

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | `BIGSERIAL` | 台账记录主键 |
| `system_id` | `BIGINT` | 系统登记簿 ID，不允许外部修改 |
| `review_domain` | `VARCHAR(8)` | `B`、`M`、`S` 或 `S-OS` |
| `record_key` | `VARCHAR(128)` | 规范化业务键，表内唯一 |
| `record_key_quality` | `VARCHAR(16)` | `business` 或 `source_row` |
| `record_status` | `VARCHAR(16)` | `active` 或 `inactive`，不物理删除 |
| `version` | `INTEGER` | 乐观锁版本，从 1 开始递增 |
| `source_extraction_id` | `BIGINT` | 来源提取快照 ID |
| `source_run_id` | `BIGINT` | 来源审核轮次 ID |
| `source_file` | `TEXT` | 来源文件相对路径 |
| `source_sheet` | `TEXT` | 来源工作表名称 |
| `source_row_number` | `INTEGER` | 来源原始行号 |
| `source_row_hash` | `CHAR(64)` | 规范化来源行 SHA-256 |
| `created_at` | `TIMESTAMPTZ` | 首次写入时间 |
| `updated_at` | `TIMESTAMPTZ` | 最近修改时间 |
| `invalidated_at` | `TIMESTAMPTZ` | 逻辑失效时间，可为空 |

公共字段不属于 XLSX 表头。外部系统可修改固定表的业务列；系统/域归属、来源元数据、业务键、并发控制 `version` 和系统生成时间戳由数据库维护。K8S `image_version` 是可修改的业务字段，不是并发控制版本。授权外部账号虽有物理 `DELETE` 权限，但集成程序不得将其作为日常下线方式；实际 DELETE 必须触发审计。

## 4. 固定清单注册表

`table_code` 是 API、数据库、索引和审计历史使用的稳定标识，不直接将中文 Sheet 名作为接口参数。

### 4.1 B/M/S 应用系统清单

| `table_code` | PostgreSQL 表 | 允许域 | 来源文件 | 来源 Sheet | 是否可选 |
|---|---|---|---|---|---|
| `system_profile` | `asset_system_profiles` | B/M/S | 资产表 `8.1` 或 `5.1` | 系统信息（基本资料区） | 否 |
| `system_operations` | `asset_system_operations` | B/M/S | 资产表 `8.1` 或 `5.1` | 系统信息（运维层级区） | 否 |
| `asset_overview` | `asset_inventory_overviews` | B/M/S | 资产表 `8.1` 或 `5.1` | 设备清单总览 | 是 |
| `physical_host` | `asset_physical_hosts` | B/M/S | 资产表 `8.1` 或 `5.1` | 物理主机清单 | 是 |
| `cloud_host` | `asset_cloud_hosts` | B/M/S | 资产表 `8.1` 或 `5.1` | 云主机清单 | 是 |
| `database_server` | `asset_database_servers` | B/M/S | 资产表 `8.1` 或 `5.1` | 数据库及特殊服务器 | 是 |
| `filesystem_plan` | `asset_filesystem_plans` | B/M/S/S-OS | 应用资产表或 OS 设备表 | 文件系统规划 | 是 |
| `user_plan` | `asset_user_plans` | B/M/S/S-OS | 应用资产表或 OS 设备表 | 用户规划 | 是 |
| `middleware` | `asset_middlewares` | B/M/S | 资产表 `8.1` 或 `5.1` | 中间件清单 | 是 |
| `network_mapping` | `asset_network_mappings` | B/M/S/S-OS | 应用资产表或 OS 设备表 | 网络映射关系 | 是 |
| `database_source` | `asset_database_sources` | B/M/S | 资产表 `8.1` 或 `5.1` | 数据库源清单 | 是 |
| `interface` | `asset_interfaces` | B/M/S | 域对应接口清单 | 接口信息 | 否 |
| `k8s_service` | `asset_k8s_services` | B/M/S | BM `8.2`、S `5.2` | 容器K8S资产清单 | 是 |

BM 和 M 共用应用系统表结构，但文件路径由域注册表区分。接口和资产文件必须按域路径识别，不能只按文件名猜测。

### 4.2 S-OS 清单

OS 纳管的业务域输出为 `S`，类型为 `OS纳管`；台账材料域值为 `S-OS`。

| `table_code` | PostgreSQL 表 | 来源文件 | 来源 Sheet | 是否可选 |
|---|---|---|---|---|
| `os_device` | `asset_os_devices` | `1.1 交维设备清单.xlsx` | 交维设备清单 | 否 |
| `filesystem_plan` | `asset_filesystem_plans` | `1.1 交维设备清单.xlsx` | 文件系统规划 | 是 |
| `user_plan` | `asset_user_plans` | `1.1 交维设备清单.xlsx` | 用户规划 | 是 |
| `network_mapping` | `asset_network_mappings` | `1.1 交维设备清单.xlsx` | 网络映射关系 | 是 |
| `os_host_account` | `asset_os_host_accounts` | `11.1 主机账号清单.xlsx` | 主机账号清单 | 否 |

OS 不创建 `k8s_service`。未来若 OS 模板正式新增容器清单，应新增注册表项和 migration，不使用动态字段。

## 5. 固定 SQL 字段映射

中文表头是模板契约，SQL 列名是稳定接口。字段类型详见 5.6。

### 5.1 系统信息拆表

`asset_system_profiles`：

| 原始表头 | SQL 列 |
|---|---|
| 系统名称 | `system_name`（仅审核导入可更新；外部 API/直连只读） |
| 所属域 | `business_domain` |
| 系统等级 | `system_level` |
| 使用状态 | `usage_status` |
| 环境 | `environment` |
| 系统概述 | `system_overview` |
| 前台访问地址/域名 | `frontend_url` |
| 控制台地址 | `console_url` |
| 备注 | `remarks` |

`asset_system_operations`允许多条记录，按每个运维层级/部门/厂商负责人行分别保存，不把多个负责人拼成一条文本。

`asset_system_operations`：

| 原始表头 | SQL 列 |
|---|---|
| 层级 | `operation_level` |
| 转维情况 | `handover_status` |
| 主管&部门-科室 | `department_owner` |
| 厂商名-负责人&电话&邮箱 | `vendor_contact` |
| 运维一、二线负责人 | `operations_owner` |
| 备注 | `remarks` |

`系统信息`不作为普通资产 Sheet 渲染。解析器按模板固定区块将其拆分成上述两种记录。区块边界或重复资料行无法确定时标记 `schema_mismatch`，不猜测导入。

### 5.2 应用系统资产表

`asset_inventory_overviews`：`序号`→`sequence_no`、`主机名`→`host_name`、`所在清单`→`inventory_name`、`用途`→`purpose`、`设备`→`device`、`分区`→`partition_name`、`配置`→`configuration`、`备注`→`remarks`。

`asset_physical_hosts`：

| 原始表头 | SQL 列 |
|---|---|
| 主机名 | `host_name` |
| 物理机 | `physical_machine` |
| 主机类型 | `host_type` |
| CPU(颗) | `cpu_cores` |
| 内存(GB) | `memory_gb` |
| 内置盘（GB） | `internal_disk_gb` |
| VIP | `vip` |
| 业务网IPV4 | `business_ipv4` |
| 承载网IP | `bearer_network_ip` |
| 存储网IP | `storage_network_ip` |
| 网卡（块） | `nic_count` |
| HBA卡（块） | `hba_count` |
| 登录端口 | `login_port` |
| 部署应用/模块 | `deployed_application` |
| 部署位置/源码位置 | `deployment_path` |
| 机房位置 | `room_location` |
| 机柜位置 | `cabinet_location` |
| 序列号 | `serial_number` |
| 注意事项 | `notes` |
| 目前存在的问题 | `current_issues` |

`asset_cloud_hosts` 列顺序：

`名称→host_name`、`主机类型→host_type`、`规格→specification`、`块存储→block_storage`、`VIP→vip`、`业务网IPV4→business_ipv4`、`承载网IP→bearer_network_ip`、`存储网IP→storage_network_ip`、`登录端口→login_port`、`部署应用/模块→deployed_application`、`部署位置/源码位置→deployment_path`、`机房位置→room_location`、`注意事项→notes`。

`asset_database_servers` 列顺序：

`名称→server_name`、`主机类型→host_type`、`规格→specification`、`VIP→vip`、`业务网IPV4→business_ipv4`、`端口→service_port`、`实例名→instance_name`、`字符集→charset`、`登录端口→login_port`、`版本号→version_text`、`部署位置/源码位置→deployment_path`、`机房位置→room_location`、`注意事项→notes`、`目前存在的问题→current_issues`。

### 5.3 文件、用户、中间件和网络表

`asset_filesystem_plans`：`主机名/主机组→host_or_group`、`挂载点&目录→mount_path`、`是否镜像→is_mirrored`、`是否共享→is_shared`、`外置存储→external_storage`、`容量(GB)→capacity_gb`、`用途说明→purpose`、`所属vg→volume_group`、`lv名称→logical_volume_name`、`备注→remarks`。

`asset_user_plans`：`主机名/主机组→host_or_group`、`帐号名→account_name`、`用户ID→user_id_text`、`主组名→primary_group`、`组ID→group_id_text`、`关联组→associated_groups`、`路径目录→home_path`、`用途→purpose`。

`asset_middlewares`：`中间件名称→middleware_name`、`版本→version_text`、`功能点→function_point`、`端口→listen_port`、`JDK版本→jdk_version`、`启动命令→start_command`、`停止命令→stop_command`、`日志路径→log_path`、`服务器→server_name`。

`asset_network_mappings`：`IP网段→ip_network`、`MDCN网映射地址→mdcn_mapping_address`。

`asset_database_sources`：`模块名→module_name`、`服务器→server_name`、`数据库用户→database_user`、`处理人→handler`、`数据源配置文件位置→data_source_config_path`。

### 5.4 接口清单

`asset_interfaces`：`序号→sequence_no`、`接口名称→interface_name`、`接口类型→interface_type`、`接口用途→interface_purpose`、`提供方→provider`、`使用方→consumer`、`URL/地址→url_or_address`、`请求方法→request_method`、`输入参数（选填）→input_parameters`、`输出参数（选填）→output_parameters`。

域路径对应 BM/M 的 `1.2与其他系统的接口列表.xlsx` 和 S 的 `2.4 与其他系统的接口列表.xlsx`；工作表均为 `接口信息`。

### 5.5 K8S 与 OS 清单

`asset_k8s_services` 按模板第二行字段顺序：`category`、`cluster_name`、`namespace_name`、`service_name`、`enabled_status`、`mapped_port`、`memory_limit_g`、`memory_request_g`、`cpu_limit_m`、`cpu_request_m`、`purpose`、`business_domain`、`owner`、`image_name`、`image_registry`、`deployment_method`、`replica_count`、`image_version`、`online_at`。模板首列为空但有分类意义时映射为 `category`，不得错位。BM 的 `8.2` 和 S 的 `5.2` 均可选。

`asset_os_devices` 来自 `1.1 交维设备清单.xlsx/交维设备清单`，字段依次为：

`resource_pool`、`pod_name`、`application_module`、`outage_impact_modules`、`business_department`、`business_system_name`、`device_type`、`os_type_version`、`os_maintenance_vendor`、`os_vendor_contact`、`os_maintenance_end_at`、`centralized_4a_status`、`business_ip`、`management_ip`、`storage_ip`、`mdnc_ip`、`nic_count`、`hba_count`、`login_port`、`dmz_host_status`、`external_storage_type`、`external_storage_ip`、`business_cluster_info`、`business_system_level`、`owner_contact`、`owner_email`、`outsourced_owner_contact`、`outsourced_owner_email`、`single_point_failure_impact`。映射顺序必须由已核对模板表头注册表锁定。

`asset_os_host_accounts` 来自 `11.1 主机账号清单.xlsx/主机账号清单`，字段为：`host_name`、`host_ip`、`username`、`account_type`、`partner_contact`、`partner_contact_phone`、`os_maintenance_group`、`mobile_owner`、`mobile_owner_phone`、`purpose`。模板 `密码` 列不建 SQL 列并明确拒绝写入。

### 5.6 类型与新增字段策略

- 主机名、URL、路径、联系人、命令、版本、备注等使用 `TEXT`。
- IP、网段、端口使用原始 `TEXT`，容纳多值、范围和备注；需要精确检索时可另增经过校验的派生列或索引，但原值不得丢失。
- CPU、内存、容量、数量仅在无歧义时写入 `NUMERIC` 或 `INTEGER`；还应保留原始展示文本列，解析失败记录字段警告，不用 JSONB 兜底。
- 日期保留原始 `*_text`，并在可靠解析时写标准 `TIMESTAMPTZ` 列。
- 模板字段变化必须走 Alembic migration 和 API 契约版本更新，不在运行时自动加列。
- 注册表维护中文原表头、稳定 `field_code`、SQL 列名、类型、可空性、可筛选性、可写性、敏感级别和业务键属性。

## 6. Sheet/目录确定性识别

1. 上传时指定域，先限定候选目录：B/M 应用系统目录、S 域目录或 S-OS 操作系统目录。
2. 通过域注册表匹配相对路径和标准文件名。旧材料允许在已知域目录中按规范化名称和已登记别名匹配，禁止跨全压缩包自由猜测归属。
3. 在已识别文件中按规范化 Sheet 名匹配；空白、全半角和大小写可规范化，不以相似名称替代不同业务表。
4. 校验表头签名：规范化空白、全半角和选填标记后，检查必需列、重复列、列顺序及模板版本。缺列、重复或错位标记 `schema_mismatch`，不导入该表。
5. 记录文件路径、Sheet、表头签名、注册表版本、匹配规则和错误原因，便于解释识别结果。
6. `系统信息` 按模板已确认区块拆成 `system_profile` 和 `system_operations`。区块边界不明时不猜测。
7. `填写说明`、模板示例行和明确标记为示例的记录不导入。
8. 可选 K8S 表缺失登记为 `absent`；S-OS 不存在 K8S 表时不报错、不生成记录。

## 7. 业务键和重复数据

业务键只用于同一系统、同一材料域、同一清单内的更新匹配，不跨域合并。

| 清单 | 首选业务键 |
|---|---|
| 主机 | 主机名 + 业务 IP；缺失时主机名 + 管理/存储 IP |
| 中间件 | 服务器 + 中间件名称 + 端口 |
| 数据库服务器 | 名称 + IP + 实例名/端口 |
| 接口 | 接口名称 + 提供方 + 使用方 |
| 用户 | 主机 IP + 用户名 |
| 文件系统 | 主机/主机组 + 挂载点/目录 |
| K8S | 集群 + 命名空间 + 服务名 |
| OS 设备 | 业务 IP + 业务系统名 + 设备类型 |
| 网络映射 | IP 网段 + MDCN 映射地址 |

必要字段不足时，以 `source_run_id + source_row_number + normalized_row_hash` 生成来源行键，并标记 `record_key_quality=source_row`。不同来源行不因内容相似而自动合并；本轮出现重复业务键时标记导入冲突并停止该表的自动覆盖，不能依赖输入行顺序任意选择一条。

## 8. 同步和版本规则

1. 审核完成并保存不可变快照后，异步创建台账同步任务；同步失败不改变审核结论，但要有独立状态、错误和重试。
2. 只有来源明确、状态 `ready`、表头匹配且轮次有效的快照可导入。`inherited`、`stale`、`missing`、`failed`、`ambiguous` 不冒充当前提交。
3. 复审沿用数据时保留其真实 `source_run_id`，不伪装为本轮新材料。
4. 每张表在事务内按业务键新增/更新，并为每个实际变更字段写历史。最新一轮有效材料覆盖同一业务键的台账业务字段，包括此前由人工、HTTP API 或外部数据库账号修改的值；`system_profile.system_name` 是例外，仅审核导入可改，外部写入方不可改。
5. 对本轮成功识别的记录，空单元格也是本轮提交值，覆盖台账对应字段为空。该字段级覆盖不适用于未提交的工作表、继承快照或解析失败的数据。
6. 每张通过域、文件、Sheet、表头和解析校验的清单都视为完整快照：先将本轮行按业务键 upsert，再把当前台账中来源属于该系统/域/表、但未出现在本轮快照中的旧记录逻辑失效。明确提交的空表会使该表所有旧记录逻辑失效。缺文件、缺 Sheet、可选表未提交、继承快照、解析失败或表头不匹配不触发行级失效。
7. API 更新与数据库直连更新、逻辑失效和物理删除均强制使用乐观锁。调用方先读取当前 `version`，更新/失效/删除时同时在行条件中匹配该版本，并在事务审计上下文中提供相同的 `app.expected_version`；触发器验证它与实际被修改行的版本一致。缺少版本或版本已变化时拒绝操作，不允许“最后写入覆盖”。成功写入后数据库递增并发控制 `version`。新增记录不要求预先存在版本，数据库分配初始版本。审核导入在事务中处理当前记录，仍按最新有效材料覆盖并保留字段历史。
8. 逻辑失效保留来源、历史和失效原因。授权账号具有物理 `DELETE` 权限，但集成程序不得将其作为日常业务操作；实际 DELETE 记为 `direct_delete` 并审计删除前值。物理删除不承诺可由台账历史自动恢复，恢复依赖数据库备份。

## 9. 字段级修改历史

新增 `asset_change_history`，每个变化字段一行，记录系统 ID/名称快照、域、表代码、记录 ID/业务键、操作类型、`field_code`/中文标签、旧值文本、新值文本、来源类型、轮次、文件/Sheet/行号、操作者、外部来源系统、原因、数据库登录角色、请求 ID、变更后版本和时间。直接 SQL 的操作者、来源系统和原因由调用方通过事务上下文提供；数据库角色和时间由数据库可信记录。调用方提供的操作者/来源文字是审计声明，不等价于数据库验证过的个人身份。

旧值、新值使用明确的 `TEXT` 列，不依赖 JSONB。字段注册表负责解释数值、日期等字段的类型。历史行不提供修改/删除接口；系统或资产逻辑失效时仍保留可读历史。

操作类型至少包括 `import_insert`、`import_update`、`import_inactivate`、`api_insert`、`api_update`、`api_inactivate`、`direct_insert`、`direct_update`、`direct_inactivate`、`direct_delete`。`direct_delete` 记录被删行标识、允许审计的业务字段旧值、数据库登录角色、事务审计上下文和发生时间；历史用于审计，不承诺自动恢复被删行。密码、密钥、令牌等凭证类列在解析、写入、触发器、历史及序列化各层统一拒绝或脱敏。

HTTP API、审核导入和数据库直连共用触发器或受控存储过程，台账修改与历史写入必须在同一事务中完成；历史写入失败时 INSERT、UPDATE 和逻辑失效一并回滚。物理 DELETE 的触发器在同一事务记录删除前值；审计失败时 DELETE 也回滚。

## 10. HTTP API 契约

正式实现后新增 `/api/asset-ledger`。旧 `/api/systems/{id}/extractions*` 保留为不可变历史快照视图，不改变旧响应结构。

### 10.1 查询接口

- `GET /api/asset-ledger/systems/{system_id}/domains/{review_domain}/tables`：返回可用表、表状态、记录数、来源轮次和错误。
- `GET /api/asset-ledger/systems/{system_id}/domains/{review_domain}/tables/{table_code}/records?offset=0&limit=100&keyword=`：分页返回固定业务列、公共来源列、版本和状态；默认 100，最大 500。
- `GET /api/asset-ledger/table-catalog?domain=S-OS`：返回表/字段代码、中文标签、SQL 类型、可筛选/可写/敏感标记和业务键说明。
- `GET /api/asset-ledger/history?system_id=&review_domain=&table_code=&record_id=&field_code=&from=&to=&offset=&limit=`：只读分页修改历史。
- `GET /api/asset-ledger/sync-status/{system_id}/{review_domain}`：返回各表同步状态、来源轮次、成功/失败数量、错误码和重试时间。

表状态示例：

```json
{
  "items": [
    {
      "table_code": "middleware",
      "table_name": "中间件清单",
      "record_count": 3,
      "instance_status": "ready",
      "last_synced_run_id": 38,
      "last_error": null
    }
  ]
}
```

### 10.2 写入接口

- `POST /api/asset-ledger/.../records`：新增。
- `PATCH /api/asset-ledger/.../records/{record_id}`：修改白名单业务字段。
- `POST /api/asset-ledger/.../records/{record_id}/inactivate`：逻辑失效。
- `POST /api/asset-ledger/sync/{system_id}/{review_domain}`：只供受控后台/管理员触发同步，不接受客户端任意来源 ID。

HTTP API 写请求必须提供 `expected_version`（新增为 0）、操作者、来源系统、原因、幂等 `request_id` 和变更字段，例如：

```json
{
  "expected_version": 3,
  "operator": "ops-user",
  "source_system": "cmdb",
  "reason": "同步主机资产变更",
  "request_id": "external-idempotency-key",
  "changes": {"memory_gb": "64"}
}
```

成功响应包含记录 ID、更新后字段、版本和新增历史条数。冲突返回 `409 ASSET_VERSION_CONFLICT`；字段不可写返回 `422 ASSET_FIELD_NOT_WRITABLE`；表/域无效返回 `422 ASSET_TABLE_NOT_ALLOWED`；SQLite 环境返回 `503 ASSET_LEDGER_REQUIRES_POSTGRESQL`。HTTP API 不提供物理删除路由；`inactivate` 是日常下线操作。

禁止通过普通写接口修改系统/域归属、来源快照/轮次/行号、业务键、并发控制 `version`、系统生成的时间戳、审核结论和密码字段。`system_profile.system_name` 仅允许审核导入更新，不允许外部 API/直连更新；其余固定表业务字段原则上都可修改，包括 K8S `image_version`、主机/IP、端口、命令、联系人和用途。所有接口分页、批量条数、请求体大小及幂等期限在实施时以项目现有限额为基础定值，并写入接口清单。

## 11. PostgreSQL 直连

外部直连只允许访问专用 `asset` schema 和专用角色：

- `asset_reader`：只读正式台账、字段目录和历史；
- `asset_writer`：只读必要元数据，且只能写允许的台账业务列；
- 不授予审核快照、审核报告、用户/系统身份表、Alembic 表、序列、触发器函数或其他 schema 的写权限。

外部系统可直接操作固定台账表的业务列；K8S `image_version` 等字段明确允许修改。数据库保护系统/域归属、来源轮次/快照/文件/Sheet/行号、业务键、并发控制 `version`、系统生成时间戳、`asset_system_profiles.system_name` 和凭证类敏感字段。`version` 由数据库在成功修改时自动递增，不由外部系统指定。每次 INSERT/UPDATE/DELETE 至少要求事务上下文提供 `app.operator`、`app.source_system`、`app.reason`；`app.request_id` 和 `app.expected_version` 可省略配置动作，但 UPDATE/DELETE 必须设置 `app.expected_version`，缺失或与被修改行当前版本不一致时触发器拒绝操作。数据库自动记录登录角色和时间。直连 UPDATE/DELETE 的 SQL 必须同时写 `WHERE id = ... AND version = :expected_version`；触发器再以 `app.expected_version` 校验行版本，形成双重保护。每次成功更新后由数据库递增 `version`；调用方不得直接赋值。触发器逐字段写统一历史；缺少最低审计上下文或并发版本时拒绝写入。新增记录无旧版本，数据库分配初始版本。

### 12.1 外部数据库调用与交接要求

正式交接文档必须让外部维护方能独立完成“读取—修改—确认结果”，并明确 PostgreSQL 连接地址、数据库名、受限账号申请/轮换方式、授权 schema/table 清单、字段注册表、域和 `table_code` 对照、分页查询、业务键、数据类型、凭证字段限制、错误处理及备份/恢复边界。不得把生产密码写入文档或代码库。

每次外部写入在同一事务中设置审计上下文。更新前读取记录的 `id`、业务字段和 `version`；更新时将读取的版本同时放入 SQL 条件与事务上下文。示意流程如下：

```sql
BEGIN;
SELECT set_config('app.operator', '张三', true);
SELECT set_config('app.source_system', '资产维护平台', true);
SELECT set_config('app.reason', '修正主机端口', true);
SELECT set_config('app.request_id', '可选调用UUID', true);
SELECT set_config('app.expected_version', '7', true);

UPDATE asset.asset_middlewares
SET service_port = '8081'
WHERE id = 123 AND version = 7;

COMMIT;
```

交接文档需说明：`UPDATE` 返回影响行数为 0 表示记录不存在或版本冲突，调用方应回滚并重新读取，不能自动用新版本重放旧值；触发器检测到 `app.expected_version` 缺失/不匹配也会报错并回滚。更新成功后重新查询记录取得数据库递增后的 `version`。逻辑失效与 `DELETE` 同样必须带当前版本条件和审计上下文。多行批量更新应逐行按各自版本执行，或使用能逐行接收 `expected_version` 并校验的受控接口，不能用单个版本号覆盖多条记录。新增时设置操作者、来源系统和原因，由数据库生成记录 ID 与初始版本；幂等键/业务键冲突按文档中的冲突码处理。

外部写角色拥有固定台账表的 `SELECT`、`INSERT`、`UPDATE` 和 `DELETE` 权限，但集成程序约定不得主动执行物理 DELETE。业务下线通过 `record_status='inactive'`。物理 DELETE 触发器须将操作记为 `direct_delete` 并保存删除前值。为使审计上下文可用，直接 DELETE 也要求操作者、来源系统和原因；request ID 可选并自动生成。物理删除不承诺由历史自动恢复，须依靠 PostgreSQL 备份。DBA/表所有者绕过触发器或删除历史记录属于运维越权，须通过数据库审计和备份控制。

数据库角色权限与部署凭据分开配置，应用数据库账号不复用外部账号。外部程序须在单一事务中设置最低审计上下文、执行写入并提交，不能关闭触发器或手工改并发控制版本。DBA 权限仅用于运维，不是业务写入口。

## 12. 迁移、回填和失败恢复

Alembic migration 按顺序创建字段注册表、工作表实例/同步任务表、每张固定资产表、历史表、触发器、索引、受控过程及专用 schema/角色配置脚本。SQLite 结构继续兼容；非 PostgreSQL 写接口返回明确 503。

回填工具默认只读预检，只有显式 `--apply` 才写数据。预检报告候选系统/域/轮次、快照状态、来源有效性、表头不匹配、未知 Sheet 和重复业务键。正式回填支持指定系统、域、轮次、单表、批次大小和幂等重跑；逐表事务、失败可续跑，并输出新增/更新/失效/跳过/冲突/错误数。

回填只导入来源明确且 `ready` 的快照，不改旧快照、不伪造丢失来源。审核材料按已确认的覆盖规则更新业务字段，包含覆盖人工/HTTP/直连值；字段历史必须记录旧值与新值。完整快照中缺失的旧业务键按逻辑失效处理。真实业务库升级需先备份，在隔离 PostgreSQL 完成 migration、回填、并发和恢复演练后，再安排维护窗口；应用启动不自动回填或清空数据。

## 13. 前端和外部系统迁移

- 当前资产页后续改读台账接口；审核历史仍读取轮次快照接口。
- 页面展示系统、域、表、记录状态、版本、最近更新时间和来源轮次。
- 修改前读取版本，提交 `expected_version`；409 时重新载入并由用户决定如何合并。
- 修改历史页按系统、域、表、字段、时间、操作者筛选，只读。
- 前端不直接连接 PostgreSQL，不将资产检索投影、AI 缓存或审核快照当作权威台账。
- 外部系统优先走 HTTP API；高吞吐同步可用专用 PostgreSQL 角色，但仍需遵守事务上下文和触发器约束。
- 实施完成后新增 `docs/asset-ledger-integration.md`，包含可复制的 HTTP/SQL 示例、字段映射、权限、错误码、批量限制、冲突处理、备份和禁止操作。

## 14. 非目标

- 不删除历史快照、审核轮次或报告。
- 不让 AI 创建表、列、业务记录或执行 SQL。
- 不为未知 Sheet 自动建表，也不使用 JSONB 逃避 migration。
- 本设计阶段不修改前端实现；前端切换由用户后续安排。
- 不把资产台账和审核评分合并；审核仍依据交维材料和审核规则。

## 15. 实施阶段

1. 固化域路径注册、表头签名、字段注册表和模板测试夹具。
2. 创建 migration、固定表、工作表登记、同步任务和字段级历史。
3. 实现快照到台账的异步幂等同步及只读回填预检工具。
4. 实现台账查询、字段目录、同步状态和历史查询 API。
5. 实现受控 HTTP 写入、乐观锁、逻辑失效及审计触发器。
6. 实现 PostgreSQL 专用角色/存储过程、直连示例和外部接入文档。
7. 在隔离数据库完成迁移、回填、并发、失败恢复测试，再提供前端切换契约。

每个阶段独立验证、可回滚。实施开始前不执行数据库迁移、不改真实业务数据、不覆盖现有前端修改。

## 16. 验收标准

- B/M/S/S-OS 的路径、Sheet 和表头注册测试通过；
- 可选 K8S 缺失不生成假数据，存在时正确导入；
- OS 密码在快照、台账、API、历史、日志和导出各路径均不存在；
- 同系统不同域不互相覆盖，复审按真实来源正确更新；
- 未知 Sheet、表头变化、重复列、空表和解析失败均有明确状态和原因；
- 缺失可选表不导致逻辑失效；明确提交的空表按规则逻辑失效；
- HTTP 新增、更新、逻辑失效、分页、版本冲突和幂等重试通过；
- 直连无审计上下文或 UPDATE/DELETE 缺失、过期版本失败；正确版本条件通过后自动递增版本并写入统一历史；
- 固定业务列（包括 K8S `image_version`）允许外部直连更新；系统/域、来源、业务键和并发控制版本不可由外部改写；
- 外部账号具有 DELETE 权限；日常流程使用逻辑失效，直接 DELETE 时产生 `direct_delete` 审计且审计失败会回滚删除；
- API 与直连并发修改均强制乐观锁，不会静默丢失变更；直连 UPDATE/DELETE 必须同时提供 SQL 版本条件和事务中的 `app.expected_version`；
- 直连最低审计上下文仅要求操作者、来源系统和原因；请求 ID 可省略并自动生成，登录角色和时间由数据库记录；
- 每张成功导入的完整清单都执行行级对账；缺文件/Sheet、继承、失败和结构不匹配不执行清理；
- 外部 API/直连不能修改系统身份名称字段；审核材料可按域更新该字段但不改系统登记簿身份；
- 台账同步失败不改变审核结论，重试可恢复；
- 回填不改原始快照、不伪造缺失来源；
- 固定字段、返回结构、权限、限制、错误码和数据库示例写入正式接口文档。

以上是完整实现设计。本轮只完善设计文档；用户明确要求开始实施后，再按此设计拆分任务，不提前运行 migration 或修改生产数据。
