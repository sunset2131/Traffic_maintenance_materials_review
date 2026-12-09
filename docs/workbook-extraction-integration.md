# 提取数据对接指南

更新时间：2026-10-26

本文面向需要获取主机、程序、接口、容器和账号数据的外部应用，描述当前后端的实际行为。完整接口清单见 [后端接口清单](backend-api-inventory.md)。

分类字段：业务域 `domain=B|M|S`，材料域 `review_domain=B|M|S|S-OS`，类型 `system_type=应用系统|OS纳管`。B/M 共用原 BM 路径，S-OS 使用 OS 清单。系统可并存多个域，提取继承/比较仅在同域历史中进行，即使中间新增其他域也保留本域基准；跨域不继承。完整提取、元数据、分页行、摘要、监控及 XLSX 都支持 `review_domain=all` 合并每域最新快照。具体合并规则、行来源字段和调用示例见 [多域系统材料对接指南](multi-domain-api-guide.md)。指定 run_id 保留单轮历史；均不传时兼容最近单轮。

## 系统概述

B/M/S 系统缺少资产表，但接口表有有效记录时，也会异步生成概述。接口路径和返回结构不变：

```http
GET /api/systems/{system_id}/extractions/assets-summary?run_id={run_id}
POST /api/systems/{system_id}/runs/{run_id}/extractions/assets-summary/retry
```

完整提取、元数据和轻量概述接口均返回顶层 `summary`。单域的工作簿仍提供原有概述字段，B/M/S 从 `workbooks.assets.summary` 读取，S-OS 从 `workbooks.devices.summary` 读取。`review_domain=all` 时，可按 `summary.domain_summaries` 展示各域概述，并用 `source_runs` 中对应域的 `review_run_id` 发起重试。

接口概述示例：

```json
{
  "status": "ready",
  "text": "接口清单登记了任务下发和结果查询接口，用于交换任务及处理结果。\n\n当前未提供系统资产表，概述仅依据接口清单生成，暂无法确认主机配置、运行环境及中间件部署等资产情况，需补充系统资产表。",
  "source_run_id": 42,
  "input_truncated": false,
  "error": null
}
```

- AI 仅概括实际接口用途、服务能力和调用关系，不根据 URL 或接口名称推测主机配置、部署环境及中间件。固定局限说明由程序追加，段落用 `\n\n` 分隔。
- `workbooks.assets.status` 仍是 `missing`，`source_run_id` 仍为空；不能因 `summary.status=ready` 而显示“资产表已提交”。摘要的 `source_run_id` 表示生成说明所在轮次，不表示该轮次存在资产表。
- 资产表为 `failed/ambiguous` 时，说明改为“系统资产表未能成功解析”，不会误称“未提交”；仍保留原清单错误信息。
- 两张清单均无可用内容、接口表为空或只有明确模板示例时，不调用 AI，概述为 `unavailable` 并返回材料不足说明。接口表为 `stale` 或沿用来源已丢失时，也不将其当作有效依据。
- 新版 S-OS 交维设备清单中的「系统信息」有有效内容时，进入同一概述队列，可使用上述接口查询和重试。「系统信息」用于生成概述，不作为普通工作表展示。旧版 S-OS 快照继续保留原有结果。
- AI 出站输入始终剔除明确的凭据列，并清理已识别的 Authorization/Bearer、URL token、JSON 密码等凭据；不依赖个人信息脱敏开关。个人信息/IP 等脱敏仍按原配置执行。此处理不改写原始提取快照，不能将它视为任意格式秘密的完备检测。
- 概述消费者启动及每分钟维护时，按最多 100 条的批次为历史“仅接口表、无概述”轮次补入现有队列。不会覆盖已经保存的概述，不需要重新上传 ZIP；实际生成时间取决于已有队列及 AI 可用性。输入仍受 60,000 UTF-8 字节、每工作表最多 100 行和现有脱敏配置限制。
- 本改动无需新依赖或额外数据库迁移。前端保留原查询与重试方式，根据 `summary.status` 轮询并按段落显示 `summary.text`，不要因资产表缺失而隐藏概述。

