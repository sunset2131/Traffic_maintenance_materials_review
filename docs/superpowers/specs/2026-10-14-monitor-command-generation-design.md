# 监控命令参考生成设计

## 意图

更新时间：2026-10-14

状态：方案已实施；线上可用性以已部署后端版本为准，API 契约见后端接口清单。

为内网监控平台提供按审核轮次读取标准资产提取快照并生成监控命令参考的后端接口。调用方可以把命令配置到被监控服务器本机执行，或放在其他机器上对目标主机、端口和 HTTP 接口进行拨测。

命令根据已提取的数据动态填值；数据不完整时仍返回带明确待填参数的参考命令。每项同时提供 Bash 与 PowerShell 版本。该功能仅生成命令，不在审核服务或内网平台后端自动执行命令。

已确认的边界：主机存活使用 ICMP，未收到响应直接输出 `ERROR`；OS 主机仅使用交维设备清单；业务端口归入“中间件/业务”，不保留独立“端口”类别；主机清单的 `登录端口/登陆端口` 归入“主机”作为管理端口拨测；中间件以端口拨测为主，进程检查为补充，覆盖 Hadoop、Apache、Codis、ZooKeeper、Storm、BES、Tomcat 等产品。后端只生成命令，不执行命令。

## 成功标准

- 调用方可按系统及审核轮次获取分类后的监控项和双 Shell 命令。
- 命令只使用标准工作簿中有明确语义的字段；数据来源和原始行可追溯。
- 缺字段时仍返回语法安全、占位符醒目的参考命令及缺失参数清单，不猜测资产配置。
- 命令输出格式统一、可由监控平台解析；命令失败返回 `ERROR` 并以非零退出。
- 不执行材料内容，不从账号表取密码，不依赖 AI 或新第三方 Python 包；URL 已含的凭据/令牌不新增屏蔽策略，按用户决定保留现有行为。

## 非目标

- 在目标机或本服务上运行监控命令、SSH 登录目标机、保存凭据或配置告警。
- 从自然语言、AI 摘要、审核报告、启动/停止命令、日志路径、程序目录等间接推断监控目标。
- 自动创建主机/中间件实体、跨表猜测关联关系、去重或更改现有信息提取接口。
- 代替监控平台设置阈值、排期、重试、权限和命令执行策略。
- 在首版中提供 Oracle/MySQL 等依赖数据库凭据的查询型健康检查。

## 当前数据来源

使用本项目已保存的工作簿快照，不在命令接口请求时重读 ZIP，也不等待 AI 资产概述。与现有提取接口相同，默认选择最新审核轮次，可用 `run_id` 固定历史轮次；响应使用实际 `review_run_id` 和 `run_no`。

读取接口不新增数据库表、迁移、后台队列或生成结果存储，不参与审核、评分、通知或摘要生成。读取时不得写入任何轮次数据。OS 的 6.1 监控清单仍然只参与审核，不扩大提取范围。

- BM/S `assets`：`物理主机清单`、`云主机清单`、`数据库及特殊服务器`、`中间件清单`、`文件系统规划`；BM 可选 `k8s`：具有 `集群名称`、`命名空间`、`服务名称` 表头的工作表。
- BM/S `interfaces`：`接口信息`。
- OS `devices`：`交维设备清单`、`文件系统规划`。OS `accounts` 不参与命令生成；主机账号清单只作为已有信息提取接口的数据，不作为主机资产来源。
- 只从明确主机/IP/端口/挂载点/URL/命名空间/服务名称列取值。模板说明、`系统信息` AI 摘要、备注中的零散内容、程序启停命令和日志路径不用于生成命令。
- 工作簿状态为 `ready`、`inherited`、`stale` 且存在可用 Sheet 快照时可生成；每个监控项标出提取状态及原始 `source_run_id`。`stale` 数据会明确提示其为旧快照，不伪装成新轮数据。无可用快照时不虚构资产项。
- 保留来源行，不因相同行或重复主机名合并监控项；示例/模板值、无效 IP/端口/URL 和公式占位对象不得作为真实目标值。

