# 交维材料 AI 审核系统

这是一个面向交维验收场景的前后端工作台。上传人员填写系统名称、选择 B/M/S/S-OS 审核域并上传材料 ZIP 后，系统按模板规则匹配检查项，先提取必需字段和证据，再做 AI 语义审查与评分，最后生成可查询、可导出的审核报告。

系统支持完整审核、未通过项复审、人工确认通过、多域材料保存与历史追踪。B/M 共用 BM 模板；S-OS 属于 S 业务域，类型为 OS纳管。项目详情、评分边界和常见问题见 [系统架构与答疑](docs/system-architecture-and-faq.md)。

## 核心能力

- **审核报告**：解析 Word、Excel、PDF 和文本材料，输出检查项得分、通过/预警/未通过状态、材料覆盖率、整改建议、原始 JSON、PDF 和 XLSX 报告。
- **证据追踪**：报告中的结论保留来源文件、章节/表格位置和原文证据，未命中高亮的证据仍可打开源文件预览。
- **信息提取**：按审核轮次保存标准 XLSX 清单字段，供台账页面、报告导出和资产问答使用；资产概述使用 AI 生成，其他台账数据不做 AI 编造。
- **资产台账**：审核完成后同步 PostgreSQL 台账，支持查询、版本化写入、修改历史和外部系统集成，详见 [资产台账与数据库集成](docs/asset-ledger-integration.md)。
- **资产问答**：可选的单窗口助手，基于已保存的台账和审核结果回答系统、主机、中间件、负责人和交维进度等问题，详见 [资产检索 API 与接入说明](docs/asset-search-api-guide.md)。
- **负责人通知**：审核完成或人工确认通过后，按配置异步发送邮件。发送记录保存在数据库中，但工作台不展示发送状态。

B/M/S 缺少资产表但有有效接口清单时，仍会生成接口概述，并明确说明缺少资产表、无法确认资产配置。历史缺失概述会在消费记录时分批补生成，详见 [提取数据对接指南](docs/workbook-extraction-integration.md)。

## 安装与启动

### 环境要求

- Python 3.10 或更高版本。
- Node.js 20.19+ 或 22.12+，以及 npm。
- 可访问的 OpenAI 兼容模型接口。
- Git。
- 可选：解析旧版 `.doc` 时使用 Microsoft Word 或 `antiword`。

### 创建配置

```powershell
git clone <repository-url>
cd <项目目录>
Copy-Item .env.example .env
```

Linux 或 macOS 使用：

```bash
cp .env.example .env
```

至少填写审核模型配置：

```dotenv
AI_API_KEY=your-api-key
AI_BASE_URL=https://your-openai-compatible-endpoint/v1
AI_MODEL=your-model-name
```

`.env` 已被 Git 忽略。请勿提交真实 API Key、SMTP 密码或内网信息。

### 安装并启动后端

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt
python backend\scripts\manage_database.py upgrade
python backend\scripts\manage_admin.py init
cd backend
python main.py
```

Linux 或 macOS 对应使用 `python3 -m venv .venv`、`source .venv/bin/activate` 和正斜杠路径。默认端口下的入口：

- 健康检查：`http://127.0.0.1:8005/`
- OpenAPI 文档：`http://127.0.0.1:8005/docs`

首次登录需在服务器回环入口用 `admin/admin` 登录并改密。HTTPS、服务器密码重置和外部台账凭证见[登录认证运维](docs/login-authentication.md)。

如果提示 `No module named 'fitz'`，不要安装同名包 `fitz`。项目实际使用 PyMuPDF，当前导入名是 `pymupdf`：

```powershell
python -m pip uninstall -y fitz
python -m pip install --upgrade PyMuPDF
python -c "import pymupdf; print(pymupdf.__file__)"
```

请始终用启动服务的同一个 Python 解释器安装依赖。虚拟环境中不要单独使用 `pip`，建议使用 `.venv\Scripts\python.exe -m pip ...` 或 `.venv/bin/python -m pip ...`。

