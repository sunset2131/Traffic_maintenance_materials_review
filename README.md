# 交维材料 AI 审核系统

系统架构、审核流程、评分规则、接口边界及常见问题说明见 [系统架构与答疑](docs/system-architecture-and-faq.md)。

交维材料 AI 审核系统是一个面向交维验收场景的前后端工作台。用户填写系统名称、选择 B/M/S/S-OS 审核类别并上传材料 ZIP，按规则匹配检查项，通过“AI 必需字段提取 + AI 评分决策”的双阶段流程生成报告，保存完整审核和复审历史。B/M 共用 BM 模板，S-OS 属于 S 域、类型为 OS纳管。

信息提取使用各类别标准 XLSX 清单，按审核轮次保存工作表字段和值，仅资产概述使用 AI；不再从全文生成独立主机、接口、账号和程序实体。材料全文与章节／表格解析继续用于纳管材料审核、证据检索和评分；审核报告不返回旧 `extracted_information`，标准清单通过独立提取接口和台账页面查看。

B/M/S 缺少资产表但有有效接口清单时，也可生成接口概述，并明确说明缺少资产表、无法确认资产配置；不伪装成资产表已提交。历史无概述记录由概述消费者分批补生成，现有查询/重试路径不变，详见 [提取数据对接指南](docs/workbook-extraction-integration.md)。

审核结束后，系统可按配置异步发送审核结果邮件。为简化工作台，通知发送记录及成功、失败状态不在界面展示；原有记录继续保留在数据库中。确认交维邮件编辑和发送功能已关闭，已有邮件及发送审计数据不会删除。

## 当前进度

### 资产检索与有据问答（后端可选功能）

新增单窗口资产助手，提供历史对话、新建对话和连续追问。审核保存的台账在 PostgreSQL 中建立查询投影及关联键；AI 通过受控工具逐步筛选、关联、分组和查询进度，支持负责人/程序反查系统，以及对“这些系统”继续追问。后端回填真实登记及来源，缺字段才查手册，不生成默认命令、不执行 SQL/Shell。默认单问最多 8 次工具、3 次模型调用、120 秒预算；详情及部署步骤见 [资产检索 API 与接入说明](docs/asset-search-api-guide.md)。精准查询不再作为页面入口，原接口仍保留。

查询时展示可滚动的实际处理步骤和工具结果数量，完成后折叠；这不是模型内部思考。原问题轮询接口实时返回过程，无需新增连接或额外 AI 请求。最终回答文字渐显是前端展示动画，不是模型 token 流。

回答按问题语义组织：AI 根据真实字段目录及样例理解问法，选择字段编号和查询条件，直接写带引用的自然说明并按需选表格；后端校验引用并提供表格行、统计及材料原值，不允许任意 SQL/Shell。系统介绍读取资产表“系统信息”基本信息及资产登记，没有明确用途时不按名称推测。厂商区分制造与维保关系；全局通过/未通过查询直接读各域最新审核，不依赖资产索引。后台自动升级台账投影至5，不重审、不重传，旧回答保留；此项不新增 schema revision或固定模型调用。

功能默认关闭，需要 PostgreSQL。更新后先停服备份并执行 `localinstall\runtime\python\python.exe backend\scripts\manage_database.py upgrade`（当前 revision `20261023_01`），再配置 `ASSET_QA_ENABLED=true`；正式资产台账和共享问答均在 PostgreSQL 中工作。数据库未升级时台账接口返回明确的 `503`，不会自动改库。资产台账的字段、版本、审计和外部接入见 `docs/asset-ledger-integration.md`；历史台账通过 `backend/scripts/backfill_asset_ledger.py` 默认预检，显式 `--apply` 才排队。新的审核保存后由独立 worker 异步同步，失败不改变审核结论。

问答使用独立 `ASSET_QA_AI_*` 配置和执行槽，默认 8 路执行、32 个等待问题，排队 30 秒、总执行 120 秒、单模型请求 60 秒，可配置。未配独立模型时台账与进度查询可用，复杂语义和手册补查提示不可用；不抢占审核模型槽，但上游共用配额仍可能限流。保持单 API 协调器，独立检索数据库连接池额外最多 2 条连接，不需要安装新 Python 依赖。

本功能面向可信内网，不提供账号权限隔离；对话、回答及查询过程存入数据库，所有使用者共享查看与续聊，长期保留至人工删除（活动问题须先停止）。旧会话不再因 TTL 或保留天数自动清理；来源变化或删除仍保留回答快照并提示警告。不提供密码查询、OCR、实时探测或手工 CMDB 维护。材料来源、历史沿用、冲突、解析缺口和分页限制见接入说明，不能把检索未命中当作材料全文没有。

## 审核评分与结果状态

- 每个检查项按 100 分制评分，80 分为分数线；关键项缺失、关键语义问题或分数低于 80 时，该检查项不通过。关键项不能用其它字段的高分抵消。
- 关键字段的语义疑点不自动阻断：语义问题须引用材料原文，且同时满足关键语义字段、明确确认问题及说明具体交维影响，才判为关键语义问题。疑似测试地址、数字 URL 路径、待核实描述等仅作预警；数字路径本身不代表地址无效。旧格式 AI 结果未提供确认程度或交维影响时按预警处理，关键字段缺失仍阻断。最终说明由程序区分阻断和预警，避免“普通提醒却未通过”的矛盾。
- 普通项默认适用。仅当材料或模板明确标注不适用时跳过；每个确认缺失的普通项扣 1 分，每个检查项最多扣 10 分。普通项缺失会产生预警，但不单独判为不通过。
- 资产表字段按此等级执行：物理主机、云主机的“交维情况”是普通项；中间件“中间件路径”是关键项，有实际中间件记录时逐条核验，缺失或无法定位会作为关键缺失处理；新增的“映射IP”仅作补充登记，不替代业务网 IP/VIP。旧版表头仍可导入，新增列为空不影响旧文件解析。
- 检查项状态仅为 `passed`（通过）、`warning`（有普通项缺失或解析疑点，但规则结论仍通过）和 `failed`（不通过）。AI 评分不可用时按确定性规则降级；无法满足规则的检查项判为未通过。
- 整轮仅有 `passed`（通过）或 `failed`（未通过）两种状态。存在未通过检查项则整轮未通过；其余情况整轮通过，预警项计入通过并单独统计。
- 部分复审仅重新审核需要处理的检查项，未重审项目沿用上一轮结论；整轮状态与统计基于合并后的全部检查项。