有效来源记录缺字段时生成待填模板；全空行、说明行和可以确定的模板示例行不生成。只按明确标记（例如首列 `【示例】`）识别示例行，不通过名称包含“示例”等全文模糊匹配删行。无法证明为示例但参数无效的记录保留模板和原因，不声称自动识别所有垃圾数据。

固定同轮快照、同一 `generator_version` 时输出确定。旧快照不会改变，但模板升级后重新请求历史轮次可能得到新版命令；需要保留旧命令的调用方应自行存档。项目行号不是跨轮资产身份，不提供命令行级变更比较。

## 分类与监控项

响应固定返回以下分类，空类别的 `items` 为空数组：

分类顺序固定为 `host`、`disk`、`database`、`middleware_business`、`interface`、`container`；不存在独立 `port` 类别。一条检查只属于一个类别：数据库记录的服务端口归 `database`，登录端口归 `host`，中间件端口归 `middleware_business`；接口 URL 不另复制成主机或通用 TCP 项。

后端只负责生成命令，不负责创建、保存、执行或管理监控指标。一个 item 对应一条命令和一个状态/数值输出；一个目标可以派生多个独立 item。TCP 目标派生状态与耗时两个 item；磁盘目标派生总量、可用量、使用率三个 item；接口 URL 派生状态和耗时两个 item；中间件端口和进程检查各自是 item。调用方自行选择、执行和管理命令。

`check_type` 固定使用 `icmp_alive`、`tcp_connect_status`、`tcp_connect_latency_ms`、`process_exists`、`disk_total_bytes`、`disk_free_bytes`、`disk_used_percent`、`http_status`、`http_latency_ms`、`k8s_service_ready`。每项每种 Shell 只有一个 `command`，且该命令只输出该项对应的一个指标。

| Key | 名称 | 监控项与输入来源 | 执行位置 |
| --- | --- | --- | --- |
| `host` | 主机 | ICMP 存活；主机登录端口 TCP 连通及耗时 | ICMP/TCP 远程拨测 |
| `disk` | 磁盘 | 文件系统规划中的明确挂载点/目录，分别生成总量、可用量和使用率命令 | 被监控主机本机 |
| `database` | 数据库 | “数据库及特殊服务器”表中明确填写的服务端口 TCP 状态及耗时；不代表数据库协议级检查 | 监控机远程拨测 |
| `middleware_business` | 中间件/业务 | 中间件清单中明确填写的端口拨测，以及可识别中间件的本机进程检查 | 进程为被监控主机本机；端口为远程 |
| `interface` | 接口 | 接口清单中有效的 HTTP/HTTPS URL，分别生成状态和响应耗时命令 | 监控机远程拨测 |
| `container` | 容器 | BM 可选 K8S 清单中的明确命名空间与服务名，检查 Kubernetes Service 是否存在就绪 Endpoint | 具备正确 kubeconfig/context 权限的监控机 |

### 生成规则