## 监控命令参考接口

除原始工作簿快照外，后端另提供 `GET /api/systems/{system_id}/monitor-commands?run_id={run_id}`，按已有提取快照返回六类双 Shell 监控命令参考。该端点仍是只读生成接口：不解析上传 ZIP、不调用 AI、不访问被监控目标、不执行或保存命令，也不改动原 `/extractions` JSON。此后端改动不包含前端视图；调用方自行展示与选择 Bash/PowerShell 命令。

- `run_id` 可选，必须为正整数；省略时读取最新轮次。成功为 HTTP `200`、`Cache-Control: no-store`；系统不存在为 `404 SYSTEM_NOT_FOUND`，轮次不存在/不属于系统为 `404 REVIEW_RUN_NOT_FOUND`，非法参数为 `422`。
- 顶层返回 `system_id`、`review_run_id`、`run_no`、`domain`、`review_domain`、`system_type`、`generator_version`、`workbook_states`、`categories`。类别固定顺序为 `host`、`disk`、`database`、`middleware_business`、`interface`、`container`。无数据类别仍返回空 `items`。同一材料域的内嵌与独立容器表同时有记录时，该域的容器命令暂停生成，响应额外返回 `warnings`，其中 `code=DUPLICATE_K8S_SOURCE` 并附 `review_domain`。
- 各类只从本文字段映射中的指定 Sheet 与表头读取：OS 主机不从账号清单推断；OS `6.1` 仍不作为来源；BM/S 数据库主机与服务端口分列生成；接口仅使用接口清单 URL；容器 context 不从集群名猜测。明确标注的模板示例和全空行跳过；不能自动识别所有示例或说明文字，不去重或跨行、跨表关联。
- `item_id` 在同一快照中唯一，不能用作跨轮资产主键。每项含标题、`check_type`、可确认的 `target`、总体 `readiness`、`missing_parameters`、`warnings`、`source` 及 `commands.bash/powershell`。来源保留工作簿、原始来源轮次、提取状态、Sheet 下标/名称、原 Excel 行号和命令所用列名/下标。重复目标仍逐行保留。
- OS 交维设备清单中的 `存储网IP` 是该主机地址，会生成主机检查；`外接存储IP（如有使用需填写）` 属于另一设备，不会作为该行主机目标。
- 每种 Shell 命令对象含 `execution`（`remote|local|kubeconfig`）、自身 `readiness`、缺失参数、完整命令、依赖和 `output` 契约。`ready` 只说明目标参数齐全，绝不表示服务可达、命令已执行或审核合格；`template` 表示需先人工补齐参数。单个 item 可出现 Bash ready、PowerShell template 的情况。
- IP/主机、端口、URL、路径、命名空间等均按字段白名单和类型校验；未知、冲突、多个值不猜测，使用固定待填参数。命令对值进行 Shell 引用，不拼接材料中的启停命令；调用方也不要把不可信用户输入直接拼接进返回脚本文本。
- ICMP/TCP/HTTP 状态、进程及容器检查输出 `OK` 或 `ERROR`；TCP/HTTP 耗时输出毫秒，磁盘容量输出 bytes、使用率输出 percent。失败输出 `ERROR` 并非零退出。接口的非 GET 请求方法只产生安全 GET 拨测并带 `HTTP_METHOD_NOT_TESTED` 警告；HTTP 命令不应被当作无副作用保证。
- 进程检查是静态产品名映射的参考检查，不执行清单命令；不能识别的产品返回进程名待填模板。Hadoop、Apache、Codis、ZooKeeper、Storm、BES 等具体角色可能无法唯一确定，因此端口项仍独立生成，进程项按映射/待填状态提示。命令交由外部受控监控平台选择、审核、配置与运行；该 API 本身不负责这些工作。