当前版本已经具备可用的完整业务链路：

- 完整审核：上传 ZIP、识别系统与域、解析材料、执行双阶段 AI 审核并保存结果。
- 异步上传与后台任务：先创建上传会话，再传输原始 ZIP 并展示进度；完整接收、校验及入队后返回任务 ID，由绑定数据库的单 API 协调器串行调度独立审核子进程；上传和审核期间可以继续查看其他系统和历史报告。
- 审核复查：只复审上一轮未通过项，再与上一轮已通过结果合并。
- 审核证据检索：共用全文与章节／表格索引，按检查项逐步扩大检索范围，保留原文证据和位置。
- 审核工作台：系统列表、别名管理、审核历史、报告详情、整改清单、标准清单提取台账、原始 JSON、PDF 和 Excel 导出。
- 负责人和邮件通知：维护系统负责人，在审核完成或人工确认通过后按配置异步发送邮件；通知记录保留在数据库，不在工作台显示发送结果。
- 数据持久化：PostgreSQL 或 SQLite 保存系统及别名、审核轮次、检查项、负责人和历史通知记录；已有信息提取、交维邮件及发送审计数据保留。

## 安装与启动

### PostgreSQL 升级

支持 PostgreSQL 15（psycopg 3）及原 SQLite。Windows Server 2016 选择 PostgreSQL 15 最新补丁版；数据库升级不改变前端接口或审核并发。先初始化 Alembic schema，再预检并迁移旧 SQLite；仅改连接字符串不会带入历史数据。详见 [PostgreSQL 部署与迁移](docs/postgresql-migration.md)。实际 .env 和业务数据库不自动切换。

### 1. 环境要求

- Python 3.10 或更高版本
- Node.js 20.19+ 或 22.12+，以及 npm
- Git
- 可访问的 OpenAI 兼容模型接口
- 可选：解析旧版 `.doc` 文件时需要 `antiword`

### 2. 拉取项目

```powershell
git clone <repository-url>
cd AI-1
```

### 3. 创建本地配置

项目根目录提供了可提交的 `.env.example`。复制一份为 `.env`，再填写本地模型和邮件配置：

```powershell
Copy-Item .env.example .env
```

Linux 或 macOS：

```bash
cp .env.example .env
```

至少需要填写审核模型配置：

```dotenv
AI_API_KEY=your-api-key
AI_BASE_URL=https://your-openai-compatible-endpoint/v1
AI_MODEL=your-model-name
```

`.env` 已被 Git 忽略，请勿将真实 API Key、SMTP 密码或内部网络信息提交到仓库。

### 4. 安装后端依赖

在项目根目录创建虚拟环境：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt
```

Linux 或 macOS：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r backend/requirements.txt
```

如果启动时报 `No module named 'fitz'`，不要安装名为 `fitz` 的同名第三方包。项目使用的是 `PyMuPDF`，它的当前导入名是 `pymupdf`。请使用启动服务的同一个 Python 解释器安装并验证：

```bash
python -m pip uninstall -y fitz
python -m pip install --upgrade PyMuPDF
python -c "import pymupdf; print(pymupdf.__file__)"
```

如果服务器使用虚拟环境，请将上面的 `python` 替换为该环境的完整路径，例如 `.venv/bin/python` 或 `.venv\\Scripts\\python.exe`。不要单独使用 `pip`，以免依赖安装到了另一个 Python 环境。

Windows 登录会话下，旧版 `.doc` 优先使用本机 Microsoft Word 转成临时 `.docx`，失败后再用 `antiword`；`.docx`、`.xls`、`.xlsx` 保持 `python-docx`、`xlrd`、`openpyxl` 优先，异常、空结果或可疑文本时使用 Word/Excel 转换回退。Windows 依赖清单包含 `pywin32`，除了 Office COM，还用于审核进程树的 Job Object 和数据库协调器的 Mutex；即使关闭 Office 自动化也必须安装。需要 Office 回退时，还应安装并完成 Word/Excel 首次启动与授权。Word 不可用或非 Windows 环境下，如需解析 `.doc`，请安装 `antiword` 并加入 `PATH`，或设置 `ANTIWORD_PATH`。

### 4.1 便携离线包的依赖更新

如果通过根目录的 `project.bat` 启动，且项目目录包含 `localinstall\runtime\python\python.exe`，启动器会优先使用这个便携 Python。它是 Python embeddable runtime，默认不包含 `pip`，因此下面的命令会失败，这是正常现象：

```bat
localinstall\runtime\python\python.exe -m pip install ...
```

便携包需要在一台可以访问 Python 官方源的 Windows x64 机器上重新生成。请在项目根目录执行：

```bat
localinstall\export-dependencies.bat
```

该脚本会根据当前 `backend\requirements.txt` 重新下载并安装所有 Python wheel，包括 `PyMuPDF` 和 Windows Office 自动化所需的 `pywin32`，同时更新 `localinstall\manifests\requirements.txt`。生成完成后，将整个 `localinstall` 目录复制到服务器，再执行 `localinstall\install-offline.bat`。不要只复制 `backend` 源码，也不要在服务器上安装名为 `fitz` 的包。