Windows 登录会话下，旧版 `.doc` 优先使用 Microsoft Word 转为临时 `.docx`，失败后回退 `antiword`。Windows 依赖清单包含 `pywin32`，它除了支持 Office COM，还用于审核进程树的 Job Object 和数据库协调器 Mutex，即使关闭 Office 自动化也必须安装。`.docx`、`.xls`、`.xlsx` 优先用 `python-docx`、`xlrd`、`openpyxl` 解析；结果异常或质量可疑时，再回退对应 Office 转换。

### 安装并启动前端

```powershell
cd frontend
npm ci
npm run build
cd ..\backend
python frontend_server.py
```

开发调试时另开终端运行：

```powershell
cd frontend
npm run dev
```

开发页面默认访问 `http://127.0.0.1:8000/`。不要让 Vite 和静态资源服务占用同一端口。

### 生产启动

Windows 服务器使用根目录 `project.bat`。启动和重启直接使用发布包中的 `frontend/dist`，静态服务通过 `backend/frontend_server.py` 提供页面和 `/api` 代理。前端有改动时，在构建机或候选发布目录显式执行 `project.bat --build-frontend`，将整份 `frontend/dist` 随代码发布。

重启前校验前端入口及资源、后端导入和 PostgreSQL 迁移版本。随后检测后端 `/api/health`、前端首页、入口脚本以及前端代理的 `/api/health`，全部通过才会报告成功。工具需要随代码发布 `wait-service.ps1`，使用服务器 `.env` 的 `BACKEND_PORT` 和 `FRONTEND_PORT`，两个监听地址应允许本机通过 `127.0.0.1` 访问。

```bat
project.bat --check
project.bat --start
project.bat --restart
project.bat --stop
```

计划任务直接调用 `project.bat --restart`，由脚本负责预检和启停。交互菜单继续可用，选项 `5` 显式构建前端。排查问题时可运行 `project.bat --foreground`，使用菜单启动或重启以查看前后端控制台。后端日志位于 `outputs/logs` 或 `LOG_DIR`。

生产配置示例：

```dotenv
FRONTEND_HOST=0.0.0.0
BACKEND_HOST=127.0.0.1
VITE_API_PROXY_TARGET=http://127.0.0.1:8005
BACKEND_RELOAD=false
```

内网访问只需放通 `FRONTEND_PORT`，不需要直接开放后端端口。生产保持单 API worker；同一数据库的第二个协调器会拒绝启动。

### 便携离线包

仅更新启动脚本与静态代理时，可在发布包标注的基线版本上覆盖 `project.bat`、`wait-service.ps1`、`backend/main.py` 和 `backend/frontend_server.py`。先在完整的候选目录运行 `project.bat --check`。部署时保留现有的 `frontend/dist`、`.env`、便携运行时和业务数据，停服覆盖后运行 `project.bat --start`。启动成功后访问首页并检查前端端口的 `/api/health`。

如果项目目录存在 `localinstall\runtime\python\python.exe`，`project.bat` 会优先使用该便携 Python。它是 embeddable runtime，默认不带 pip，因此在服务器上直接执行：

```bat
localinstall\runtime\python\python.exe -m pip install ...
```

会失败，这是正常现象。更新依赖时，在可联网的 Windows x64 机器上执行：

```bat
localinstall\export-dependencies.bat
```

脚本会按 `backend\requirements.txt` 重新下载 wheel，更新 `localinstall\manifests\requirements.txt`。完成后同步整个 `localinstall` 目录到服务器，执行 `localinstall\install-offline.bat`。不要只复制 `backend` 源码，也不要在服务器上安装名为 `fitz` 的包。

可用以下命令检查便携运行时：

```bat
localinstall\runtime\python\python.exe -c "import pymupdf,pythoncom,win32com.client,win32api,win32event,win32job,win32process; print(pymupdf.__file__); print('Office COM / Windows Job / Mutex OK')"
```