- `host` 对每一个显式有效 IP 字段分别生成 ICMP 存活命令；未收到 ICMP 响应直接输出 `ERROR`。该结果仅表示 ICMP 拨测失败，不推断机器一定宕机。不对业务网、VIP、承载网、存储网等地址设优先级、不合并；没有有效 IP 时才使用该行显式的单个合法主机名。OS 主机只从交维设备清单生成，不使用主机账号清单。主机表有登录端口时，对该行每个有效地址分别生成管理端口 TCP 拨测；不使用 22/3389 等默认值。不得把 URL 主机、系统名或访问网站域名当资产地址。
- IP、端口分别验证；主机名只允许主机字段中的单个合法 DNS 名，不解析 URL、路径、命令或带分隔符的列表。包含多个地址或无法确认类型的单元格不拆分，返回占位模板和 invalid/missing reason。
- `disk` 对每个实际文件系统记录生成本机采集命令。`主机名/主机组` 可保留为来源标识；语法看起来像主机名并不能证明不是主机组，无法明确唯一绑定时将 `host_binding` 列入缺失参数。未填写挂载点时仍生成模板并列出 `mount_point` 缺失。分别生成总量、可用量、使用率的三个指标命令，成功时仅输出数值；不内置使用率阈值。
- `database` 首版不按数据库类型调用客户端，也不使用表内数据库用户字段。字段不足时使用 `__FILL_HOST__`、`__FILL_PORT__` 等占位符，仍可作为通用 TCP 参考命令。
- `middleware_business` 不执行或复制清单中的启动/停止命令。业务端口来自中间件清单的 `端口` 列，不从主机名、登录端口、系统介绍或常见端口号推断；每个明确有效端口与同一行 `服务器` 唯一对应的地址生成远程 TCP 拨测。中间件产品名覆盖 Hadoop、Apache、Codis、ZooKeeper、Storm、BES、Tomcat 等；产品记录只要明确填有服务器和端口，即生成端口拨测，不依赖产品进程识别。另为可安全识别的产品生成本机进程检查；映射不明确或产品名有歧义时返回带 `__FILL_PROCESS_NAME__` 的进程模板，不把通用 `java` 进程存在视为 Hadoop、ZooKeeper、Storm、Tomcat 等产品健康。若 `服务器` 为单个合法主机/IP，作为本机执行目标绑定；服务器缺失、为主机组或含多个地址时生成未绑定本机模板并列出 `host_binding`。不从日志路径或源码/部署位置构造进程检查。
- `interface` 只接受 URL scheme 为 HTTP/HTTPS 且 host 有效的地址。缺失/无效 URL 返回参考项和 `url` 缺失/无效原因，命令使用 `__FILL_URL__`。
- `container` 使用工作表明确服务名查询 Service 的就绪端点；不假设 Pod label、Deployment 名称。不把工作表中的集群名称当成 kubeconfig context；由于模板没有明确的 context 字段，每条 K8S 命令均使用 `__FILL_KUBECONFIG_CONTEXT__` 占位，缺少 context 时 readiness 为 `template`。缺 namespace/service 时也使用占位，并标出 `kubectl` 与 kubeconfig 依赖。没有可用 K8S 快照时类别为空；`stale/inherited` 快照可生成但须保留来源状态，不能当作本轮新解析数据。
- 对 OS 主机与 BM/S 资产表只依赖各自清单明确字段；不把 OS 账号表里的账号或联系方式写进命令。
- 每条记录按可审计的来源行生成；若来源记录有同样目标，则照样保留，不跨行合并。

### 字段解释的实现默认值

- 主机多地址：一个来源行的每个有效 IP 分别生成一个 host item，item 标出地址字段名；不做优先级选择，避免网段用途不同而误测。管理端口同样按地址分别生成，不与中间件/数据库端口合并。
- 远程端口/数据库拨测：一般业务端口来自中间件清单，归入 `middleware_business`；数据库表的明确服务端口与每个有效主机地址组合，归入 `database`。中间件项仅使用该行 `服务器` 单元格能唯一解析出的主机/IP 与该行端口；不跨行或跨表猜测关联。单元格自身含多个地址或无法唯一解释时不拆分，返回带待填参数的模板并标明缺失/无效字段。每项标出地址和端口的来源表头。
- 本机监控绑定：磁盘和中间件命令本身在本机执行。只有来源字段能唯一确认一个主机时才在 `target.host` 绑定；host group/多地址/缺值不拆分，标 `host_binding` 缺失并返回可编辑的本机参考命令。
- K8S context：清单集群名仅作为展示元数据，不能证明它等于 kubectl context；在模板没有显式 context 字段时总用待填 context，不使用 ambient current-context，以免误查错集群。

- TCP 拨测目标派生两个 item：`tcp_connect_status` 命令输出 `OK`/`ERROR`，`tcp_connect_latency_ms` 命令输出毫秒数/`ERROR`。两项可由调用方分别选择和执行，不要求同时运行，也不能假定两次执行结果相同。
- 文件系统规划无法唯一绑定主机时仍返回本机磁盘参考模板，并标记 `host_binding` 待填；不会因为无法跨表关联而丢弃磁盘项。

### 模板字段白名单