可以用下面的命令确认便携运行时已经包含正确的库：

```bat
localinstall\runtime\python\python.exe -c "import pymupdf,pythoncom,win32com.client,win32api,win32event,win32job,win32process; print(pymupdf.__file__); print('Office COM / Windows Job / Mutex OK')"
```

如果服务器无法访问外网，应在可联网机器完成 `export-dependencies.bat` 后再把完整离线包复制过去；服务器上的 embeddable Python 不需要也不应该单独安装 pip。

### 5. 安装前端依赖

```powershell
cd frontend
npm ci
cd ..
```

项目提交了 `package-lock.json`，因此建议使用 `npm ci` 获得可重复的依赖安装结果。

### 6. 启动后端

打开第一个终端：

```powershell
cd AI-1
.\.venv\Scripts\Activate.ps1
cd backend
python main.py
```

使用 `.env.example` 的默认端口时：

- 健康检查：`http://127.0.0.1:8005/`
- OpenAPI 文档：`http://127.0.0.1:8005/docs`

### 7. 启动前端

Windows 部署继续使用根目录的 `project.bat`。选择启动或重启时，启动器先执行前端生产构建，再通过便携 Python 启动 `backend/frontend_server.py`，仅提供 `frontend/dist` 中的静态资源并代理 `/api`。无需修改现有前端端口或 API 地址，也不会向浏览器发送 Vite 开发模块；HTML 不缓存，构建资源按文件名缓存并支持 gzip 压缩。

将项目迁移到服务器后，先通过 `project.bat` 停止旧服务，再增量覆盖项目代码和需要更新的离线依赖，执行 `localinstall\install-offline.bat`，最后通过 `project.bat` 启动。保留生产 `.env`、`data/`、`uploads/` 和已有输出，不用开发机数据库或上传目录覆盖生产数据；不要整目录镜像同步删除服务器文件。新增配置从 `.env.example` 合并到现有 `.env`。后端首次启动会自动给旧 SQLite 表补充可空进度字段及内部缓存/通知字段，不需要手工替换数据库。更新前按“数据与备份”备份。

内网设备访问时，设置 `.env` 中的 `FRONTEND_HOST=0.0.0.0`，确认 `FRONTEND_PORT` 已在服务器防火墙放通；`VITE_API_PROXY_TARGET` 仍指向服务器本机后端，例如 `http://127.0.0.1:8005`。不必直接对外开放后端端口。生产保持 `BACKEND_RELOAD=false` 和单 API worker；同一数据库的第二个协调器会拒绝启动。

手动启动构建资源服务：

```powershell
cd AI-1\frontend
npm.cmd run build
cd ..\backend
python frontend_server.py
```

开发调试时仍可打开第二个终端使用 Vite（不要与静态服务同时占用相同端口）：

```powershell
cd AI-1\frontend
npm.cmd run dev
```

访问：`http://127.0.0.1:8000/`

PowerShell 执行策略不影响 npm 时，也可以使用 `npm run dev`。

## 配置说明

后端会在启动时读取项目根目录的 `.env`，但不会覆盖操作系统中已经存在的同名环境变量。前端 Vite 也从项目根目录读取端口和代理配置。

| 配置组 | 关键变量 | 说明 |
|---|---|---|
| 服务地址 | `BACKEND_HOST`、`BACKEND_PORT`、`FRONTEND_HOST`、`FRONTEND_PORT`、`BACKEND_RELOAD` | 本地监听地址和端口；后端热重载默认 false |
| API 代理 | `VITE_API_PROXY_TARGET` | 前端静态服务及 Vite 将 `/api` 请求代理到后端 |
| 数据存储 | `DATABASE_URL`、`UPLOAD_DIR`、`OUTPUT_DIR` | SQLite、上传文件和输出目录 |
| 日志 | `LOG_DIR` | 默认 `outputs/logs`，API 与工作进程分别写 `review-{YYYYMMDD}-{pid}.log`；单文件 20 MiB 轮转、保留 3 个备份，日志初始化时清理修改时间超过 8 天的日志 |
| 审核 AI | `AI_API_KEY`、`AI_BASE_URL`、`AI_MODEL` | 双阶段审核使用的 OpenAI 兼容接口 |
| 思考模式 | `AI_THINKING_TYPE`、`AI_REASONING_EFFORT` | GLM 深度思考开关与推理强度；默认 `enabled` + `low` |
| 审核限制 | `AI_TIMEOUT`、`AI_TOTAL_TIMEOUT`、`AI_MAX_RETRIES`、`MAX_TEXT_LENGTH` | SDK 请求超时、单次 AI 请求整体响应时限（默认 600 秒）、提取/评分请求次数预算和输入长度限制 |
| 审核任务 | `REVIEW_MAX_UPLOAD_BYTES`、`REVIEW_MAX_QUEUED_TASKS`、`REVIEW_ITEM_CONCURRENCY`、`DEBUG_REVIEW_ENDPOINTS_ENABLED` | ZIP 上传默认 200 MiB、排队上限默认 20、一次审核内检查项并发数（默认 3，最大 8）和同步调试接口开关 |
| 执行时限 | `REVIEW_TASK_TIMEOUT`、`REVIEW_FILE_TIMEOUT` | 正式审核整体默认 3600 秒，单个材料解析默认 300 秒 |
| 请求并发 | `API_UPLOAD_CONCURRENCY`、`API_HEAVY_CONCURRENCY` | 上传接收与重请求各默认 2；槽满返回 429 和 `Retry-After: 5`；上传会话另受 `UPLOAD_CREATED_TTL`、`UPLOAD_IDLE_TIMEOUT`、`UPLOAD_VALIDATING_TTL` 清理 |
| 审核材料分类 | `MATERIAL_CLASSIFICATION_ENABLED`、`MATERIAL_CLASSIFICATION_CONCURRENCY`、`MATERIAL_CLASSIFICATION_CHUNK_SIZE`、`MATERIAL_CLASSIFICATION_MAX_CHUNKS` | 控制审核证据索引的 AI 分类及批次限制，不生成实体列表 |
| 材料脱敏 | `MATERIAL_PRIVACY_REDACTION_ENABLED` | 控制审核报告、历史记录和 PDF/XLSX 导出中的 IP、URL、邮箱、电话、主机名和联系人是否脱敏；默认 `true` |
| 审核通知 | `NOTIFICATION_ENABLED`、`SMTP_*` | 审核结束后的负责人邮件通知 |
| 文档解析 | `OFFICE_AUTOMATION_ENABLED`、`OFFICE_AUTOMATION_TIMEOUT`、`ANTIWORD_PATH`、`ANTIWORD_MAP`、`ZIP_FILENAME_ENCODING` | DOC 优先 Word，DOCX/Excel 异常时使用对应 Office；antiword 为 DOC 备用 |

