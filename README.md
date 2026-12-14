# 纳管材料预审平台

> **当前使用边界（R3 开发态）**：当前源码为 R3 开发态，只在本地隔离环境用双模拟（模拟 GOC 门户、模拟 AIOS）验证软件行为；真实 GOC、真实 AIOS、现场 Nginx 与 PostgreSQL 均未验收，本地结果不构成正式交付，也不宣称真实现场通过。试审、投递与上传材料（含脱敏材料）等操作为业务介绍或将来事项，须待接入真实 AIOS 并经现场验收后进行；当前一律不执行。已交付的 R2 未接 AIOS，也不满足 AIOS 要求；R2 环境在未隔离模型直连出口与后台外发任务（审核、摘要、预填、通知、试调）时保持停服，不启动。

交维人员按系统和材料域提交 ZIP，平台逐项检查材料、标出缺失内容和原文出处，生成整改清单与可下载的审核报告。整改后可以只复审未通过项，并从新报告追溯到提供证据的历史轮次。

**预审的依据是提交的材料。** 平台不会登录被审主机验证运行状态，也不会执行生成的监控命令。正式交维仍需现场验收。

[首次预审](#首次预审) · [Linux 容器部署](#linux-容器部署) · [Windows 启动](#windows-启动) · [连接文档服务](#连接文档服务) · [故障排查](#故障排查) · [接口接入](#接口接入) · [开发与测试](#开发与测试) · [文档索引](#文档索引)

## 首次预审

1. **下载模板。** 在工作台选择「下载纳管材料模板」，按所属域准备目录和工作簿。保留模板中的文件名、工作表名和表头。
2. **选择系统。** 新建系统时填写系统名称及负责人信息（姓名、邮箱、联系电话）。已有同名系统时先核对登记簿，避免把同一系统建成两条记录。
3. **上传 ZIP。** 普通材料包校验通过后自动入队。若出现旧版 Office 文件清单，先决定是否跳过。上传进度达到 100% 只表示文件传输结束。
4. **核对结论。** 打开报告，按检查项查看缺失字段、证据原句和整改建议。可下载 PDF、XLSX 报告，或查看原始 JSON。
5. **提交整改。** 基于该材料域的最新轮次发起复审。平台重新审核未通过项，沿用其余结果并保存新轮次。需要重新检查全部材料时选择完整审核。

| 材料域 | 模板 | 检查项 | 典型内容 |
| --- | --- | ---: | --- |
| B、M | BM | 10 | 服务台、监控、巡检、故障处理、业务连续性、安全加固、工程、资产、容量、账号 |
| S | S | 6 | 监控、故障处理、业务连续性、工程、资产、账号 |
| S-OS | OS | 11 | 设备、安全评估、镜像、演练、故障、监控、备份、集成、网络策略、日志、账号 |

B 与 M 共用模板，分别保存审核历史。S-OS 对应 S 业务域的 OS 纳管。BM、S 均提供容器版模板。完整检查项见 [审核规则](backend/rules.json)，交付模板见 [模板目录](resources/material-templates/)。

> **新增域和切换域的区别**　同一系统可同时保留多个材料域。要保留原域时选择新增域。切换域会在目标轮次成功保存后移除源域历史，即使本轮审核未通过也会生效。操作前请核对[域切换条件](docs/review-domain-replacement-integration.md)。

### 旧版文件和上传限制

- 支持 `.docx`、`.xlsx`、`.pdf`、`.txt`。TXT 请保存为 UTF-8。
- 发现 `.doc` 或 `.xls` 时，平台会列出包内相对路径，等待确认。选择「继续预审」会跳过这些文件。若其中有必审材料，请先另存为新版格式，再选择「修改后重新上传」。仅修改扩展名无法转换文件。
- 跳过后没有其他受支持的非空文件时，只能重新上传。待确认的 ZIP 默认保留 15 分钟。
- 平台默认接收最大 **200 MiB** 的 ZIP，最多 5,000 个条目，解压后单个文件不超过 100 MiB、合计不超过 500 MiB。拒绝加密 ZIP 和越界路径。随附 Compose 另将文档服务限制为单文件 **40 MiB**、PDF **300 页**。通过 ZIP 校验的文件仍可能超过解析限额。

### 如何读报告

每个检查项满分 100 分。程序结合字段证据、工作簿校验和 AI 语义审查计算分数并判定结果。AI 评分调用失败时可按规则降级，请一并核对报告中的提示。

| 状态 | 判定与处理 |
| --- | --- |
| 通过 `passed` | 至少 80 分，关键字段齐全，无阻断性语义问题，适用的工作簿必填校验通过。 |
| 预警 `warning` | 满足通过条件，但有普通缺失、证据疑点或降级提示。计入通过，建议人工复核。 |
| 未通过 `failed` | 低于 80 分，或触发任一阻断条件。适用的工作簿必填校验失败时，单项最高 79 分。 |

普通项确认缺失每项扣 1 分，每个检查项最多扣 10 分。**任一检查项未通过，整轮就未通过**，平均分只供参考。人工确认通过会留下独立轮次。

复审和人工确认可能沿用历史证据。打开证据抽屉时，分别看「检查项所属轮次」和「证据来源轮次」。DOCX、XLSX 经服务转为 PDF，原 PDF 直接标注，TXT 保留原文和行号。没有精确高亮时仍可阅读 PDF，请结合表头、数据行和上下文判断原句是否支持结论。

### 查看检查项的源文件

点击检查项主体或右侧「源文件」，默认打开第一条可预览证据的「原生格式展示」。如果没有可预览证据，平台会在「全部材料」中打开第一份可预览的文件。

- **审核证据**按字段显示审核引用的原句和来源轮次。匹配成功时，可在 PDF 中定位原句。
- **全部材料**按检查项目录列出文件，包括未被引用的附件。复审中，同路径文件取新版，其余沿用基准材料。这里的预览不标注证据。
- **原生格式展示**直接阅读 PDF，Word 和 Excel 会转换为 PDF。扫描件没有文字层时仍可阅读。签章、图表和准确版式请核对原件。
- **md 格式展示**按需生成 DOCX、XLSX、文本型 PDF 或 UTF-8 TXT 的阅读副本。可以展开目录、查找文字，或点击「下载 Markdown」保存为 `.md`。

复审时，点击「对比材料」核对本轮与实际基准的同路径文件。两侧文件有变化时可以查看增删行、下载两份阅读副本。原句来源轮次与基准材料轮次可能不同。改名、移动和排版变化需人工核对，系统不会据此自动通过整改。

正式审核仍使用带原始坐标的结构块。Markdown 仅用于阅读、下载和人工核对，详见[离线对照结果](docs/superpowers/plans/2026-12-12-markdown-offline-evaluation.md)。

登录后，默认可以阅读和保存普通材料。**新审核报告与证据按原值展示**，包括姓名、联系方式和 IP。升级不会恢复历史报告中已被替换的值。账号、口令清单不提供 Markdown，档案缺失或来源无法唯一核实时也无法生成正文。详见[运行设置](docs/runtime-settings.md#材料阅读与下载)。

## 系统组成

部署前可先看 [R3 部署指南](deploy/README.md)。浏览器通过 HTTPS 访问现场同机 Nginx，Nginx 通过 HTTP 转发到平台固定的回环发布口 `127.0.0.1:8080`。平台以五个离线镜像交付：前端、后端、GOC 鉴权服务、文档解析服务与 AIOS 适配器；数据库与 GOC、AIOS 上游由现场自备，与镜像相互独立。

![GOC 入口、五个容器与外接服务的部署拓扑](deploy/goc-topology.svg)

### 跟着一次登录读代码

| 顺序 | 先看这里 | 这一步做什么 |
| --- | --- | --- |
| 1 | [入口参数](frontend/src/auth/entryToken.js) 的 `readEntry` | 从 GOC 跳转地址读取令牌，立即清理地址栏。 |
| 2 | [登录组件](frontend/src/components/auth/AuthGate.vue) 和 [前端接口](frontend/src/api/index.js) | 有新令牌就换登，没有令牌才查询已有会话。 |
| 3 | [Nginx 配置](deploy/nginx-goc.conf) 和 [前端代理](backend/frontend_server.py) 的 `proxy_api` | Nginx 保留路径转给前端容器，前端代理把 `/smc_api/auth/goc` 转给后端的 `/api/auth/goc`。 |
| 4 | [登录路由](backend/auth_router.py) 的 `goc_login` | 先独立撤销旧会话，再调用独立鉴权服务。校验失败时不会恢复上一个用户。 |
| 5 | [会话服务](backend/services/authentication.py) 的 `issue` 和 [自动建档](backend/services/goc_users.py) 的 `provision` | 鉴权服务向 GOC 查到用户后，平台在同一个事务里按登录名建档或复用档案，再生成自己的随机会话凭证。浏览器保留 Cookie，数据库只保存它的摘要、身份字段和到期时间。 |

五个服务的连接地址可在 [Compose 编排](deploy/compose.yaml) 中核对。独立鉴权服务与 AIOS 适配器的上游适配在相邻独立仓库交付，平台端只调用它们的固定内网地址。

### 业务调用关系

```mermaid
flowchart LR
    Portal["GOC 门户菜单"] --> UI["浏览器 /smc/"]
    UI --> Web["Vue 3 工作台与同源代理"]
    Web -->|/smc_api| API["FastAPI 与任务协调器"]
    API -->|snc-token 校验| Auth["goc-auth-service"]
    Auth --> GOC["GOC findUserByToken"]
    API --> DB[("PostgreSQL")]
    API --> Files["原始 ZIP、报告与日志"]
    API -->|单文件| Docs["通用文档解析服务"]
    API -->|七类 AI 用途| AD["aios-adapter"]
    AD -->|换票、会话、对话| AIOS["现场 AIOS"]
```

- **平台**负责 ZIP 校验、审核规则、评分、原件存档、下载和证据高亮。账号清单用脱敏副本解析和预览，原始 ZIP 留存时须按敏感档案限制访问。登录由 GOC 门户单点完成：从菜单进入 `/smc/`，平台用专用密钥经 `goc-auth-service` 校验 snc-token，验票通过后按登录名自动建档或复用档案，会话保存在 PostgreSQL，8 小时有效；同名但上游身份冲突时拒绝登录并返回 `409 GOC_IDENTITY_CONFLICT`。所有 GOC 用户同权，退出只退出本平台。
- **AIOS 适配器**是唯一的模型出口：平台后端经固定内网地址发送七类 AI 用途请求，适配器集中换票、建会话与对话；本源码不保留任何旧模型直连路径。必需 AI 步骤失败时任务失败，不出通过结论。模拟 AIOS 与模拟门户仅用于本地隔离联调，不进交付包。
- **[通用文档解析服务](https://github.com/sunset2131/document-processing-service)** 负责四种格式的通用解析和 Office 转 PDF。审核、复审和材料阅读共用这条链路。平台无需安装 LibreOffice 或 Antiword，服务异常时不会回退到本机解析。
- **标准清单**由平台直接读取原 ZIP 中的 XLSX，提取结构化字段和拓扑图。轮次快照和正式资产台账各自保存状态。审核完成后仍需核对台账同步。

### 审核后的数据去向

| 入口 | 可以查看或操作的内容 |
| --- | --- |
| 系统登记簿与交维总进度 | 登记簿按需加载历史、报告和负责人。交维总进度按每批 30 条滚动加载，可按材料域和审核状态筛选。 |
| 信息提取与正式台账 | 按轮次查看清单快照，核对异步同步状态。正式台账支持版本化修改和字段历史。 |
| 负责人通知 | 在「邮件通道」配置 SMTP，在「通知策略」启用结果通知。默认关闭。启用后由后台发送，页面不显示投递状态。结果投递属后台外发，须待接入真实 AIOS 并经现场验收后再启用。 |

## Linux 容器部署

从 [R3 部署指南](deploy/README.md) 开始。新装要求 Linux amd64、Python 3.11+、Docker 24+、Compose 2.24+，并自备容器可达的外部 PostgreSQL 空库、已配 HTTPS 的同机 Nginx，以及现场提供的 GOC 验票地址与 AIOS 四项凭据。交付包解压后两步配置、一条命令安装：

```bash
python3 install.py --init   # 生成包外 ~/.config/regulatory-review/site.ini
# 填写 9 项必填值：环境标识、浏览器 HTTPS 源、代理来源网段、数据库连接串、
# GOC 验票地址，以及 AIOS 服务地址、SDK 密钥、助手 ID、服务调用身份
python3 install.py          # 校验→导入五镜像→迁移→启动→自检
```

安装全程不联网下载、不构建源码，也不向真实 GOC 或 AIOS 发起请求。安装输出分三态展示：**应用已安装**（五容器 healthy、数据库版本 `20261214_02`）、**外部 HTTPS 入口**（已验证或待配置或核验，取决于现场 Nginx）、**现场联调**（始终待现场签收，安装器不触发推理）。`site.ini` 字段表、Nginx 接入与常见问题见[部署指南](deploy/README.md)；查看健康与脱敏日志、R2 受限升级、`--activate` 与回退见[容器运维](deploy/operations.md)。登录统一从 GOC 菜单进入，平台不提供本地密码登录；详见[登录运维](docs/login-authentication.md)。

## Windows 启动

本分支只维护 Linux 容器部署，登录已切换为 GOC 单点（含独立 `goc-auth` 容器与 AIOS 适配器），不再提供本地 `admin` 密码登录，也未随本分支验证 Windows 启动流程。需要 Windows 源码启动或离线便携包时，请改用 main 分支的「Windows 启动」与 [Windows 便携包说明](localinstall/README.md)。

## 连接文档服务

进入「系统设置 → 通用文档解析服务」。安装器新装的同机环境已自动配对，直接测试「已保存设置」即可。其他部署或更换目标时请按下表填写基址。**地址由平台后端访问**，无需追加 `/health/ready` 或 `/v1/office/parse`。

| 后端在哪里运行 | 文档服务在哪里运行 | 服务接口地址示例 |
| --- | --- | --- |
| Windows | WSL 容器，已将明文 HTTP 端口映射到本机 18000 | `http://127.0.0.1:18000` |
| 本仓库的 Compose 后端 | 同一编排内的文档服务 | `http://document-service:8000` |
| 独立服务器 | 内网 HTTPS 网关 | `https://docs.example.internal` |

1. 手动接入时填写服务地址和分配给平台的访问 Token。Token 应与文档服务端授权给该平台的值一致。
2. 选择「当前草稿」并点击「测试连接」。平台先检查服务是否就绪，再发送合成 DOCX 验证鉴权和解析。测试不会保存配置，也不会上传真实材料。
3. 测试成功后点击「保存」，切换到「已保存设置」再次测试，确认状态为 `ok`。
4. 文档服务连通确认到此为止。试审（含脱敏 ZIP）与真实 AI 调用一律不执行：真实 AIOS 未经验收，正式合成审核须待接入真实 AIOS 并经现场验收后进行；设置页试调只发送固定合成题，仅限获准的联调环境，不作为验收证据。

**更改协议或地址。** 网页可直接配置 HTTP 或 HTTPS，无需预先在 `.env` 中授权。HTTP 会明文传输凭证与材料，仅适合本机或可信内网。只改协议且主机、实际端口、路径均不变时，留空可复用已保存的网页 Token。若省略端口导致 443 变为 80，或更换了主机、端口、路径，请重新填写 Token 或成对恢复部署配置。

**设置来源。** 解析服务配置按进程环境、网页覆盖、部署文件的顺序生效。进程注入的字段会锁定，空字符串也算注入。在途任务沿用启动时的配置。ZIP 文件名异常时，到「审核与任务」检查 `ZIP_FILENAME_ENCODING`，默认 `gbk`。更多选项见[运行设置手册](docs/runtime-settings.md)。

## 故障排查

| 现象 | 先检查什么 |
| --- | --- |
| 首页能打开，审核提示 `DOCUMENT_SERVICE_NOT_CONFIGURED` | 平台健康检查只检查 API 和数据库。单独测试「已保存设置」，确认地址、Token 和配置来源。 |
| `DOCUMENT_SERVICE_UNREACHABLE` | 从后端所在环境检查协议、端口和 `/health/ready`。WSL 暴露 HTTP 时不要填 HTTPS。在容器里，`127.0.0.1` 指向当前容器自身。 |
| 服务就绪，测试却返回 `auth_failed` | 核对服务为平台分配的 Token 和绑定地址。连接测试的 HTTP 响应为 200 时，仍需读取业务状态。 |
| Office 预览返回 503 | 恢复文档服务后重试当前证据。停服期间历史报告和原 PDF 仍可读。因服务故障失败的审核需重新提交，不会产生新的审核轮次。 |
| 预览提示 `source_ambiguous` 或 `evidence_not_found` | 前者表示无法从同名文件中唯一确定来源，需核对路径和来源轮次。后者表示 PDF 可读但未精确匹配原句，可人工核对。 |
| 业务接口返回 503 `UPGRADE_RESTRICTED` | 升级受限模式的预期行为：升级核验期只开放 `GET /` 与 `/api/health`。完成核验后由 `python3 install.py --activate` 开放，见[容器运维](deploy/operations.md#升级受限模式核验期行为)。 |

容器内文件日志位于 `/app/logs`。排查时先按 `task_id`、`run_id` 和时间定位，再用平台的 `x-request-id` 与文档服务的 `detail.request_id` 关联两端日志；登录问题按各服务自己的 `X-Request-ID` 分别关联平台与 goc-auth-service。日志与脱敏自检方法见[容器运维](deploy/operations.md#健康与脱敏日志)；请勿在工单中粘贴密钥或材料原文。

## 升级与备份

> R2 四容器旧部署的日常维护按其随包手册；本节为 R3 安装器口径，随 R3 交付包使用。

1. **先停写，再备份。** 等待审核和台账同步结束，在旧部署目录用旧编排与旧配置执行 `docker compose stop`——只 `stop`，保留四容器与五个卷。同批备份 PostgreSQL（`pg_dump`）、五个数据卷、原私有配置与旧编排、旧镜像（改名或离线留存），先演练恢复再升级。
2. **填写升级分组。** 在 R3 `site.ini` 填 9 项必填，其中数据库、GOC 验票地址与项目名必须与原部署一致；并在 `[upgrade]` 填原私有配置与原编排文件的绝对路径，以及可核验的备份标识。备份标识不能替代实际备份。
3. **`python3 install.py --upgrade`。** 安装器核对旧容器与五卷归属、原库与原密钥后，迁移数据库 `20261213_01 → 20261214_02`——旧平台会话随迁移失效，所有人重新从 GOC 菜单登录——再以**受限模式**启动五个容器：只开放 `GET /` 与 `/api/health`，后台任务恢复、台账同步、摘要、通知与历史补算全部暂停。
4. **受限核验后激活。** 在禁止出站、不上传任何材料（含脱敏材料）的前提下核对健康、日志与既有报告；安装器输出的待办盘点 `blocking==0` 后执行 `python3 install.py --activate` 开放业务，未放行的历史待办保持隔离。真实 GOC 与 AIOS 的现场联调另行验收，不并入本机结果。
5. **回退。** 未迁移时恢复旧镜像与旧编排、旧配置直接启动；已迁移须同批恢复升级前的数据库、五个数据卷、旧密钥与编排，失效旧会话。R2 具备模型直连能力：回退前封禁旧直连出口，不能证明隔离有效时保持停服；R2 仅用于受控恢复数据与诊断，不作为 AIOS 合规运行版本。激活后回滚先停写、单独保留新增数据。

只读集成接口依赖独立的 `AUTH_REVIEW_READ_*` 配置，升级留空时沿用原值；详见[纳管审核数据只读集成接口](docs/review-data-integration.md)。历史 SQLite 数据导入见 [PostgreSQL 迁移指南](docs/postgresql-migration.md)。

## 接口接入

内置 AI 问答已移除。外部助手使用独立的[纳管数据只读集成接口](docs/review-data-integration.md)，可以按授权范围查询审核评分、历史轮次和正式资产台账。平台已移除内部资产检索及其后台索引，不影响外部助手的只读授权。

浏览器通过同源 `/smc_api` 使用平台会话（前端代理把 `/smc_api` 改写为内部 `/api`，下表为内部接口路径）。登录会话来自 GOC 单点，上传接口以会话 ID 跟踪传输，以任务 ID 跟踪处理，以轮次 ID 读取已保存的结论。

| 步骤 | 请求 | 客户端处理 |
| --- | --- | --- |
| 创建会话 | `POST /api/review-uploads` | 指定 `new_full`、`existing_full` 或 `recheck`。返回 `201` 时保存 `upload.id`。 |
| 上传原始 ZIP | `PUT /api/review-uploads/{upload_id}/content` | `202` 时保存 `task.id`。`200` 且 `upload.status` 为 `awaiting_confirmation` 时展示 `upload.legacy_office_files`。 |
| 确认跳过旧文件 | `POST /api/review-uploads/{upload_id}/confirm` | 仅当 `upload.can_continue=true` 且用户同意时调用。重复确认返回同一任务。 |
| 恢复或取消 | `GET` 或 `DELETE /api/review-uploads/{upload_id}` | 响应丢失先查询。仅可取消未入队会话，已入队时继续跟踪原任务。 |
| 查询任务 | `GET /api/review-tasks/{task_id}` | 等待终态，成功后读取对应轮次。 |
| 读取报告 | `GET /api/review-runs/{run_id}` | 可在路径后追加 `/raw`、`/report.pdf` 或 `/report.xlsx`。 |

外部程序读取审核结果请使用[只读集成接口](docs/review-data-integration.md)。正式台账读写使用[资产台账接口](docs/asset-ledger-integration.md)及独立的 HTTPS 凭证。不要向调用方分发 GOC 账号、平台会话或文档服务 Token。

## 开发与测试

前端使用 Vue 3、Vite 和 Tailwind CSS。后端使用 FastAPI、SQLAlchemy、psycopg 和 Alembic。调试前先完成数据库初始化和依赖安装。下列开发命令与 `project.bat --start` 使用相同端口，请选择一种启动方式。

在仓库根目录分别打开两个 PowerShell 终端。

```powershell
# 终端一
.\.venv\Scripts\python.exe backend\main.py
```

```powershell
# 终端二
npm.cmd --prefix frontend run dev
```

### 回归检查

后端测试使用独立的测试环境。将 `PLATFORM_ENV_FILE` 指向临时配置文件，`DATABASE_URL` 指向测试库，`POSTGRES_TEST_ADMIN_URL` 指向允许创建和删除临时数据库的隔离实例。真实解析测试另需 `TEST_DOCUMENT_SERVICE_URL` 和 `TEST_DOCUMENT_SERVICE_TOKEN`。缺少相应条件时部分测试会跳过。

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -X utf8 -m pytest -q --tb=short -ra backend/tests
node frontend/tests/document-service-url-reuse.test.mjs
node frontend/tests/settings-save-scope.test.mjs
npm.cmd --prefix frontend run build
```

部署与交付单测及双模拟栈检查在 Linux 主机执行（`python3 -m unittest discover -s deploy` 等），执行口径与放行条件见 [R3 实施计划](docs/superpowers/plans/2026-12-14-goc-r3-implementation.md) 与[第九阶段方案](docs/superpowers/plans/2026-12-14-goc-phase9.md)。所有验证仅使用临时数据库、合成材料与随机测试密钥。[前端交互测试](frontend/tests/)包含设置页与证据抽屉的 Playwright 页面脚本，按各文件头部说明运行。容器重建、故障恢复与回退的复现条件见[隔离验收记录](docs/superpowers/plans/2026-12-12-document-service-linux-cutover.md)。该记录使用固定响应模型，未验证生产模型的判断质量。

## 文档索引

| 需要解决的问题 | 参考资料 |
| --- | --- |
| 系统如何处理上传、审核、复审与证据 | [架构与常见问题](docs/system-architecture-and-faq.md) · [多域审核](docs/multi-domain-api-guide.md) |
| 如何安装、升级或恢复 | [Linux 离线安装（R3）](deploy/README.md) · [容器运维（R3）](deploy/operations.md) · [数据库迁移](docs/postgresql-migration.md) · [Windows 离线安装](localinstall/README.md)（main 分支流程） |
| 如何维护登录、设置与凭证 | [GOC 单点登录](docs/login-authentication.md) · [运行设置](docs/runtime-settings.md) |
| 如何对接上传、报告和预览 | [后端接口清单](docs/backend-api-inventory.md) · [前端调用指南](docs/frontend-api-guide.md) · [文档服务契约](docs/office-service-openapi.yaml) |
| 如何获取清单、同步资产和查询来源 | [信息提取](docs/workbook-extraction-integration.md) · [正式台账](docs/asset-ledger-integration.md) |