| 工作簿/工作表 | 地址和主机字段 | 端口或目录字段 |
| --- | --- | --- |
| BM/S assets / 物理主机清单 | 主机名、VIP、业务网IPV4、承载网IP、存储网IP | 登录端口（管理端口，不是业务端口） |
| BM/S assets / 云主机清单 | 名称、VIP、业务网IPV4、承载网IP、存储网IP | 登录端口 |
| BM/S assets / 数据库及特殊服务器 | 名称、VIP、业务网IPV4、承载网IP | 端口（服务）、登录端口（管理） |
| BM/S assets / 中间件清单 | 服务器、中间件名称 | 端口 |
| BM/S assets 或 OS devices / 文件系统规划 | 主机名/主机组 | 挂载点&目录 |
| OS devices / 交维设备清单 | 业务IP、管理IP（如有）、存储网IP、MDNC IP/MDCN IP；主表没有独立主机名列 | 登陆端口 |
| BM/S interfaces / 接口信息 | URL/地址、接口名称 | 请求方法仅用于说明，不按原值自动执行 |
| BM k8s / 可识别工作表 | 集群名称仅展示、命名空间、服务名称 | 是否启用用于提示；映射端口不证明有可从监控机直达的地址 |

**实现默认：** 表头仅归一化换行/空白，并用明确的别名映射匹配，不模糊全文查找。重复必要表头值一致时取最左列并保留来源；冲突时模板化，不静默覆盖。IP 必须是单个有效字面量，DNS 名仅用于明确主机/服务器字段；布尔、控制字符、公式对象不当作参数。端口仅接受整数 1..65535（含值为整数的 Excel 数值），不根据 8080、6379 等端口号猜产品。单元格里的多端口列表、范围或多个地址首版不拆分，返回 `ambiguous/invalid` 原因及待填模板；不同列中的地址照常分别生成。

OS 交维设备清单中的 `外接存储IP（如有使用需填写）` 属于另一设备，不当作该行主机的地址；`存储网IP` 则是主机自身地址，应参与主机拨测。主机行有实际内容但登录端口未填时返回待填管理端口参考；没有有效 IP/主机名时返回待填 host，不猜默认地址。未知字段在 `target` 中省略，不用占位值冒充已提取值。

### 中间件进程映射

产品不在映射表也可以生成 TCP 命令；进程映射仅为可审查静态规则，不能成为业务端口生成的前提。首版覆盖以下产品族，但不保证每种角色都能自动确定进程标识：

| 产品 | 进程检查原则 |
| --- | --- |
| Nginx/OpenResty、Redis、Keepalived | 使用产品特定可执行标识，两平台分别维护；没有可靠平台映射则返回模板 |
| Apache HTTP Server | 明确 HTTP Server/httpd 才选择对应可执行标识；单独 Apache 不猜产品 |
| Tomcat | 使用明确 JVM 主类，例如 org.apache.catalina.startup.Bootstrap；apache-tomcat-版本识别为 Tomcat，不能优先误判为 Apache HTTP Server |
| Hadoop | 角色明确到 NameNode/DataNode 等时匹配对应受审查 JVM 标识；只有 Hadoop 名称时模板化，不要求每台机运行所有角色 |
| Codis | 明确 codis-server/proxy/dashboard 时选择对应标识；未明确角色时模板化 |
| ZooKeeper、Storm | 仅在清单名称明确服务器模式/角色且存在可靠规则时选择 JVM 标识；否则模板化 |
| BES、其他未知程序 | 没有可靠产品/版本映射时仍返回 TCP 命令和待填进程模板 |

Bash 可用进程列表的固定字符串和边界匹配，PowerShell 可用 CIM 读取可执行名和命令行的明确 JVM 主类。匹配须排除检查脚本自身，不使用清单提供的正则，不因任意 Java 进程存在返回 OK。多个同类实例无法区分时说明只检查组件进程存在，不宣称验证某个具体实例。

### 双平台磁盘路径

**实现默认：** Bash 查询 Linux 本机绝对路径所在文件系统，PowerShell 查询 Windows 绝对路径/卷路径所在文件系统。两种路径不自动互译：/u01 不是 C:\u01；只填 Linux 路径时 Bash 可以 ready，PowerShell 标 mount_point 待填，反之亦然。路径不存在或无法定位卷时返回 ERROR，不回落到其他磁盘。

