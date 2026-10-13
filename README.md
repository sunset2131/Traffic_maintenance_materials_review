# 交维材料 AI 审核系统

交维材料 AI 审核系统是一个面向交维验收场景的前后端工作台。用户上传包含 Word、Excel、PDF、TXT 等材料的 ZIP 压缩包后，系统会自动识别 BM、S 或 OS 域，按规则匹配检查项，通过“AI 必需字段提取 + AI 评分决策”的双阶段流程生成审核报告，并持久化每次完整审核和复审记录。

后端已移除独立的主机、接口、账号、程序信息提取功能。材料全文与章节／表格解析仅用于纳管材料审核、证据检索和评分；审核接口不再返回 `extracted_information`。历史数据库中的旧提取数据保留但不再通过报告接口暴露，前端相关页面后续单独调整。

审核结束后，系统可按配置异步发送审核结果邮件。为简化工作台，通知发送记录及成功、失败状态不在界面展示；原有记录继续保留在数据库中。确认交维邮件编辑和发送功能已关闭，已有邮件及发送审计数据不会删除。

## 当前进度

## 审核评分与结果状态

- 每个检查项按 100 分制评分，80 分为分数线；关键项缺失、关键语义问题或分数低于 80 时，该检查项不通过。关键项不能用其它字段的高分抵消。
- 普通项默认适用。仅当材料或模板明确标注不适用时跳过；每个确认缺失的普通项扣 1 分，每个检查项最多扣 10 分。普通项缺失会产生预警，但不单独判为不通过。
- 检查项状态仅为 `passed`（通过）、`warning`（有普通项缺失或解析疑点，但规则结论仍通过）和 `failed`（不通过）。AI 评分不可用时按确定性规则降级；无法满足规则的检查项判为未通过。
- 整轮仅有 `passed`（通过）或 `failed`（未通过）两种状态。存在未通过检查项则整轮未通过；其余情况整轮通过，预警项计入通过并单独统计。
- 部分复审仅重新审核需要处理的检查项，未重审项目沿用上一轮结论；整轮状态与统计基于合并后的全部检查项。

当前版本已经具备可用的完整业务链路：

- 完整审核：上传 ZIP、识别系统与域、解析材料、执行双阶段 AI 审核并保存结果。
- 后台任务：正式审核提交后立即返回任务 ID，由单 Worker 串行执行；审核期间可以继续查看其他系统和历史报告。
- 审核复查：只复审上一轮未通过项，再与上一轮已通过结果合并。
- 审核证据检索：共用全文与章节／表格索引，按检查项逐步扩大检索范围，保留原文证据和位置。
- 审核工作台：系统列表、别名管理、审核历史、报告详情、整改清单、原始 JSON 和 PDF 导出；原信息提取页面尚待前端移除。
- 负责人和邮件通知：维护系统负责人，在审核完成或人工确认通过后按配置异步发送邮件；通知记录保留在数据库，不在工作台显示发送结果。
- 数据持久化：SQLite 保存系统及别名、审核轮次、检查项、负责人和历史通知记录；已有信息提取、交维邮件及发送审计数据保留。

## 安装与启动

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

Windows 登录会话下，旧版 `.doc` 优先使用本机 Microsoft Word 转成临时 `.docx`，失败后再用 `antiword`；`.docx`、`.xls`、`.xlsx` 保持 `python-docx`、`xlrd`、`openpyxl` 优先，异常、空结果或可疑文本时使用 Word/Excel 转换回退。Windows 依赖清单包含 `pywin32`，还需要安装并完成 Word/Excel 首次启动与授权。Word 不可用或非 Windows 环境下，如需解析 `.doc`，请安装 `antiword` 并加入 `PATH`，或设置 `ANTIWORD_PATH`。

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
localinstall\runtime\python\python.exe -c "import pymupdf; print(pymupdf.__file__)"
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

将项目迁移到服务器后，先停止旧服务并覆盖项目代码，执行 `localinstall\install-offline.bat`，再通过 `project.bat` 启动。内网设备访问时，设置 `.env` 中的 `FRONTEND_HOST=0.0.0.0`，确认 `FRONTEND_PORT` 已在服务器防火墙放通；`VITE_API_PROXY_TARGET` 仍指向服务器本机后端，例如 `http://127.0.0.1:8005`。不必直接对外开放后端端口。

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
| 服务地址 | `BACKEND_HOST`、`BACKEND_PORT`、`FRONTEND_HOST`、`FRONTEND_PORT` | 本地监听地址和端口 |
| API 代理 | `VITE_API_PROXY_TARGET` | 前端静态服务及 Vite 将 `/api` 请求代理到后端 |
| 数据存储 | `DATABASE_URL`、`UPLOAD_DIR`、`OUTPUT_DIR` | SQLite、上传文件和输出目录 |
| 审核 AI | `AI_API_KEY`、`AI_BASE_URL`、`AI_MODEL` | 双阶段审核使用的 OpenAI 兼容接口 |
| 思考模式 | `AI_THINKING_TYPE`、`AI_REASONING_EFFORT` | GLM 深度思考开关与推理强度；默认 `enabled` + `low` |
| 审核限制 | `AI_TIMEOUT`、`AI_MAX_RETRIES`、`MAX_TEXT_LENGTH` | 单次模型请求和输入长度限制 |
| 审核任务 | `REVIEW_MAX_UPLOAD_BYTES`、`REVIEW_MAX_QUEUED_TASKS`、`REVIEW_ITEM_CONCURRENCY`、`DEBUG_REVIEW_ENDPOINTS_ENABLED` | 上传大小、排队上限、一次审核内检查项并发数（默认 3，最大 8）和同步调试接口开关 |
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