### PostgreSQL

后端仅支持 PostgreSQL，使用 psycopg 3。启动前在 `.env` 设置 `DATABASE_URL`，停服备份后使用 `python backend/scripts/manage_database.py upgrade` 升级结构，并用同一脚本的 `check` 验证版本。

历史 SQLite 可用独立迁移工具预检并导入空的 PostgreSQL 目标库。迁移、备份、导入和回滚步骤见 [PostgreSQL 部署与迁移](docs/postgresql-migration.md)。

资产校验升级的 Alembic revision 为 `20261202_01`。系统信息第 2 行校验系统名称与所属域，系统等级可留空。证书填报后逐行校验四项必填，容器内嵌和独立清单同一轮只填写一份。台账写入和审核报告均提供可定位至工作表和行号的错误详情，见 [资产台账接口手册](docs/asset-ledger-integration.md)。

## 配置说明

在工作台打开「系统设置」或访问 `/settings`。内网使用者可维护审核 AI、资产问答 AI、邮件、通知、通用文档解析服务、审核限制及部署参数。运行时字段用于保存后新开始的工作，数据库地址、端口等字段由页面写入 `.env`，并标出重启或重新构建要求。接口、密钥配置和服务器升级步骤见[运行设置接口与部署](docs/runtime-settings.md)。

后端启动时读取项目根目录 `.env`，但不会覆盖系统环境变量。前端 Vite 从项目根目录读取端口和代理配置。完整变量与默认值见 [.env.example](./.env.example)。

| 配置组 | 关键变量 | 说明 |
|---|---|---|
| 服务地址 | `BACKEND_HOST`、`BACKEND_PORT`、`FRONTEND_HOST`、`FRONTEND_PORT`、`BACKEND_RELOAD` | 配置监听地址、端口和后端热重载 |
| API 代理 | `VITE_API_PROXY_TARGET` | 前端把 `/api` 请求代理到后端 |
| 数据存储 | `DATABASE_URL`、`UPLOAD_DIR`、`OUTPUT_DIR` | 配置数据库、上传和输出目录 |
| 普通读取连接预留 | `DATABASE_RESERVED_READ_CONNECTIONS` | 默认从主库连接总上限划出 3 个给普通读取和会话校验，设为 `0` 沿用共池。重启后生效 |
| 日志 | `LOG_DIR` | 默认 `outputs/logs`，按大小轮转并清理过期日志 |
| 审核 AI | `AI_API_KEY`、`AI_BASE_URL`、`AI_MODEL`、`AI_THINKING_TYPE`、`AI_REASONING_EFFORT` | 配置审核模型和思考模式 |
| 审核限制 | `AI_TIMEOUT`、`AI_TOTAL_TIMEOUT`、`AI_MAX_RETRIES`、`REVIEW_*` | 配置 AI 超时、重试、上传大小、任务队列和检查项并发 |
| 请求并发 | `API_UPLOAD_CONCURRENCY`、`API_HEAVY_CONCURRENCY` | 控制上传接收和重请求并发；超限返回 429 |
| 材料解析 | `MATERIAL_CLASSIFICATION_*`、`MATERIAL_PRIVACY_REDACTION_ENABLED`、`DOCUMENT_SERVICE_URL`、`DOCUMENT_SERVICE_TOKEN`、`OFFICE_*`、`ANTIWORD_*`、`ZIP_FILENAME_ENCODING` | 控制证据分类、脱敏、独立文档解析服务（成对配置；已覆盖审核解析、Office 预览与资产文档索引，仅两字段都为空才走本机链路，远端失败不回退，见[运行设置接口与部署](docs/runtime-settings.md)）、本机 Office 转换参数（暂保留，正式切换后清理）和 ZIP 编码 |
| 通知 | `NOTIFICATION_ENABLED`、`SMTP_*` | 控制审核结果邮件 |
| 资产问答 | `ASSET_QA_ENABLED`、`ASSET_QA_AI_*` | 可选启用 PostgreSQL 台账问答，详见资产检索文档 |