示例调用：

```bash
curl "http://192.168.70.86:9089/api/systems/5/monitor-commands?run_id=14"
```

类别和 Shell 命令对象示例见 [后端接口清单的监控命令接口章节](backend-api-inventory.md)。

### 单行命令与告警参考配置（v3）

`generator_version=monitor-commands-v3` 保留 v2 字段，并返回单行双 Shell 命令。item 包含 `ip_list`（目标有效 IP 数组，未知/域名不解析）、`monitor_service_name`、`alarm_level`、`check_interval_seconds`（秒）、`expected_business_impact`（按类型生成的参考说明）。Shell 对象包含 `execution_label`：本机进程/磁盘/日志为“适用于本机”，其他机器对我方 ICMP/TCP/HTTP 拨测为“适用于所有机器”，K8S 为“适用于所有机器（需配置集群访问权限）”。原 `execution` 字段继续返回。

状态类 ICMP、TCP连通、HTTP状态、进程存在和K8S就绪为5级、120秒；耗时、磁盘容量与使用率为4级、300秒。检测间隔是参考排期，不是5秒拨测超时。影响说明不调用 AI，不代表已有故障；数值项的告警阈值需人工配置。Bash 普通进程命令使用 pgrep；PowerShell 命令交给独立 `powershell.exe -NoProfile -Command` 进程执行，失败 `exit 1` 会结束执行进程，不能通过调用块隔离交互会话。

v3 增加 `middleware_business` 下的 `log_recently_updated`（日志更新检测）：每条中间件行从 `日志路径/日志文件路径/日志文件` 读取明确的绝对日志文件路径；目录、不确定值和不支持的文件名保留 `__FILL_LOG_FILE__`。自动识别限 `.log/.out/.err/.txt` 及数字/日期后缀，不证明实际文件存在。`__FILL_MAX_IDLE_MINUTES__` 始终待人工填写，表示允许停止更新的整数分钟数，与检测周期分开。两种 Shell 都在本机执行，Linux/Windows 路径不互译；输出 OK/ERROR，但作为预警按4级、300秒生成。文件过期、不可读、不存在、不是普通文件、阈值无效或修改时间在未来均 ERROR，失败退出码1。命令仅读取元数据并检查可读性，不扫描正文，不判定应用卡死，也不猜测日志目录下的文件。调用方须保留 `LOG_ACTIVITY_NOT_HEALTH` 警告，考虑低频业务、日志切割和时钟偏差。原 JSON/XLSX 路由不变，导出自动包含此项，历史快照无需重提取；完整契约见 [后端接口清单](backend-api-inventory.md)。

### Excel 下载

前端可直接下载同一轮次的数据，无需自己拼接 Excel：

- `GET /api/systems/{system_id}/monitor-commands.xlsx?run_id={run_id}`：概览只显示系统名称；六类监控 Sheet 每项一行，保留 Bash/PowerShell、IP列表、服务名、适用范围、间隔（分钟）、告警级别、预计业务影响和目标九列，不输出状态、来源与轮次辅助列。
- `GET /api/systems/{system_id}/extractions.xlsx?run_id={run_id}`：数据页仅保留原字段、值、重复记录与空表头，不追加来源、轮次、状态、行号等信息，账号密码不恢复。概览只显示系统名称及已保存 AI 摘要（保留分段），不包含状态和来源映射；可选 K8S 未提交则不导出。
- 两种导出所有表格单元格使用四边细边框，所有行固定24磅，自动换行但不自动增加行高。长命令、摘要仍完整存于单元格，可点选查看全文；JSON接口的来源和参数状态字段保持原样。