完整配置项和安全默认值见 [.env.example](./.env.example)。

### 启用真实邮件发送

审核结果邮件默认关闭；启用时配置 `NOTIFICATION_ENABLED` 和 SMTP：

```dotenv
NOTIFICATION_ENABLED=true

SMTP_HOST=smtp.example.com
SMTP_PORT=465
SMTP_USERNAME=your-user
SMTP_PASSWORD=your-password
SMTP_FROM=noreply@example.com
SMTP_USE_SSL=true
```

## 技术栈

| 层 | 技术 |
|---|---|
| 前端框架 | Vue 3、Vite 8 |
| UI 与交互 | Tailwind CSS 4、Motion、Lucide Icons |
| HTTP 客户端 | Axios |
| 后端框架 | Python、FastAPI、Uvicorn |
| ORM 与数据库 | SQLAlchemy 2、SQLite（WAL） |
| AI 接口 | OpenAI Python SDK、OpenAI 兼容 Chat Completions API |
| 文档解析 | python-docx、pywin32（Windows）、antiword、openpyxl、xlrd、pdfplumber、chardet |
| PDF 生成 | ReportLab |
| HTML 处理 | Beautiful Soup |
| 远程资源请求 | HTTPX |
| 审核结果邮件 | Python `smtplib`、MIME 邮件 |

## 核心流程

### 异步上传与自动入队

前后端已接入上传会话接口，页面展示上传进度，支持收起弹窗继续上传与显式取消。刷新或复制标签页后先查询保存的会话，未完成会话由用户确认取消，已入队则恢复审核任务跟踪；后台上传需要页面保持打开，不支持刷新后的断点续传。原有 multipart 提交接口保留用于兼容旧调用方。以下为接口接入方式。

上传前填写名称并选择 B/M/S/S-OS；`GET /api/systems/name-conflicts?system_name=...` 返回同名候选，展示修改后的名称。选择已有系统则作为该 `system_id` 的新一轮完整审核；要新建必须修改名称到无冲突。名称不再被 ZIP 目录识别名覆盖，后端也会复核名称占用以防并发重复创建。

调用 `POST /api/review-uploads`，新系统提交 `task_type=new_full`、`system_name`、`domain`、文件名/大小及 `contacts`；已有系统使用 `existing_full`、`system_id`、`domain`，新增域不传基准，更新已有域传该域最新 `base_run_id`；复审使用 `recheck` 与该域基准。系统可并存 B/M/S/S-OS，名称、ID、负责人及其他域材料不变。收到 `201` 后 PUT 原始 ZIP 到 `/api/review-uploads/{id}/content`；收到入队 `202` 再轮询任务。上传 100% 不代表审核完成；域结构在解析/AI 前校验，不支持断点续传。

响应 `domain` 为业务域，`review_domain` 为材料域，`system_type` 为类型；系统使用 `review_domains/business_domains/system_types/latest_runs_by_domain` 表示多域，`overall_*` 表示整体状态和成绩。增加域内轮次 `domain_run_no`，原 `run_no` 全局递增。提取继承/比较按域隔离，`review_domain=all` 合并每域最新台账、监控和分段进度。旧输入 BM/OS 映射 B/S-OS。启动补列与索引、回填域集合及摘要，保留历史报告和已分配域内编号，无新增依赖。升级前停服备份生产库，不覆盖为开发库。前后端均已接入多域材料操作，调用方式见 [多域材料接口指南](docs/multi-domain-api-guide.md)。

取消时先发送 `DELETE /api/review-uploads/{upload_id}`，服务器确认 `cancelled` 后再中止上传控制器。可取消 `created`、`uploading`、`validating`，以及错误码为 `UPLOAD_CLIENT_DISCONNECTED` 的 `failed` 会话；重复取消幂等。创建会话的 POST 尚未返回时，记录取消意图，等待会话 ID 后直接 DELETE，不开始 PUT。已入队返回 `409`，应 GET 上传会话，再用 `review_task_id` GET 审核任务并恢复轮询，不能显示为取消成功。任务已保存后审核管理器不可用或唤醒失败，PUT 仍返回 `202` 和 `warning`，继续查询任务，不要求重新上传。