审核结果邮件默认关闭。启用时至少配置：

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
| 前端 | Vue 3、Vite 8、Tailwind CSS 4、Motion、Lucide Icons |
| HTTP 客户端 | Axios |
| 后端 | Python、FastAPI、Uvicorn |
| 数据库 | SQLAlchemy 2、PostgreSQL、psycopg 3 |
| AI | OpenAI Python SDK、OpenAI 兼容 Chat Completions API |
| 解析 | python-docx、openpyxl、xlrd、pdfplumber、chardet、antiword、pywin32（Windows） |
| 报告 | ReportLab、Beautiful Soup、Python `smtplib` |
| 远程请求 | HTTPX |

## 核心使用流程

### 上传材料

1. 在上传页填写系统名称并选择 B/M/S/S-OS。
2. 调用同名冲突候选接口，确认是新建系统还是已有系统的新一轮审核。
3. 创建异步上传会话。
4. 传输原始 ZIP；前端展示字节和百分比进度。
5. ZIP 接收并通过元数据校验后自动入队，返回审核任务 ID。

接口调用要点：

- 新系统：`task_type=new_full`，提交 `system_name`、`domain`、文件名、大小和 `contacts`。
- 已有系统：`task_type=existing_full`，提交 `system_id` 和 `domain`。更新已有域传该域最新 `base_run_id`；新增域可省略 `material_domain_action`，或显式传 `add_domain`。
- 切换域：目标域没有历史材料时，传 `material_domain_action=switch_domain`，并提交 `source_review_domain` 和源域最新 `source_base_run_id`；不要传目标域 `base_run_id`。切换成功后删除源域历史。
- 复审：`task_type=recheck`，提交该域基准轮次。
- 同一系统可并存 B/M/S/S-OS 材料，切换或更新一个域不影响其他域材料、负责人和名称。
- 收到上传会话 `201` 后，调用 `PUT /api/review-uploads/{upload_id}/content`。
- 收到入队 `202` 后轮询任务，不要把上传 100% 当成审核完成。

创建会话前可使用 `GET /api/systems/name-conflicts?system_name=...`。返回的同名候选会展示规范化后的名称。选择已有系统则继续该 `system_id`；要新建系统必须把名称改成无冲突值。后端会再次复核名称占用，防止并发重复创建。

上传取消先调用 `DELETE /api/review-uploads/{upload_id}`，确认 `cancelled` 后再中止本地上传控制器。已入队会话返回 `409`，此时应查询审核任务并恢复跟踪，不能显示为取消成功。创建会话请求尚未返回时，前端应记录取消意图，拿到 ID 后直接调用 DELETE，不要开始内容上传。

### 完整审核

```text
上传 ZIP
  -> 安全解压并过滤临时文件
  -> 校验所选域的材料结构
  -> 按 rules.json 匹配检查项
  -> 建立全文和章节/表格索引
  -> 检查项有限并发，逐步扩大证据检索范围
  -> 逐项解析材料、提取必需字段、规则预判、AI 评分
  -> 汇总检查结果、整改清单和材料覆盖率
  -> 保存系统、审核轮次、单项结果和原始 JSON
```

域结构与材料命名或目录不匹配时，审核会提前失败并提示调整材料或修改所选域。

### 未通过项复审

```text
选择未通过系统
  -> 读取最新审核轮次
  -> 提取未通过检查项
  -> 对整改 ZIP 只运行目标检查项
  -> 沿用上一轮已通过项
  -> 合并覆盖率并重新计算汇总
  -> 保存新的 recheck 轮次
```

复审不重跑上一轮已通过项。若整轮状态仍未通过，系统继续列为未通过。

## 评分规则

每个检查项满分 100 分，80 分是分数线。