下载仅供人工阅读复核，不是监控平台导入文件。不重读材料、不调用 AI、不执行命令；无数据也返回包含暂无内容提示的概览，历史轮次可直接下载。两种接口均成功返回 XLSX 二进制、`Content-Disposition` 文件名及 `Cache-Control: private, no-store`。run_id、404和参数422与原JSON接口一致。Excel行列或单元格上限超限返回 `422 XLSX_EXPORT_LIMIT_EXCEEDED`，不静默截断；错误为JSON，前端使用blob下载时需解析错误blob。完整固定列及错误契约见[后端接口清单](backend-api-inventory.md)。

```bash
curl -OJ "http://192.168.70.86:9089/api/systems/5/monitor-commands.xlsx?run_id=14"
curl -OJ "http://192.168.70.86:9089/api/systems/5/extractions.xlsx?run_id=14"
```

## 调用方式

使用现有 `GET /api/systems/{system_id}/extractions?run_id={run_id}`。接口返回固定 Excel 清单的工作簿快照；没有独立的主机/程序实体接口，没有统一的 `hosts`、`programs` 数组，不通过 AI 识别或补齐表格值，也不自动关联主机与程序。审核报告中的 `fields` 是审核证据，AI `assets.summary.text` 是说明文字，两者都不能替代结构化资产台账。

- 可以使用项目页面服务地址，例如 `http://192.168.70.86:9089/api/systems`，页面服务代理 `/api` 至后端；也可访问实际开放的后端地址，端口以服务器 `.env` 为准。
- 浏览器/管理员读取本接口须先通过平台登录。普通外部集成凭证不允许访问原始材料提取接口；外部只读评分和正式资产数据请使用[纳管审核数据只读集成接口](review-data-integration.md)，不使用 AI 服务 API Key 作为平台凭证。
- 当前后端未配置跨域 CORS。其他应用的服务端可以请求；不同来源的浏览器页面应通过自己的服务端/同源代理调用，或由部署方另行配置 CORS。
- 接口只提供读取快照功能。表中账号、联系方式等可能是原值，调用方应按自身访问权限使用；OS 账号密码列已屏蔽。

## 读取顺序

1. 调用 `GET /api/systems`，取得 `id`、`domain`、`system_type`、`review_domain`、`display_name` 和 `latest_run_id`。可选 `domain=B|M|S`（S 包括 OS）、`review_domain=B|M|S|S-OS`、`system_type=应用系统|OS纳管`，多个条件取交集；目前没有分页。
2. 调用 `GET /api/systems/{id}/extractions?run_id={latest_run_id}` 固定轮次。省略 `run_id` 读取最新；响应包含该轮三个分类字段，名称结合系统对象读取。
3. 根据工作簿键和 Sheet 名选择数据，按 `headers` 的下标对应每行 `values`；不要写死列下标。系统 `id` 用于识别系统，`display_name` 用于展示，名称可能重复或改名。
4. 保存 `system_id`、`review_run_id`、工作簿 `source_run_id`、`status`、Sheet `name`、`row_number` 作为来源。轮次成功保存不等于审核通过，审核结论另读 Run.status；提取接口不会过滤未通过系统。
5. 查历史时先读 `GET /api/systems/{id}/runs`，使用轮次对象的 `id` 作为 `run_id`，不是 `run_no`。原始 ZIP 被移动时已持久化快照仍可读取，但重解析或证据预览需要原 ZIP。

BM/S 返回 `workbooks.interfaces`、`workbooks.assets`；提交可选容器清单时另有 `workbooks.k8s`。新版 BM 用 `8.资产配置管理/8.2 容器资产清单.xlsx`，S 用 `5.资产配置管理/5.2 容器资产清单.xlsx`。元数据、分页行及导出接口同样支持 S 域容器清单；上传轮次未提供可选表则省略该键，历史轮次保留。S-OS 返回 `workbooks.devices`、`workbooks.accounts`，设备工作表随轮次模板版本返回。新版「系统信息」用于异步生成概述，6.1 监控清单仅用于审核。

### 历史清单表头