监控值为目标文件系统总量/可用量/使用率，不是目录文件大小；清单容量(GB)不是实测值，不直接返回。使用率计算统一为 (total-free)/total*100，单位 bytes/percent，数值格式不随系统语言改变，不混用 df 默认百分比口径。程序安装路径、日志路径、用户目录不自动当磁盘挂载点。

## 命令行为与安全

- 每个监控项同时返回 `bash` 与 `powershell` 命令，即使某一平台尚未填参数。Bash 面向 Linux；PowerShell 面向 Windows。远程拨测只测试网络可达性，不等同于 SSH 远程采集主机内部指标。
- 每个 Shell 命令标注执行位置、目标、依赖工具、参数缺失项、输出格式及命令状态 (`ready` 或 `template`)。已知值安全地作为字面量参数编码；PowerShell 字符串按单引号规则转义，Bash 参数按 POSIX shell 引用。占位符为固定常量，不直接拼接任意工作簿文本。
- 仅允许从白名单字段生成命令。所有资产值都视为不可信输入；不使用 `eval`、动态正则、命令替换执行或原始命令拼接。材料中的任何脚本/命令不会被执行。
- ICMP、TCP 状态、中间件进程及 HTTP 状态命令只输出 `OK` 或 `ERROR`；TCP 和 HTTP 耗时命令只输出非负毫秒数或 `ERROR`。磁盘总量、可用量命令输出非负整数，使用率命令输出 0..100 数值，失败输出 `ERROR`。容器就绪检查只输出 `OK` 或 `ERROR`。每条命令 stdout 只有一行，成功退出 0，失败非零退出；详细诊断可写 stderr，不能仅写 stderr 使平台读不到失败状态。
- HTTP 默认使用安全的 `GET` 进行可达性检查，以 2xx 作为状态命令的 `OK`；其他状态码为 `ERROR`，不假设特定业务路径一定返回 200。若接口清单请求方法为 `POST`、`PUT`、`PATCH`、`DELETE` 等，不自动构造请求体或执行原方法，生成的项目带 `HTTP_METHOD_NOT_TESTED` 警告；请求有连接和总超时，不下载/打印响应正文。
- 命令是给受信任内网监控平台配置的参考，并非沙箱。接口调用方仍须展示命令、审核目标并按自身最小权限执行。

**实现默认值：** Bash 模板面向 Linux Bash 4+，PowerShell 模板兼容 Windows PowerShell 5.1+；依赖位于命令实际执行端，而非目标远程主机。网络检查默认 5 秒超时；HTTP 不跟随重定向、不关闭 TLS 校验、不打印响应正文，非 2xx 或网络错误时状态/耗时命令都输出 `ERROR`。命令仅在外部执行时才产生指标，GET 响应不包含运行结果。正常 HTTP GET 也不能保证第三方接口没有不规范的副作用。

每个 Shell 分别标注 `readiness` 和 `missing_parameters`，不能因为 Bash 的路径能直接填入就把 PowerShell 标为 ready。item 层缺项为两种 Shell 的并集，两者均 ready 时 item 才 ready；调用方使用所选 Shell 的状态判断即可。ready 仅表示参数齐全，不表示目标可达、依赖已安装或审核通过。待填模板只由状态和参数列表提示配置者，首版不要求脚本额外执行占位符检查；误执行未填模板的输出不是有效资产监控结果。

K8S **实现默认值：** 读取 Service 的 EndpointSlice，显式使用待填 context 和 namespace，以标准 `kubernetes.io/service-name` 标签匹配服务，只在查询成功且至少存在一个 `ready=true` 地址时输出 OK；命令失败或无就绪地址输出 ERROR。不把空输出当成功。明确禁用的服务不生成检查，启用状态不明确时保留模板提示；不把清单集群名或映射端口猜成 context 或可直接拨测的 host:port。

## API 契约

新增独立接口，不改变现有信息提取响应：

`GET /api/systems/{system_id}/monitor-commands?run_id={run_id}`