- **通过**：达到 80 分，无关键项缺失，无关键语义问题。
- **预警**：规则结论仍通过，但存在普通项缺失或解析疑点；状态为 `warning`。
- **未通过**：分数低于 80、有关键项缺失或有关键语义问题；状态为 `failed`。

补充规则：

- 关键项缺失不能用其他字段的高分抵消。
- 语义问题必须引用材料原文，并满足三个条件：属于关键语义字段、明确确认问题、说明具体交维影响。否则只作预警，不自动阻断。
- 疑似测试地址、无意义数字 URL 或待核实描述默认预警；数字路径本身不代表地址无效。
- 普通项默认适用；材料或模板明确标注不适用时跳过。每个确认缺失的普通项扣 1 分，每个检查项最多扣 10 分。
- 新版资产、接口及 OS 清单先按表、行核验必填要求。必填缺失扣完整性分且不通过，单项最终最高 79 分。普通项扣分后低于 80 分也不通过；整轮均分只供参考。
- 新版容器、证书及数据库源清单可留空；已有实际数据时按对应表核验行级必填。主机至少有一类有效记录，新版空表不清空已有台账。详细填报规则见[新版材料适配计划](docs/superpowers/plans/2026-12-03-new-asset-template-adaptation-plan.md)。
- AI 评分不可用时按确定性规则降级；无法满足规则的检查项判为未通过。
- 整轮只有 `passed` 和 `failed`。存在任一未通过检查项时，整轮未通过。

## 审核范围

### BM 域（10 项）

统一服务台、监控服务、巡检服务、系统故障处理服务、业务连续性保障服务、安全加固服务、工程管理、资产配置管理、资源容量管理、后台账号管理。

### S 域（6 项）

监控服务、系统故障处理服务、业务连续性保障服务、工程管理、资产配置管理、后台账号管理。

BM/S 的容器资产清单为可选材料。新版 BM 使用 `8.资产配置管理/8.2 容器资产清单.xlsx`，S 使用 `5.资产配置管理/5.2 容器资产清单.xlsx`。未提交不扣分，提交后检查实际部署记录，跳过分组标题和示例行。每轮保留独立快照，无材料的人工确认通过可继承历史结论。OS 没有容器资产清单。

容器模板下载 ID：

- `container-v1.2`：`统一运维纳管文档_BM域_容器_V1.2.zip`
- `s-container-v2.1`：`统一运维纳管文档_S域_容器_V2.1.zip`

普通 BM/S/OS 模板继续提供。部署时需同步 `resources/material-templates/`。

### S-OS 域（11 项）

交维设备清单、安全评估、主机镜像配置、高可用演练、故障记录、监控交接、备份策略、集成方案、网络策略审核、日志保留、后台账号。检查依据 `统一运维纳管文档_OS操作系统_V1` 的更新模板；已删除的 1.3 不作为缺项。

OS 材料的关键项检查真实设备/IP/OS 版本、安全报告与结论、更新源方案、演练或适用性结论、故障记录说明、监控接入、备份对象与策略、实际集成方案、网络策略与合规结论、日志保留配置、实际账号及主机关联。示例数据、规范说明、空白表格和只有关键词的段落不能替代实际证据。

OS 标准清单使用 `GET /api/systems/{system_id}/extractions` 返回：

- `devices`：1.1 交维设备清单、文件系统规划、用户规划、网络映射关系。
- `accounts`：11.1 主机账号清单。

接口按原表头和行返回，不使用 AI 生成摘要。6.1 只审核、不提取。账号密码列不进入台账、比较快照、审核 AI 输入或证据预览；账号表公式和批注会同步清除。原始上传 ZIP 保留原文件。复审重新提取本轮提供的清单，缺失表沿用可用历史，旧轮快照不覆盖。

OS 分类使用 `review_domain=S-OS`、`domain=S`、`system_type=OS纳管`，工作簿见 `workbooks.devices/accounts`。