`/extractions/metadata` 和 `/extractions/rows` 均接受可选参数 `header_view=original|current`，默认 `original`。信息提取页面默认请求 `current`，并可切换「原始表头」。调用方应将同一模式传给元数据及分页接口，继续按 `headers` 的下标读取 `values`。

可安全对齐的旧表会按新版列序返回，新增列值为 `null`。实际对齐的工作表元数据和分页结果附 `headers_projected: true`，页面据此显示「旧数据格式已兼容」。旧列中的示例标记会随行保存在 `is_sample`。多域查询在合并前对齐，搜索基于当前模式返回的字段值。旧 OS 单设备表及无法安全匹配的表继续提供原始表头。完整快照和 XLSX 下载始终读取原始数据。

## 字段映射

以下映射依据当前 BM/S V2.1 与 OS V1 模板的实际表头。接口保留表头换行、空白和全角括号，下表以 `<换行>` 表示换行。字段可能为空，不得用访问域名、系统名称或模块名猜测补齐主机信息。

| 目标信息 | 域 / 工作簿 / Sheet | 实际字段及含义 |
| --- | --- | --- |
| 主机汇总 | BM/S `assets` / `设备清单总览` | `主机名`、`所在清单`、`用途`、`设备`、`分区`、`配置`；没有独立 IP/端口列，避免与明细清单重复计数 |
| 物理主机 | BM/S `assets` / `物理主机清单` | `主机名`、`主机类型`、`业务网IPV4`、`VIP`、`承载网IP`、`存储网IP`、`登录端口`、`部署应用/模块`、`部署位置<换行>源码位置：/u01/` |
| 云主机 | BM/S `assets` / `云主机清单` | `名称` 是主机名称，地址、登录端口、应用模块和部署位置字段同上，另有 `规格`、`块存储` 等 |
| 数据库及特殊服务器 | BM/S `assets` / `数据库及特殊服务器` | `名称`、`主机类型`、`业务网IPV4`、`VIP`、`承载网IP`、`端口`、`登录端口`、`实例名`、`版本号`、`部署位置<换行>源码位置：/u01/`；业务端口与登录端口分开 |
| 中间件/程序 | BM/S `assets` / `中间件清单` | `中间件名称`、`版本`、`功能点`、`端口`、`JDK版本`、`启动命令`、`停止命令`、`日志路径`、`服务器`；Nginx、Keepalived 等按实际填写返回 |
| 文件系统/目录 | BM/S `assets` 或 OS `devices` / `文件系统规划` | `主机名/主机组`、`挂载点&目录`、`容量(GB)`、`用途说明`、`所属vg`、`lv名称` 等 |
| 规划账号 | BM/S `assets` 或 OS `devices` / `用户规划` | `主机名/主机组`、`帐号名`、`用户ID`、`主组名`、`组ID`、`关联组`、`路径目录`、`用途`；账号规划与实际账号区分 |
| 数据源 | BM/S `assets` / `数据库源清单` | `模块名`、`服务器`、`数据库用户`、`处理人`、`数据源配置文件位置` |
| 外部接口 | BM/S `interfaces` / `接口信息` | `接口名称`、`接口类型`、`接口用途`、`提供方`、`使用方`、`URL/地址`、`请求方法`、`输入参数（选填）`、`输出参数（选填）` |
| 容器服务 | BM/S 可选 `k8s` / `容器K8S资产清单` | `集群名称`、`命名空间`、`服务名称`、`是否启用`、`映射端口`、`镜像名称`、`镜像仓库`、`部署方式`、`副本数量`、`镜像版本` 等 |
| OS 交维设备 | OS `devices` / `交维设备清单` | `业务IP`、`管理IP（如有）`、`存储网IP`、`MDNC IP`、`登陆端口`、`操作系统类型及版本`、`所属应用模块`、`业务集群信息`；当前主表没有独立主机名列 |
| OS 实际账号 | OS `accounts` / `主机账号清单` | `主机名`、`主机IP`、`用户名`、`账号类型`、`用途`、责任人及联系方式；密码列已删除 |
| 网络映射 | BM/S `assets` 或 OS `devices` / `网络映射关系` | `IP网段`、`MDCN网映射地址`，不自动展开为主机地址 |