内容流默认最多同时接收 2 个，ZIP 上传上限默认 200 MiB，审核排队上限默认 20。入队前按 ZIP 元数据检查最多 5000 个条目、单个条目声明解压大小不超过 100 MiB、总声明解压大小不超过 500 MiB，并拒绝越界路径和加密条目；此阶段不进行全量解压或 CRC 校验，完整材料处理由审核 worker 执行。旧三个 multipart 提交接口作为 legacy 兼容入口保留，详见 [后端接口清单](docs/backend-api-inventory.md) 和 [前端接口调用指南](docs/frontend-api-guide.md)。

### 完整审核

```text
上传 ZIP
  -> 安全解压并过滤临时文件
  -> 校验所选审核类别的材料结构（旧客户端可自动识别）
  -> 按 rules.json 匹配检查项
  -> 建立全文与章节／表格索引，规则分类与可选 AI 分类
  -> 检查项有限并发，逐步扩大证据检索范围
  -> 逐项：解析材料 → AI 提取必需字段 → 规则预判 → AI 评分
  -> 汇总检查结果、整改清单和材料覆盖率
  -> 保存系统、审核轮次、单项结果和原始 JSON
```

### 审核材料分类与检索

```text
安全解压后的本轮 ZIP
  -> 解析全文、段落、表格行及来源位置
  -> 规则分类与可选 AI 预览分类
  -> 当前检查项目录内检索 → 全局相关内容检索 → 扩大范围
  -> 必要时回退当前检查项目录全文
  -> 仅提取审核必需字段，交由规则预判和 AI 评分
```

分类仅服务于审核证据检索，不提取主机、接口、账号或程序列表。分类失败时保留规则标签和关键词检索；原 `ENTITY_*` 信息提取配置已删除，不再生效。审核分类使用独立的 `MATERIAL_CLASSIFICATION_*` 配置，默认开启。

### 未通过项复审

```text
选择未通过系统
  -> 读取最新审核轮次 
  -> 提取未通过检查项
  -> 对整改 ZIP 只运行目标检查项
  -> 沿用上一轮已通过项
  -> 合并覆盖率并重新计算汇总
  -> 保存新的 recheck 历史轮次
```

## 当前功能

### 审核工作台

- 上传新系统 ZIP 并同时维护首批负责人。
- 对已有系统重新执行完整审核。
- 对最新轮次中的未通过项执行定向复审。
- 对未通过系统执行人工确认通过：新增一轮 `force_pass` 记录、将系统列为通过，并按配置向已启用通知的负责人发送邮件；界面不反馈通知发送结果。检查项分数仍保留上一轮审核结果。
- 按系统查看最新状态、平均分、审核次数和全部历史轮次。
- 设置、展示或清除系统别名，同时保留审核识别的原始名称和历史归档身份。
- 查看检查项得分、证据、缺失字段、扣分原因和整改建议。
- 查看主机、接口/URL 和账号的提取状态、明确关联、来源文件和证据摘要。
- 查看 20 类材料覆盖情况和整改清单。
- 查看、复制和下载 `raw_report`、`merged_report`。
- 通过“下载报告”分别导出中文 PDF 或结构化 XLSX 审核报告。

### 负责人和审核邮件

- 覆盖保存每个系统的负责人列表。
- 单独控制每位负责人是否接收通知。
- 完整审核、复审和人工确认通过后，按 `NOTIFICATION_ENABLED` 配置异步发送审核结果邮件。
- 发送结果记录继续保存在数据库；工作台不展示发送状态或通知历史。
- 确认交维邮件工作台及其公开 API 已关闭；历史邮件、附件和审计记录保留，不再通过应用查看或修改。

## 审核范围

### BM 域（10 项）

统一服务台、监控服务、巡检服务、系统故障处理服务、业务连续性保障服务、安全加固服务、工程管理、资产配置管理、资源容量管理、后台账号管理。

### S 域（6 项）

监控服务、系统故障处理服务、业务连续性保障服务、工程管理、资产配置管理、后台账号管理。

检查项、必需字段和同义词统一维护在 `backend/rules.json`。

BM/S 的容器 K8S 资产表为可选材料：BM 使用 `8.资产配置管理/8.2 容器K8S资产表.xlsx`，S 使用 `5.资产配置管理/5.2 容器K8S资产表.xlsx`。未提交不扣分，提取接口不返回 `workbooks.k8s`；提交后检查实际部署记录，跳过分组标题和示例，配额、用途、负责人等按普通完整性提醒。提取、分页、变化提示、XLSX 导出及监控命令共用现有接口；每轮保留独立快照，上传复审未提交 K8S 不沿用旧表，无材料的人工确认通过仍可继承。OS 没有 K8S 清单。

容器模板下载 ID `container-v1.2` 保持兼容，对应 `统一运维纳管文档_BM域_容器_V1.2.zip`（BM域容器模板）；新增 `s-container-v2.1` 对应 `统一运维纳管文档_S域_容器_V2.1.zip`（S域容器模板）。普通 BM/S/OS 模板继续提供，部署时需同步 `resources/material-templates/`。

### OS 域（11 项）

交维设备清单、安全评估、主机镜像配置、高可用演练、故障记录、监控交接、备份策略、集成方案、网络策略审核、日志保留、后台账号。依据 `统一运维纳管文档_OS操作系统_V1` 更新后的模板检查，已删除的 1.3 不作为缺项。

普通项仍每项缺失扣 1 分、每检查项最多扣 10 分；有明确证据的不适用项不扣分。关键项检查真实设备/IP/OS版本、安全报告与结论、更新源方案、演练或适用性结论、故障记录说明、监控接入、备份对象与策略、实际集成方案、网络策略与合规结论、日志保留配置、实际账号及主机关联。示例数据、规范说明、空白表格和只有关键词的段落均不能替代实际证据。无需集群、Windows无yum、无历史故障等应按实际适用性判断；未批准的明确安全风险、未整改的不合规网络策略或明确低于要求的日志保留周期不能仅以高分通过。