- `run_id` 可选且必须为正整数；省略时按现有信息提取接口的逻辑选最新轮次。
- 成功返回 HTTP 200 和 `Cache-Control: no-store`。系统不存在返回现有风格 `404 SYSTEM_NOT_FOUND`；系统下轮次不存在返回 `404 REVIEW_RUN_NOT_FOUND`；参数校验仍由 FastAPI 返回 `422`。
- 不新增鉴权或 CORS 行为，不提供批量查询、分页、执行接口或缓存策略。

系统尚无最新轮次也返回 `404 REVIEW_RUN_NOT_FOUND`。轮次有记录但提取数据不可用时返回 200 和空类别，顶层 `workbook_states` 保留各来源工作簿的 `status/source_run_id/error`；不虚构资产、不在 GET 中自动回填。六类始终存在；下面示例只展开中间件/业务项，其他类用空数组表示。按来源顺序返回，不悄悄截断，也不调用任何外部网络。

响应结构：

```json
{
  "system_id": 5,
  "review_run_id": 14,
  "run_no": 3,
  "generator_version": "monitor-commands-v1",
  "workbook_states": {"assets": {"status": "ready", "source_run_id": 14, "error": null}},
  "categories": [
    {"key": "host", "name": "主机", "items": []},
    {"key": "disk", "name": "磁盘", "items": []},
    {"key": "database", "name": "数据库", "items": []},
    {
      "key": "middleware_business",
      "name": "中间件/业务",
      "items": [
        {
          "item_id": "middleware_business:assets:2:2:tcp_connect_status:8:3",
          "title": "Tomcat 中间件端口连通状态",
          "check_type": "tcp_connect_status",
          "target": {"host": "10.0.0.8", "port": 8088},
          "readiness": "ready",
          "missing_parameters": [],
          "source": {
            "workbook": "assets",
            "sheet_index": 2,
            "fields": [{"name": "服务器", "column_index": 8}, {"name": "端口", "column_index": 3}],
            "source_run_id": 14,
            "extraction_status": "ready",
            "sheet": "中间件清单",
            "row_number": 2
          },
          "commands": {
            "bash": {
              "execution": "remote",
              "readiness": "ready",
              "missing_parameters": [],
              "command": "<完整 Bash 状态命令>",
              "dependencies": ["bash", "timeout", "date"],
              "output": {"type": "status", "success": "OK", "failure": "ERROR"}
            },
            "powershell": {
              "execution": "remote",
              "readiness": "ready",
              "missing_parameters": [],
              "command": "<完整 PowerShell 状态命令>",
              "dependencies": ["PowerShell", ".NET TcpClient"],
              "output": {"type": "status", "success": "OK", "failure": "ERROR"}
            }
          }
        }, {
        "item_id": "middleware_business:assets:2:2:tcp_connect_latency_ms:8:3",
        "title": "Tomcat 中间件端口连接耗时",
        "check_type": "tcp_connect_latency_ms",
        "target": {"host": "10.0.0.8", "port": 8088},
        "readiness": "ready",
        "missing_parameters": [],
        "source": {"workbook": "assets", "source_run_id": 14, "extraction_status": "ready", "sheet": "中间件清单", "sheet_index": 2, "row_number": 2, "fields": [{"name": "服务器", "column_index": 8}, {"name": "端口", "column_index": 3}]},
        "commands": {
          "bash": {"execution": "remote", "readiness": "ready", "missing_parameters": [], "command": "<完整 Bash 耗时命令>", "dependencies": ["bash", "timeout", "date"], "output": {"type": "number", "unit": "ms", "failure": "ERROR"}},
          "powershell": {"execution": "remote", "readiness": "ready", "missing_parameters": [], "command": "<完整 PowerShell 耗时命令>", "dependencies": ["PowerShell", ".NET TcpClient"], "output": {"type": "number", "unit": "ms", "failure": "ERROR"}}
        }
      }]
    },
    {"key": "interface", "name": "接口", "items": []},
    {"key": "container", "name": "容器", "items": []}
  ]
}
```

`readiness` 是 `ready`（执行目标及命令参数齐全）或 `template`（存在一个或多个待填占位符，或本机命令无法绑定到唯一主机）。来源包含当前工作簿键、原始 `source_run_id`、提取状态、Sheet 与行号。`target` 只包含可安全确认的目标值；未知字段可省略，不用空串伪造。`source.fields` 标出用于目标参数的原始表头和下标。命令描述为普通文本，仅供调用方展示和在受控平台配置；调用方不应通过直接字符串拼接用户输入替换占位符。