## 主要 API

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/review-uploads` | 创建异步 ZIP 上传会话 |
| `PUT` | `/api/review-uploads/{upload_id}/content` | 上传原始 ZIP，完成后自动入队 |
| `GET` | `/api/review-uploads/{upload_id}` | 查询上传字节、百分比、阶段和错误 |
| `DELETE` | `/api/review-uploads/{upload_id}` | 取消未入队上传会话 |
| `POST` | `/api/systems/{system_id}/force-pass` | 基于最新未通过轮次人工确认通过 |
| `GET` | `/api/review-tasks/{task_id}` | 查询单个审核任务 |
| `GET` | `/api/review-tasks?active=true` | 查询排队中和审核中的任务 |
| `GET` | `/api/review-tasks?recent=true&limit=20` | 查询最近任务 |
| `GET` | `/api/systems` | 获取系统列表 |
| `PUT` | `/api/systems/{system_id}/alias` | 设置或清除系统别名 |
| `GET` | `/api/systems/{system_id}/runs` | 获取系统审核历史 |
| `GET` | `/api/review-runs/{run_id}` | 获取审核详情 |
| `GET` | `/api/review-runs/{run_id}/raw` | 获取原始与合并报告 |
| `GET` | `/api/review-runs/{run_id}/report.pdf` | 下载 PDF 报告 |
| `GET` | `/api/review-runs/{run_id}/report.xlsx` | 下载 XLSX 报告 |
| `GET` | `/api/material-templates` | 获取模板列表 |
| `GET` | `/api/material-templates/{template_id}/download` | 下载指定模板 |
| `GET/PUT` | `/api/systems/{system_id}/contacts` | 查询或覆盖负责人 |

`/api/review-runs/{run_id}/notifications` 和确认交维邮件相关 API 已不再注册。历史通知记录继续保留在数据库中，但不提供应用内入口。`POST /api/review`、`POST /api/test/raw` 和 `POST /api/test/pipeline` 是调试接口，生产默认关闭。

完整后端路径见 [后端接口清单](docs/backend-api-inventory.md)；前端调用建议见 [前端接口调用指南](docs/frontend-api-guide.md)；多域上传与切换见 [多域材料接口指南](docs/multi-domain-api-guide.md)。

## 项目结构

```text
项目根目录/
├── .env.example              # 可提交的环境变量模板
├── backend/
│   ├── main.py               # FastAPI 入口、审核与历史接口
│   ├── config.py             # 环境变量和路径配置
│   ├── rules.json            # 审核规则、字段和同义词
│   ├── db/                   # SQLAlchemy 模型、会话和初始化
│   ├── migrations/           # PostgreSQL schema 迁移
│   ├── pipeline/             # 解压、识别、解析、证据检索、AI 审核和报告构建
│   ├── services/             # 审核、复审、邮件通知和 PDF 服务
│   ├── tests/                # 后端自动化测试
│   └── utils/                # 文本和时间处理
├── frontend/
│   ├── src/App.vue           # 系统与审核工作台
│   ├── src/api/              # Axios API 封装
│   ├── src/components/       # 审核、信息提取和负责人组件
│   └── vite.config.js        # Vite 服务和后端代理
├── resources/
│   └── material-templates/   # 随项目分发的正式模板
├── data/                     # 运行时数据和历史备份
├── uploads/                  # 上传 ZIP 留存目录
└── outputs/                  # 输出目录
```

`data/`、`uploads/`、`outputs/`、`材料/` 和真实 `.env` 已被 `.gitignore` 忽略。

## 数据、备份与并发

生产数据包括系统、别名、上传会话、审核任务、审核轮次、检查项、负责人、通知记录、信息提取快照和 PostgreSQL 台账。即使交维邮件功能关闭，历史邮件和附件仍会保留。

使用 `pg_dump` 备份 PostgreSQL，并验证备份可恢复。生产目录中的 `.env`、`data/`、`uploads/` 和 `outputs/` 须单独保留。回滚时恢复匹配代码版本的 PostgreSQL 备份。

审核使用单 API 协调器串行启动独立子进程；一次审核内部的检查项可按 `REVIEW_ITEM_CONCURRENCY` 有限并发。Windows 通过 pywin32 Job Object 管理本次审核进程树，并使用 Mutex 防止同库重复启动协调器。

上传接收和重请求各有默认并发 2。槽满时返回 `429 UPLOAD_BUSY`、`429 HEAVY_REQUEST_BUSY` 或 `429 REVIEW_QUEUE_FULL`，响应头包含 `Retry-After`。前端应按响应头延后重试，不要把繁忙误报为上传失败。上传进度写入至少间隔 500 ms，避免高速上传频繁争用数据库写锁。

审核任务提供阶段、心跳、文件计数、检查项计数和最近进度字段。旧任务或未进入对应阶段的部分字段为 null。任务心跳约 30 秒刷新，进度写入约 2 秒节流。字段含义见 [后端接口清单](docs/backend-api-inventory.md)。

## 测试与构建

运行后端测试：

```powershell
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s backend\tests -p "test_*.py"
```

构建前端：

```powershell
cd frontend
npm run build
```

当前仓库未配置前端自动化测试。前端改动至少要完成生产构建，并检查桌面和移动视口下的关键流程。

负载测试脚本位于 `backend/tests/review_load_check.py`，历史结果可参考 `outputs/review-load-check.json`。隔离压测未经过生产网络、代理和真实 AI，不能当作生产耗时承诺。

## 运行注意事项

- 正式审核整体默认最多 3600 秒；单个材料解析默认最多 300 秒；Office 转换默认最多 60 秒。超时任务标记为失败，原上传 ZIP 和历史审核记录保留。
- `AI_TIMEOUT` 是 SDK 请求超时；`AI_TOTAL_TIMEOUT` 是单次 AI 请求子进程的整体响应时限。每次重试单独计时，默认重试预算由 `AI_MAX_RETRIES` 控制。
- 审核 AI 默认最多 3 个并发槽，后台摘要单独使用 1 个槽。资产问答使用独立配置和执行槽，但不抢占审核模型槽。
- 上传默认限制 200 MiB。入队前检查 ZIP 条目数量和声明解压大小，拒绝越界路径和加密条目；完整解压和 CRC 校验由审核 worker 执行。
- 服务重启后，遗留的排队或运行中审核任务标记为中断，需要重新提交；已入队上传会话保留任务关联。
- 日志默认写入 `outputs/logs/review-{YYYYMMDD}-{pid}.log`，单文件 20 MiB，保留 3 个备份，初始化时清理超过 8 天的匹配日志。
- 静态服务代理 `/api` 的连接超时 10 秒、连接池等待 5 秒、后端读取默认 300 秒、上传写入无数据默认 120 秒。
- 源文件预览支持 PDF、DOC、DOCX、XLS 和 XLSX。TXT 保留证据文本，不提供版式预览。
- Office 转换使用独立隐藏实例、只读打开、禁用宏和外部链接更新，并在 Windows Job 中登记和清理专用进程。Word/Excel 转换前会检查 OLE 文件头和正文流，避免把错命名文件误判为 DOCX 或旧 DOC。修复细节见 [Office 进程清理修复](docs/office-process-cleanup.md)。
- Office 自动化适合已登录 Windows 用户通过终端或启动脚本运行，不建议作为无人值守 Windows 服务的唯一解析依赖。可设 `OFFICE_AUTOMATION_ENABLED=false` 禁用。
- `.doc` 优先使用 Word，失败后回退 `antiword`。两者都不可用时，仅该文件解析失败，不会终止整轮审核。
- `ZIP_FILENAME_ENCODING` 默认 `gbk`，适合常见 Windows 中文 ZIP；异常时可尝试 `utf-8` 或 `cp437`。
- 数据按应用约定长期保留，不因管理界面刷新自动清理。生产部署需使用操作系统 ACL 限制数据库、附件和备份目录访问权限。