OS 标准清单提取使用原有 `/api/systems/{system_id}/extractions` 接口，返回 `devices`（1.1 的交维设备清单、文件系统规划、用户规划、网络映射关系全部四个工作表）和 `accounts`（11.1 主机账号清单）。按原表头/行返回，不用 AI 生成摘要；6.1 只审核、不提取。账号密码列不进入台账、比较快照、审核 AI 输入或证据预览，账号表的公式和批注同步清除。原始上传 ZIP 保留原文件。复审重新提取本轮提供的清单、比较工作表变化，缺表沿用可用历史，旧轮快照不覆盖。

旧 SQLite 数据库启动时自动扩展工作簿类型约束和分类/名称字段并保留原快照，不需要覆盖生产数据库；依赖沿用现有 openpyxl，离线安装包无需新增依赖。前端使用 `review_domain=S-OS`、`domain=S`、`system_type=OS纳管` 展示 OS 分类及 `workbooks.devices/accounts`。

## 项目结构

```text
AI-1/
├── .env.example              # 可提交的环境变量模板
├── backend/
│   ├── main.py               # FastAPI 入口、审核与历史接口
│   ├── config.py             # 环境变量和路径配置
│   ├── rules.json            # 审核规则、字段与同义词
│   ├── db/                   # SQLAlchemy 模型、会话和迁移
│   ├── pipeline/             # 解压、识别、解析、审核证据检索、AI 审核和报告构建
│   ├── services/             # 审核、复审、邮件通知和 PDF 服务
│   ├── tests/                # 后端自动化测试
│   └── utils/                # 文本和时间处理
├── frontend/
│   ├── src/App.vue           # 系统与审核工作台
│   ├── src/api/              # Axios API 封装
│   ├── src/components/       # 审核、信息提取和负责人组件
│   └── vite.config.js        # Vite 服务和后端代理
├── data/                     # SQLite 和受管附件（运行时生成）
├── uploads/                  # 上传 ZIP 留存目录（运行时生成）
└── outputs/                  # 输出目录（运行时生成）
```

`data/`、`uploads/`、`outputs/`、`材料/` 和真实 `.env` 均已在 `.gitignore` 中忽略。供用户下载的正式模板存放在 `resources/material-templates/` 并随项目版本控制和部署。

## 主要 API