item 的边界是同一个来源目标的一个检查类型/指标，不是资产实体，也不是平台上持久化的监控项。来源 `fields` 保留原表头和零基列下标，`sheet_index` 为零基 Sheet 下标，`row_number` 为 Excel 一基行号。`item_id` 用类别、工作簿键、Sheet 下标、行号、check_type、目标地址列下标及端口/目录列下标组合；无对应列使用固定 missing 标记。示例 item_id 尾部 `8:3` 为地址列及端口列，确保同一行多地址生成项不会冲突。同轮同版本唯一且稳定，不是跨轮资产 ID。

`missing_parameters` 元素为 `{name, placeholder, reason}`，reason 为 missing/invalid/ambiguous/platform_mismatch/unsupported_mapping 之一；本机执行位置未绑定时 host_binding 的 placeholder 可以为 null，因为不是命令中的网络参数。`output` 为 status 或 number，数值类注明 ms/bytes/percent；每个 Shell 的字段一致，均只有一个 `command`。模板示例中的描述字符串仅是说明，实际响应须是完整脚本。

实施时 item 增加 `warnings` 数组，元素为 `{code, message}`，用于 STALE_SOURCE、HOST_BINDING_UNRESOLVED、PROCESS_INSTANCE_UNRESOLVED、HTTP_METHOD_NOT_TESTED 等说明，不改变指标输出。`execution=local` 指被监控主机本机，remote 指监控执行端，容器使用 kubeconfig 表示有指定集群上下文的执行端；不是本后端自动执行。

## 测试验收

- 单元测试覆盖 BM、S、OS 各域清单解析、各分类及 source 行号、两种 Shell、继承和 stale 来源、重复记录保留、无快照/空表、字段缺失占位、非法/示例值过滤、公式对象拒绝。
- 安全测试覆盖主机名、URL、路径、程序名含引号/分号/命令替换等输入；证明所有值经校验/引用，输出不会把材料中的启停命令拼入或执行。
- 命令模板测试断言成功/失败输出契约、超时、退出码、磁盘数值格式、HTTP 状态和耗时、容器 Endpoint 判断，以及 PowerShell/Bash 命令文本转义。
- 路由测试覆盖最新轮次、指定历史轮次、404、422、Cache-Control；确认现有 extraction JSON 不变。
- 在没有 Linux/Windows 目标机的开发环境中，只做文本/结构测试；文档明确提供在目标平台做人工 smoke test 的建议，不以本机执行生成命令替代集成验证。
- 可用 Bash/PowerShell 环境中，以受控 fixture 或工具替身验证单行 stdout、失败退出码、单位、超时和进程误匹配；不访问真实材料中的内网地址。没有某平台时如实报告未验证，文本断言不能替代运行验证。
- 校验六类顺序、各 item 的 check_type、状态/耗时分离、来源列及 item_id 唯一性，OS 账号和 6.1 不参与，磁盘平台路径独立，接口示例 JSON 可解析；读取前后快照保持不变。

## 留给实现者的决定

- 合理拆分生成器与 HTTP 路由；复用现有轮次选择和工作簿快照，不复用 AI 摘要生成。
- 将分类/输出契约和请求示例补进后端 API 清单及外部提取对接文档。
- 将可识别中间件名到进程名的映射保持为小型、可测的静态白名单；未知程序保留 PowerShell/Bash 待填模板。
- 任何无法无歧义解释的字段都返回缺失/无效原因和模板，不擅自推断。

实现限于后端参考命令生成与 API 文档，不修改前端、数据库或提取快照，不提交或推送。无需为该功能增加新依赖或 localinstall 运行环境；本文记录设计边界，接口字段以 [后端 API 清单](../../backend-api-inventory.md) 和 [提取数据对接指南](../../workbook-extraction-integration.md) 为准。上述明确标记的实现默认值属于设计者的建议，不应误写为用户曾逐一确认。