程序路径的含义必须区分：当前“中间件清单”没有独立安装路径列，`日志路径` 不是安装路径；主机表的部署位置是该行填报的应用/源码位置；文件系统挂载目录、用户目录、数据源配置文件位置也不能一律当作程序目录。缺独立字段时保留缺失，不从启停命令或 AI 概述推断。

OS 没有独立程序清单；主机名称可读取其账号表或规划表的实际值，但这些表不保证完整覆盖设备，后端也不做关联。BM/S `系统信息` 纳入 AI 概述而不返回普通 Sheet；`填写说明` 返回但不应作为资产。BM/S 后台账号管理中的其他文档不通过本接口提取。

## 返回结构与状态

标准清单提取器允许上传 ZIP 中单个成员解压后最大 100 MiB、全部成员解压后累计最大 500 MiB，成员数最多 5000。大小统计包括不参与清单提取的 DOCX/PDF 等文档；超过限制会返回 `ARCHIVE_EXPANSION_LIMIT`。这与上传 ZIP 文件本身的大小限制独立。修改代码上限并重启后端后，既有提取失败快照不会自动修复，需要重新提交材料或执行历史回填。

响应顶层：`system_id`、`review_run_id`、`run_no`、`workbooks`。每个工作簿含 `status`、`source_run_id`、`source_file`、`sheets`、`changes`、`error`，`assets` 有额外 `summary`。`source_file` 是模板相对路径而非服务器绝对路径。

| 工作簿状态 | 含义与处理建议 |
| --- | --- |
| `ready` | 本轮读取成功，可读 `sheets`；不保证审核合格或每表有真实数据 |
| `inherited` | 本轮缺表，使用旧轮快照，保留 `source_run_id` |
| `stale` | 本轮解析失败/无法唯一匹配等，返回历史数据并附 `error`；不要当成本轮新数据 |
| `missing` | 没有可用快照，`sheets` 为空；旧轮未生成快照也可能是此状态，不能断言原 ZIP 无表 |
| `failed` / `ambiguous` | 失败/多个匹配文件且无可用历史，检查 `error.code/message`，不要当作资产已清空 |

`headers` 有序，允许 null、重复表头和换行；每行有原 Excel `row_number` 和相应 `values` 数组，全空行跳过。值可为字符串、数字、布尔值或 null；日期/时间转为 ISO 字符串；无缓存结果的公式为 `{"formula":"=...","cached":false}`，不能作为有效 IP/端口，也不应直接执行。OS 账号表密码列删除，公式和批注清除，密码不会进入快照或变化比较；原上传 ZIP 保留原文件。

普通资产、接口、OS 设备/账号工作表保留非空示例、说明行和重复记录，仅 K8S 过滤定义中的分组/示例行。导入真实资产时调用方需过滤示例并验证内容。`row_number` 仅用于定位某轮原行；重排序会变，同名主机/接口/程序允许存在，不能仅用名称或行号做跨轮实体身份。

### 系统拓扑图

B/M/S 的资产配置管理检查要求在 `8.1` 或 `5.1` 系统资产表的「系统拓扑图」工作表中嵌入至少一张本系统的图片。支持插入到工作表的 PNG、JPEG、GIF 和 WebP 图片，每张最多 12 MiB、2400 万像素，最多展示 8 张不同图片。请替换随包附带的示例图。空表、图名、外链或其他工作表中的图片均无法满足该关键项。程序在审核中校验图片存在和可读取性。

`GET /api/systems/{system_id}/extractions/metadata` 的「系统拓扑图」工作表可附带 `images`，条目包含 `id`、`media_type`、`width`、`height`。合并范围时，条目还带 `source_review_domain` 和 `source_run_id`。单轮范围使用资产工作簿的 `source_run_id`。前端按工作表显示图片，支持按来源域查看和点击放大。