### 完整审核

```text
上传 ZIP
  -> 安全解压并过滤临时文件
  -> 识别 BM/S/OS 域和系统名称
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

### OS 域（11 项）

交维设备清单、安全评估、主机镜像配置、高可用演练、故障记录、监控交接、备份策略、集成方案、网络策略审核、日志保留、后台账号。依据 `统一运维纳管文档_OS操作系统_V1` 更新后的模板检查，已删除的 1.3 不作为缺项。

普通项仍每项缺失扣 1 分、每检查项最多扣 10 分；有明确证据的不适用项不扣分。关键项检查真实设备/IP/OS版本、安全报告与结论、更新源方案、演练或适用性结论、故障记录说明、监控接入、备份对象与策略、实际集成方案、网络策略与合规结论、日志保留配置、实际账号及主机关联。示例数据、规范说明、空白表格和只有关键词的段落均不能替代实际证据。无需集群、Windows无yum、无历史故障等应按实际适用性判断；未批准的明确安全风险、未整改的不合规网络策略或明确低于要求的日志保留周期不能仅以高分通过。

OS 标准清单提取使用原有 `/api/systems/{system_id}/extractions` 接口，返回 `devices`（1.1 的交维设备清单、文件系统规划、用户规划、网络映射关系全部四个工作表）和 `accounts`（11.1 主机账号清单）。按原表头/行返回，不用 AI 生成摘要；6.1 只审核、不提取。账号密码列不进入台账、比较快照、审核 AI 输入或证据预览，账号表的公式和批注同步清除。原始上传 ZIP 保留原文件。复审重新提取本轮提供的清单、比较工作表变化，缺表沿用可用历史，旧轮快照不覆盖。

旧 SQLite 数据库启动时自动扩展工作簿类型约束并保留原快照，不需要覆盖生产数据库；依赖沿用现有 openpyxl，离线安装包无需新增依赖。前端需自行支持 `domain=OS` 以及 `workbooks.devices/accounts`，后端不修改前端页面。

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
| `POST` | `/api/review/full` | 上传新系统材料，创建后台完整审核任务并返回 `202` |
| `POST` | `/api/systems/{system_id}/review/full` | 为已有系统创建后台完整审核任务 |
| `POST` | `/api/systems/{system_id}/recheck` | 创建未通过项复审任务；最新轮次已通过时不创建任务 |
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
| `GET` | `/api/material-templates/{template_id}/download` | 下载指定模板 ZIP；当前 ID：`container-v1.2`、`bm-v2.1`、`s-v2.1`、`os-v1` |
| `GET/PUT` | `/api/systems/{system_id}/contacts` | 查询或覆盖负责人 |
`/api/review-runs/{run_id}/notifications` 和确认交维邮件相关 API 已不再注册。原审核通知记录及交维邮件历史仍保留在数据库中，但不提供应用内查询或发送入口。`POST /api/review`、`POST /api/test/raw` 和 `POST /api/test/pipeline` 是保留的调试接口。

## 数据与备份

默认数据库为 `data/ai_review.db`，主要保存以下数据：

- 系统、系统别名、审核轮次、审核单项、负责人和审核通知记录；历史信息提取数据不迁移删除。
- 已有的系统信息档案、交维邮件、附件引用和发送审计历史（保留，不再由应用访问）。

SQLite 已启用 WAL。即使交维邮件功能已关闭，已有数据库和附件仍会保留；请继续备份数据库及既有 `data/handover_attachments` 目录。运行中应使用 SQLite Online Backup，或停服并完成 checkpoint 后再复制，不能只复制正在写入的 `.db` 主文件。

## 测试与构建

运行后端测试：

```powershell
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s backend\tests -p "test_*.py"
```

构建前端：

```powershell
cd frontend
npm.cmd run build
```

当前仓库尚未配置前端自动化测试脚本，前端改动至少应执行生产构建并进行桌面、移动视口的关键流程检查。

## 运行注意事项

- `AI_TIMEOUT` 只限制单次模型调用。一次审核包含多次调用，总耗时可能明显更长。
- 正式审核任务队列仍是进程内单 Worker；一次审核内部的检查项可按 `REVIEW_ITEM_CONCURRENCY` 有限并发。Uvicorn 必须保持 `--workers 1`；多进程或多实例部署不在当前任务队列保证范围内。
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