### 审核与历史

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/review-uploads` | 创建异步 ZIP 上传会话，返回随机 `upload_id` |
| `PUT` | `/api/review-uploads/{upload_id}/content` | 以原始二进制流上传 ZIP，完成后自动创建审核任务并返回 `202` |
| `GET` | `/api/review-uploads/{upload_id}` | 查询上传字节数、百分比、阶段和错误 |
| `DELETE` | `/api/review-uploads/{upload_id}` | 取消 `created/uploading/validating` 或因客户端断开失败的会话；已入队返回 `409` |
| `POST` | `/api/review/full` | legacy multipart：新系统完整审核，返回 `202` |
| `POST` | `/api/systems/{system_id}/review/full` | legacy multipart：已有系统完整审核 |
| `POST` | `/api/systems/{system_id}/recheck` | legacy multipart：服务端取得最新复审基准；已通过时不创建任务 |
| `POST` | `/api/systems/{system_id}/force-pass` | 基于最新未通过轮次人工确认通过，并按配置发送负责人邮件 |
| `GET` | `/api/review-tasks/{task_id}` | 查询单个审核任务状态 |
| `GET` | `/api/review-tasks?active=true` | 查询排队中和审核中的任务 |
| `GET` | `/api/review-tasks?recent=true&limit=20` | 查询最近审核任务及终态 |
| `GET` | `/api/systems` | 获取系统列表 |
| `PUT` | `/api/systems/{system_id}/alias` | 设置或清除系统展示别名 |
| `GET` | `/api/systems/{system_id}/runs` | 获取系统审核历史 |
| `GET` | `/api/review-runs/{run_id}` | 获取审核详情 |
| `GET` | `/api/review-runs/{run_id}/raw` | 获取原始与合并报告 |
| `GET` | `/api/review-runs/{run_id}/report.pdf` | 下载 PDF 报告 |
| `GET` | `/api/review-runs/{run_id}/report.xlsx` | 下载 XLSX 报告 |
| `GET` | `/api/material-templates` | 获取可下载的纳管材料模板列表 |
| `GET` | `/api/material-templates/{template_id}/download` | 下载指定模板 ZIP；当前 ID：`container-v1.2`、`s-container-v2.1`、`bm-v2.1`、`s-v2.1`、`os-v1` |
| `GET/PUT` | `/api/systems/{system_id}/contacts` | 查询或覆盖负责人 |
`/api/review-runs/{run_id}/notifications` 和确认交维邮件相关 API 已不再注册。原审核通知记录及交维邮件历史仍保留在数据库中，但不提供应用内查询或发送入口。`POST /api/review`、`POST /api/test/raw` 和 `POST /api/test/pipeline` 是保留的调试接口。

## 日志更新监控参考

监控命令生成器 `monitor-commands-v3` 在“中间件/业务”增加“日志更新检测”（`log_recently_updated`），原 `GET /api/systems/{system_id}/monitor-commands` 及 `.xlsx` 接口、域和轮次筛选保持不变。根据资产表中间件行的日志字段生成单行 Bash/PowerShell 参考命令，仅适用于本机：日志超过人工填写的分钟阈值未更新，或文件/权限异常时返回 `ERROR`，否则 `OK`；不执行命令、不扫描日志正文、不使用 AI。

日志路径只有目录、缺失或不确定时保留 `__FILL_LOG_FILE__`；阈值始终保留 `__FILL_MAX_IDLE_MINUTES__`，不猜默认值。此项按4级预警、5分钟检测周期生成，与阈值分钟数不是同一概念。日志不更新不能证明应用卡死，低频业务、日志切割或时钟偏差均可能误报，应结合端口/HTTP检测判断。原六类监控 XLSX 自动包含此项并保留边框和固定行高；无需新增依赖、数据库迁移或重新审核，部署后端并重启即可。前端仅需按需补充类型/参数中文标签，不涉及布局修改。详见 [前端接口调用指南](docs/frontend-api-guide.md) 与 [后端接口清单](docs/backend-api-inventory.md)。

## 数据与备份

默认数据库为 `data/ai_review.db`，主要保存以下数据：

- 系统、系统别名、上传会话、审核任务、审核轮次、审核单项、负责人和审核通知记录；历史信息提取数据不迁移删除。
- 已有的系统信息档案、交维邮件、附件引用和发送审计历史（保留，不再由应用访问）。

SQLite 已启用 WAL。即使交维邮件功能已关闭，已有数据库和附件仍会保留；请继续备份数据库及既有 `data/handover_attachments` 目录。运行中应使用 SQLite Online Backup，或停服并完成 checkpoint 后再复制，不能只复制正在写入的 `.db` 主文件。

异步上传沿用现有依赖，无需新增 Python 或前端依赖。`init_db()` 自动创建 `review_uploads` 表和索引，不改变活动上传状态；回填脚本或单独调用 `init_db()` 不会中断正在上传的会话。中断恢复仅在 `main` 的 lifespan 服务启动阶段调用 `recover_interrupted_uploads`：将遗留的 `created/uploading/validating` 会话标记为 `failed/UPLOAD_INTERRUPTED`，删除这些会话的部分临时文件及已改名但尚未入队的正式孤立 ZIP；启动时另清理超过一天的临时上传文件。`review_queued` 上传会话保留任务关联，但现有审核任务重启逻辑会将遗留的 `queued/running` 任务标记为 `failed/REVIEW_TASK_INTERRUPTED`，需重新提交，不承诺恢复执行。部署时保留生产 `.env`、`data/`、`uploads/` 和 `outputs/`。

多人访问时，数据库读写接口通过同步路由或工作线程执行；审核详情/原始报告、进度时间线、人工确认、报告/清单导出和源文件预览使用独立重请求线程池，包含 JSON 编码。正式审核在独立进程中执行，材料解析和 AI 请求也使用受控子进程；Windows 通过 pywin32 Job Object 管理本次进程树，Mutex 防止同库重复启动协调器。审核任务仍逐个运行，并未增加并行审核数量。SQLite 连接设置 `busy_timeout=5000`，WAL 不代表可以部署多个 API 协调器。同名查询使用登记名/别名规范化索引；新版本启动自动补列和索引，不需要覆盖生产数据库。

任务查询新增可空字段：`phase`、`phase_label`、`current_file`、`completed_files`、`total_files`、`completed_items`、`total_items`、`last_progress_at`、`heartbeat_at`。旧任务和未进入相应阶段的字段可能为 null；计数用于展示当前阶段，不表示整轮百分比。运行任务约每 30 秒刷新心跳，进度写入按约 2 秒节流。详情见 [后端接口清单](docs/backend-api-inventory.md)。

解析按文件产出全文和内容块并复用结果；复审先按目标目录解析，必要时扩大索引；时间线先在 SQL 中过滤、计数和分页，再读取本页报告事实。任务和摘要消费循环在无待办时先做只读预检，减少空轮询写锁。

## 测试与构建

运行后端测试：

```powershell
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s backend\tests -p "test_*.py"
```

本次性能改动的完整后端回归于 2026-10-14 完成，共运行 232 项测试。唯一报告的问题是既有 OS ZIP 样本缺少 `附件一：多域维护组OS转维要求V1.0.docx`，与本次性能改动无关；该样本问题尚未修复。

构建前端：

```powershell
cd frontend
npm.cmd run build
```

当前仓库尚未配置前端自动化测试脚本，前端改动至少应执行生产构建并进行桌面、移动视口的关键流程检查。

隔离负载实测使用 42,026,878 字节 ZIP，10 个查询客户端同时查询系统列表、审核详情、活动任务及时间线，并发执行 2 次实际上传会话内容流、文件落盘、SQLite 操作、实际解压、3 个受控解析子进程（逐文件解析含 40 MiB 媒体的 DOCX、共 7,500 个数据行的 XLSX、12 页 PDF）、XLSX 报告导出及模拟 AI 等待。该次测试完成 677 次查询，查询错误 0，整体查询 P95 为 48.28 ms；两次上传均返回 202，分别耗时约 2.71、2.71 秒；负载测试全流程耗时 4.95 秒。结果记录在 `outputs/review-load-check.json`，测试场景见 `backend/tests/review_load_check.py`。这是本机 ASGI 隔离压测，未经过生产网络/代理，AI 等待为模拟，不代表生产服务器的响应保证。

测试通过同进程 ASGI 调用接口，不经过网络或静态服务代理；材料解析使用实际受控子进程，未调用真实 Office 或 AI。4.95 秒是上述负载测试耗时，不能视为真实完整审核耗时。这是隔离环境的一次实测，不保证服务器上的延迟、吞吐量或耗时。

## 运行注意事项

- 正式审核整体默认最多 3600 秒（`REVIEW_TASK_TIMEOUT`），单个材料解析子进程默认 300 秒（`REVIEW_FILE_TIMEOUT`），Office 转换默认 60 秒。任务超时标记 `REVIEW_TASK_TIMEOUT`；停机/重启后的活动任务标记中断，需重新提交，原上传 ZIP 和历史审核记录保留。
- `AI_TIMEOUT` 是 SDK 请求超时；`AI_TOTAL_TIMEOUT` 为单次 AI 请求子进程的整体响应时限，默认跟随 `AI_TIMEOUT`（默认 600 秒），覆盖响应读取。等待 AI 槽另有同等时限，每次重试单独计时；600 秒不是整轮审核或所有重试合计时限。SDK 自带重试关闭，提取/评分的 `AI_MAX_RETRIES` 默认 3 是实际请求次数预算，也计入格式回退请求。审核 AI 固定最多 3 槽，后台摘要单独 1 槽。
- 正式审核由单 API 协调器串行启动独立子进程；一次审核内部的检查项可按 `REVIEW_ITEM_CONCURRENCY` 有限并发。Uvicorn 保持 `--workers 1`，`BACKEND_RELOAD` 默认 false；同库重复协调器会拒绝启动。
- 上传接收和重请求各默认并发 2，槽满返回 `429 UPLOAD_BUSY` 或 `429 HEAVY_REQUEST_BUSY`，带 `Retry-After: 5`。详情/原始报告/进度 GET 额外允许最多 8 个等待者异步等待 1 秒；其余重请求直接拒绝，不无限积压。前端对该繁忙 GET 只自动重试一次，切换系统/轮次会取消旧请求；修改操作不自动重试。任务队列满仍为 `429 REVIEW_QUEUE_FULL`、`Retry-After: 30`。上传会话接收前会预留名额，闲置会话默认 15 分钟未开始、120 秒无数据或校验 300 秒后标记 `UPLOAD_SESSION_EXPIRED` 并释放系统占用；前端应按响应头延后重试，不把繁忙误报为上传中止。上传接收的数据库进度更新至少间隔 500 ms，结束时再刷新，避免高速上传频繁争用写锁。
- 日志默认写入 `outputs/logs/review-{YYYYMMDD}-{pid}.log`，日期取日志初始化时的本地日期；使用 `RotatingFileHandler` 按大小轮转，单文件上限 20 MiB（20 × 1024 × 1024 字节），保留 3 个备份（`.1`～`.3`）。日志初始化时按文件修改时间清理超过 8 天的 `review-*.log*` 文件。日志记录请求 ID、任务阶段、文件耗时、AI 槽等待及请求耗时；正常任务轮询访问日志降噪。静态服务代理设置连接超时 10 秒、连接池等待 5 秒、后端读取默认 300 秒、上传写入无数据默认 120 秒；超时返回 `504 PROXY_TIMEOUT` 或 `408 UPLOAD_IDLE_TIMEOUT`。
- 审核报告源文件预览支持 PDF、DOC、DOCX、XLS、XLSX；Office 文件需要在后端机器安装 LibreOffice，或用 `LIBREOFFICE_PATH` 指定 `soffice` 可执行文件。TXT 保留证据文本，不提供版式预览。
- 若已保存的证据原句无法在源文件中精确命中，仍可打开源文件 PDF，界面会说明未高亮；不会用相似内容代替证据。
- 若模型接口不支持 `response_format=json_object`，进程会在首次失败后缓存该结果，后续请求不再携带该参数，避免每次都打两枪。
- 上传接口只等待文件落盘和任务创建，不等待完整审核；前端通过短轮询获取任务终态。
- 同步调试审核接口默认关闭，仅可通过 `DEBUG_REVIEW_ENDPOINTS_ENABLED=true` 在本地诊断环境启用。
- `.doc` 优先本机 Word，Word 失败时回退 `antiword`；两者均不可用时仅该文件解析失败。`.docx`、`.xls`、`.xlsx` 原生解析失败或质量可疑时使用对应 Word/Excel，转换后保留原始文件名和段落/表格/行列位置。
- Word/Excel 转换前检查 OLE 文件头及正文流：旧 DOC/XLS 错命名为 `.docx`/`.xlsx` 时，仅在临时目录创建正确后缀的副本，不重命名原件。OLE 内嵌主题 ZIP 不会被误判为缺少正文的 DOCX；加密容器不当成旧 DOC。Word 失败日志包含出错阶段、HRESULT/SCODE 及具体 Office 消息。
- Office 转换串行执行，使用独立隐藏实例、只读打开、禁用宏和外部链接更新；默认单文件超时 60 秒（`OFFICE_AUTOMATION_TIMEOUT`），只清理经 PID、启动时间、可执行文件核验的本次实例，不按进程名批量终止 Office。转换结果和失败在当前解析任务内复用，任务结束清理临时文件。
- 本机 Office 自动化适用于已登录 Windows 用户通过终端/启动脚本运行；不建议作为无人值守 Windows 服务的唯一解析依赖。可设 `OFFICE_AUTOMATION_ENABLED=false` 禁用。密码、授权或修复弹窗可能仍导致超时，不能保证所有文件可解析。
- 如果 Office 在初始化、尚未记录进程身份时就挂起，不会为了清理而强杀所有 Word/Excel；这类极端情况可能需要人工检查残留实例。请在启动服务前以运行账号完成 Office 首次启动与授权。
- 文本质量检查只能检测空结果、替换字符和控制字符等明显异常；短文本会尝试 Office 复核，但有效短文本不会仅因长度不足被删除。无法仅凭字符比例证明正文完整或表格语义准确，应以具体材料验证。
- `ZIP_FILENAME_ENCODING` 默认是 `gbk`，适合常见 Windows 中文 ZIP；异常时可尝试 `utf-8` 或 `cp437`。
- 审核结果通知在后台发送，发送状态保存在数据库中，不经工作台或公开 API 展示。
- 当前数据按应用约定永久保留，并依赖操作系统 ACL 保护；生产部署需限制数据库、附件和备份目录访问权限。