```http
GET /api/systems/{system_id}/runs/{source_run_id}/extractions/topology/{image_id}
```

图片接口返回经过类型校验的原始图片，要求该图在指定系统的来源轮次中登记。启用材料脱敏时，元数据回传 `image_preview_restricted: true`，图片接口返回 `403 TOPOLOGY_PREVIEW_RESTRICTED`。原始 ZIP 不可用时返回 `404 TOPOLOGY_ARCHIVE_MISSING`。新处理的提取快照保存图片描述，已保存的旧审核结论继续按当时结果展示。

`changes` 包含 `status`（baseline/unchanged/changed/unavailable）、`from_run_id` 及 `added`、`removed`、`changed`，后三者都是 **Sheet 名数组**，不是主机/程序变化列表，也没有单元格差异。重排数据行不算变化，重复行数量或表头变化算变化；资产系统信息即使不返回普通表也可能出现在变化中，仅修改 OS 密码不算变化。需要行级同步时保存快照自行比较。

本轮缺接口/资产/OS清单时可继承历史，解析失败时可回退为 stale；旧轮数据不改写。K8S 例外：本轮未提交时不返回该键，无上传的人工确认轮次可继承。不能因缺键/不可用状态就删除下游旧数据。

当前 GET 不支持 IP、程序名、Sheet 筛选、分页、跨系统批量查询或 webhook，返回指定轮次完整快照。响应带 `Cache-Control: no-store`。外部应用可使用超时和受控并发，按 `(system_id, review_run_id)` 保存轮次；表格不随 AI 摘要生成变化，摘要状态/文字在同轮可能变化。只读取结构化资产时无需等待摘要完成。

## 错误与示例

HTTP `404`：`{"detail":{"code":"SYSTEM_NOT_FOUND"或"REVIEW_RUN_NOT_FOUND","message":"..."}}`；`run_id` 非正整数等校验失败返回 `422`；数据库/服务异常可返回 `500`，不保证 JSON 错误格式。HTTP `200` 仍需判断工作簿状态。具体响应示例见接口清单的标准清单信息提取章节。

```bash
curl "http://192.168.70.86:9089/api/systems"
curl "http://192.168.70.86:9089/api/systems/5/extractions"
curl "http://192.168.70.86:9089/api/systems/5/extractions?run_id=14"
```

以下 Python 例子读取主机/程序字段，不做示例过滤、类型校验或去重。`requests` 是调用方示例依赖，不是新增的后端依赖。为保留空/重复表头，每行用字段和值的有序二元组表示，不直接用 `dict(zip(...))`：

```python
import requests

base_url = "http://192.168.70.86:9089"

def get_json(path, params=None):
    response = requests.get(base_url + path, params=params, timeout=(5, 60))
    response.raise_for_status()
    return response.json()

system = next(item for item in get_json("/api/systems")["items"] if item["id"] == 5)
if system["latest_run_id"] is None:
    raise RuntimeError("该系统还没有审核轮次")
payload = get_json(
    f"/api/systems/{system['id']}/extractions",
    params={"run_id": system["latest_run_id"]},
)
kind = "devices" if system["review_domain"] == "S-OS" else "assets"
workbook = payload["workbooks"].get(kind)
if workbook and workbook["status"] in {"ready", "inherited", "stale"}:
    names = {"物理主机清单", "云主机清单", "数据库及特殊服务器", "交维设备清单", "中间件清单"}
    for sheet in workbook["sheets"]:
        if sheet["name"] not in names:
            continue
        for row in sheet["rows"]:
            fields = [
                (header, row["values"][index] if index < len(row["values"]) else None)
                for index, header in enumerate(sheet["headers"])
            ]
            print(system["display_name"], payload["review_run_id"],
                  workbook["source_run_id"], workbook["status"],
                  sheet["name"], row["row_number"], fields)
```
