# 交维材料 AI 审核系统

交维材料 AI 审核系统是一个面向交维验收场景的前后端工作台。用户上传包含 Word、Excel、PDF、TXT 等材料的 ZIP 压缩包后，系统会自动识别 BM 域或 S 域，按规则匹配检查项，通过“AI 必需字段提取 + AI 评分决策”的双阶段流程生成审核报告，并持久化每次完整审核和复审记录。

审核同时会通过独立旁路扫描本轮 ZIP 的全部可读文本，汇总主机、接口/URL 和账号信息及其来源证据。该旁路的结果或失败都不会改变审核评分、整改建议或通过状态。

审核通过后，系统还可以生成确认交维邮件。邮件支持富文本编辑、To/Cc 管理、XLSX 导入、附件、审核 PDF、CID 内嵌图片、测试发送、多次正式发送、不可变历史快照以及发送结果未知时的人工对账。

## 当前进度

当前版本已经具备可用的完整业务链路：

- 完整审核：上传 ZIP、识别系统与域、解析材料、执行双阶段 AI 审核并保存结果。
- 后台任务：正式审核提交后立即返回任务 ID，由单 Worker 串行执行；审核期间可以继续查看其他系统和历史报告。
- 审核复查：只复审上一轮未通过项，再与上一轮已通过结果合并。
- 信息提取：程序全量枚举主机、URL 等核心标识，可选单次 AI 补充非关键属性，并保留来源和证据。
- 审核工作台：系统列表、别名管理、审核历史、报告详情、信息提取、整改清单、原始 JSON 和 PDF 导出。
- 负责人和通知：维护系统负责人，在完整审核或复审后发送审核结果邮件并记录状态。
- 确认交维邮件：审核通过后生成并持续编辑一封 current 邮件，允许多次正式发送。
- 邮件审计：冻结每次发送时的正文、To/Cc、附件、CID 图片和 revision，保留逐地址结果和跨审核轮次历史。
- 失败恢复：SMTP 结果未知时进入 Pending 并冻结写操作；人工对账后恢复。失败或部分失败通过面向完整当前名单的再次正式发送处理。
- 数据持久化：SQLite 保存系统及别名、审核轮次、检查项、信息提取报告、联系人、通知、邮件草稿和发送审计数据。

确认交维发送默认关闭。审核功能可以独立运行，只有在 SMTP、来源 Origin 和客户端 CIDR 等配置完整后才应启用真实发送。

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

如果材料中包含旧版 `.doc` 文件，请安装 `antiword` 并确保它在 `PATH` 中，或在 `.env` 中设置 `ANTIWORD_PATH`。

### 4.1 便携离线包的依赖更新

如果通过根目录的 `project.bat` 启动，且项目目录包含 `localinstall\runtime\python\python.exe`，启动器会优先使用这个便携 Python。它是 Python embeddable runtime，默认不包含 `pip`，因此下面的命令会失败，这是正常现象：

```bat
localinstall\runtime\python\python.exe -m pip install ...
```

便携包需要在一台可以访问 Python 官方源的 Windows x64 机器上重新生成。请在项目根目录执行：

```bat
localinstall\export-dependencies.bat
```

该脚本会根据当前 `backend\requirements.txt` 重新下载并安装所有 Python wheel，包括 `PyMuPDF`，同时更新 `localinstall\manifests\requirements.txt`。生成完成后，将整个 `localinstall` 目录复制到服务器，再执行 `localinstall\install-offline.bat`。不要只复制 `backend` 源码，也不要在服务器上安装名为 `fitz` 的包。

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

打开第二个终端：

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
| API 代理 | `VITE_API_PROXY_TARGET` | Vite 将 `/api` 请求代理到后端 |
| 数据存储 | `DATABASE_URL`、`UPLOAD_DIR`、`OUTPUT_DIR` | SQLite、上传文件和输出目录 |
| 审核 AI | `AI_API_KEY`、`AI_BASE_URL`、`AI_MODEL` | 双阶段审核使用的 OpenAI 兼容接口 |
| 思考模式 | `AI_THINKING_TYPE`、`AI_REASONING_EFFORT` | GLM 深度思考开关与推理强度；默认 `enabled` + `low` |
| 审核限制 | `AI_TIMEOUT`、`AI_MAX_RETRIES`、`MAX_TEXT_LENGTH` | 单次模型请求和输入长度限制 |
| 审核任务 | `REVIEW_MAX_UPLOAD_BYTES`、`REVIEW_MAX_QUEUED_TASKS`、`REVIEW_ITEM_CONCURRENCY`、`DEBUG_REVIEW_ENDPOINTS_ENABLED` | 上传大小、排队上限、一次审核内检查项并发数（默认 3，最大 8）和同步调试接口开关 |
| 信息提取 | `ENTITY_EXTRACTION_ENABLED`、`ENTITY_INFORMATION_ENABLED` | 控制非关键属性的 AI 补充，以及信息提取结果和页面是否显示 |
| 材料脱敏 | `MATERIAL_PRIVACY_REDACTION_ENABLED` | 控制审核报告、历史记录和 PDF/XLSX 导出中的 IP、URL、邮箱、电话、主机名和联系人是否脱敏；默认 `true` |
| 审核通知 | `NOTIFICATION_ENABLED`、`SMTP_*` | 审核结束后的负责人邮件通知 |
| 交维发送 | `HANDOVER_DELIVERY_ENABLED`、`HANDOVER_ALLOWED_ORIGINS`、`HANDOVER_ALLOWED_CLIENT_CIDRS` | 真实发送开关和请求边界 |
| 档案 AI | `HANDOVER_PROFILE_AI_*` | 可选的独立内部模型；未配置时使用确定性归并 |
| 邮件资源 | `HANDOVER_ATTACHMENT_DIR`、`HANDOVER_MAX_*`、`HANDOVER_REMOTE_IMAGE_*` | 附件、正文、导入和远程图片限制 |
| 文档解析 | `ANTIWORD_PATH`、`ANTIWORD_MAP`、`ZIP_FILENAME_ENCODING` | 旧 Word 和 ZIP 中文文件名处理 |

完整配置项和安全默认值见 [.env.example](./.env.example)。

### 启用真实邮件发送

真实发送至少需要配置：

```dotenv
HANDOVER_DELIVERY_ENABLED=true
HANDOVER_ALLOWED_ORIGINS=http://127.0.0.1:8000
HANDOVER_ALLOWED_CLIENT_CIDRS=127.0.0.1/32
HANDOVER_REPLY_TO=reply@example.com

SMTP_HOST=smtp.example.com
SMTP_PORT=465
SMTP_USERNAME=your-user
SMTP_PASSWORD=your-password
SMTP_FROM=noreply@example.com
SMTP_USE_SSL=true
```

所有确认交维写请求必须携带允许的 `Origin` 和 `X-Handover-Request: 1`。只有来自可信代理 CIDR 的请求才可以通过 `X-Forwarded-For` 提供客户端地址。生产环境应使用精确 Origin、最小 CIDR 范围和 HTTPS。

## 技术栈

| 层 | 技术 |
|---|---|
| 前端框架 | Vue 3、Vite 8 |
| UI 与交互 | Tailwind CSS 4、Motion、Lucide Icons |
| 富文本编辑 | Tiptap 3 |
| HTML 源码编辑 | CodeMirror 6 |
| HTTP 客户端 | Axios |
| 后端框架 | Python、FastAPI、Uvicorn |
| ORM 与数据库 | SQLAlchemy 2、SQLite（WAL） |
| AI 接口 | OpenAI Python SDK、OpenAI 兼容 Chat Completions API |
| 文档解析 | python-docx、antiword、openpyxl、xlrd、pdfplumber、chardet |
| PDF 生成 | ReportLab |
| HTML 处理 | Beautiful Soup |
| 远程资源请求 | HTTPX |
| 邮件发送 | Python `smtplib`、MIME/CID 邮件 |

## 核心流程

### 完整审核

```text
上传 ZIP
  -> 安全解压并过滤临时文件
  -> 识别 BM/S 域和系统名称
  -> 按 rules.json 匹配检查项
  -> 信息提取旁路与检查项有限并发
  -> 逐项：解析材料 → AI 提取必需字段 → 规则预判 → AI 评分
  -> 汇总检查结果、整改清单和材料覆盖率
  -> 保存系统、审核轮次、单项结果和原始 JSON
```

### 信息提取旁路

```text
安全解压后的本轮 ZIP
  -> 重新扫描全部可读文本
  -> 程序全量枚举 IP、主机名、URL 和请求方法
  -> 可选单次 AI 补充名称、系统和账号属性
  -> 规范化、去重并仅保留明确关联
  -> 写入报告的 extracted_information
```

该旁路与检查项评分相互独立，不合并上一轮结果，并与检查项审核并行执行。AI 最多调用一次；输入超过 8000 个字符或调用失败时，保留程序扫描结果并标记提示。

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

### 确认交维邮件

```text
选择已通过审核轮次
  -> 生成或读取系统信息档案
  -> 幂等获取 current 邮件
  -> 编辑主题、正文、To/Cc、附件和 CID 图片
  -> 可选测试发送
  -> 固定确认后正式发送完整当前名单
  -> 冻结发送快照和逐地址结果
  -> sent 邮件继续编辑并可再次正式发送
  -> Pending 批次经外部核对后人工对账
```

`sent` 表示该 current 邮件至少完成过一次正式发送，不是编辑终态。后续编辑会增加 revision，但不会改变任何历史发送快照。

## 当前功能

### 审核工作台

- 上传新系统 ZIP 并同时维护首批负责人。
- 对已有系统重新执行完整审核。
- 对最新轮次中的未通过项执行定向复审。
- 对未通过系统执行人工确认通过：新增一轮 `force_pass` 记录、将系统列为通过，并向已启用通知的负责人发送结果邮件。检查项分数仍保留上一轮审核结果。
- 按系统查看最新状态、平均分、审核次数和全部历史轮次。
- 设置、展示或清除系统别名，同时保留审核识别的原始名称和历史归档身份。
- 查看检查项得分、证据、缺失字段、扣分原因和整改建议。
- 查看主机、接口/URL 和账号的提取状态、明确关联、来源文件和证据摘要。
- 查看 20 类材料覆盖情况和整改清单。
- 查看、复制和下载 `raw_report`、`merged_report`。
- 通过“下载报告”分别导出中文 PDF 或结构化 XLSX 审核报告。

### 负责人和审核通知

- 覆盖保存每个系统的负责人列表。
- 单独控制每位负责人是否接收通知。
- 完整审核、复审和人工确认通过后异步发送结果通知。
- 保存每个地址的发送成功或失败记录。

### 确认交维邮件

- 审核轮次级 system information profile，支持确定性归并和可选内部模型。
- current 邮件幂等创建、revision 乐观并发和服务端写串行化。
- Tiptap 富文本与 CodeMirror HTML 源码双模式编辑。
- To/Cc 手工编辑和 XLSX 全量导入预览、确认应用。
- 人工附件、审核 PDF、远程图片下载并转换为受管 CID 图片。
- HTML 清洗、敏感凭据扫描、附件扩展名和文件签名校验。
- 可选测试发送和固定文本二次确认后的正式发送。
- 同一封邮件可持续编辑，并可创建多个独立正式发送批次。
- 每个批次保存不可变正文、名单、附件、图片和逐地址 SMTP 结果。
- 系统级发送历史跨全部审核轮次筛选、分页和查看详情。
- Pending 期间冻结编辑和新发送，支持无操作人字段的人工对账。
- 失败或部分失败只允许完整重发；旧重试/补发类型仅保留历史查看。

## 审核范围

### BM 域（10 项）

统一服务台、监控服务、巡检服务、系统故障处理服务、业务连续性保障服务、安全加固服务、工程管理、资产配置管理、资源容量管理、后台账号管理。

### S 域（6 项）

监控服务、系统故障处理服务、业务连续性保障服务、工程管理、资产配置管理、后台账号管理。

检查项、必需字段和同义词统一维护在 `backend/rules.json`。

## 项目结构

```text
AI-1/
├── .env.example              # 可提交的环境变量模板
├── backend/
│   ├── main.py               # FastAPI 入口、审核与历史接口
│   ├── handover_router.py    # 确认交维邮件接口
│   ├── config.py             # 环境变量和路径配置
│   ├── rules.json            # 审核规则、字段与同义词
│   ├── db/                   # SQLAlchemy 模型、会话和迁移
│   ├── pipeline/             # 解压、识别、解析、信息提取、AI 审核和报告构建
│   ├── services/             # 审核、复审、通知、PDF 和交维服务
│   ├── tests/                # 后端自动化测试
│   └── utils/                # 文本和时间处理
├── frontend/
│   ├── src/App.vue           # 系统与审核工作台
│   ├── src/api/              # Axios API 封装
│   ├── src/components/       # 审核、信息提取、联系人和交维邮件组件
│   └── vite.config.js        # Vite 服务和后端代理
├── data/                     # SQLite 和受管附件（运行时生成）
├── uploads/                  # 上传 ZIP 留存目录（运行时生成）
└── outputs/                  # 输出目录（运行时生成）
```

`data/`、`uploads/`、`outputs/`、本地材料和真实 `.env` 均已在 `.gitignore` 中忽略。

## 主要 API

### 审核与历史

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/review/full` | 上传新系统材料，创建后台完整审核任务并返回 `202` |
| `POST` | `/api/systems/{system_id}/review/full` | 为已有系统创建后台完整审核任务 |
| `POST` | `/api/systems/{system_id}/recheck` | 创建未通过项复审任务；最新轮次已通过时不创建任务 |
| `POST` | `/api/systems/{system_id}/force-pass` | 基于最新未通过轮次人工确认通过，并通知负责人 |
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
| `GET/PUT` | `/api/systems/{system_id}/contacts` | 查询或覆盖负责人 |
| `GET` | `/api/review-runs/{run_id}/notifications` | 查询通知记录 |

### 确认交维邮件

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET/POST` | `/api/review-runs/{run_id}/system-information-profile[/generate]` | 查询或生成信息档案 |
| `POST` | `/api/review-runs/{run_id}/handover-email/drafts` | 幂等获取或创建 current 邮件 |
| `GET/PUT` | `/api/handover-email-drafts/{draft_id}` | 查询或按 revision 保存邮件 |
| `PUT` | `/api/handover-email-drafts/{draft_id}/recipients` | 原子替换完整 To/Cc |
| `POST` | `/api/handover-email-drafts/{draft_id}/recipients/import-preview` | 预览 XLSX 收件人导入 |
| `POST` | `/api/handover-email-drafts/{draft_id}/recipients/import-apply` | 应用导入预览 |
| `POST/DELETE` | `/api/handover-email-drafts/{draft_id}/attachments/...` | 添加或删除附件 |
| `POST` | `/api/handover-email-drafts/{draft_id}/deliveries/test` | 测试发送 |
| `POST` | `/api/handover-email-drafts/{draft_id}/deliveries/formal` | 正式发送完整当前名单 |
| `POST` | `/api/handover-email-deliveries/{delivery_id}/resolve-pending` | 人工处理 Pending 批次 |
| `GET` | `/api/systems/{system_id}/handover-email-deliveries` | 查询系统级发送历史 |
| `GET` | `/api/handover-email-deliveries/{delivery_id}` | 查询冻结快照和逐地址结果 |
| `GET` | `/api/handover-email/metrics` | 查询档案、草稿、发送和存储指标 |

`POST /api/review`、`POST /api/test/raw` 和 `POST /api/test/pipeline` 是保留的调试接口。旧草稿的重新生成、复制和废弃路由只为兼容客户端保留，新调用返回 `410 DRAFT_VERSIONING_REMOVED`；旧 retry 和 revised resend 路由同样不再创建批次，返回 `410 DELIVERY_RETRY_REMOVED`。

## 数据与备份

默认数据库为 `data/ai_review.db`，主要保存以下数据：

- 系统、系统别名、审核轮次、审核单项、信息提取报告、负责人和审核通知。
- 系统信息档案、current 邮件、To/Cc 和导入预览。
- 内容对象、附件、CID 图片、发送批次、逐地址结果和审计事件。

SQLite 已启用 WAL。数据库和 `HANDOVER_ATTACHMENT_DIR` 必须联合备份；运行中应使用 SQLite Online Backup，或停服并完成 checkpoint 后再复制，不能只复制正在写入的 `.db` 主文件。恢复后应校验内容对象 SHA-256。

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

交维富文本与 HTML 编辑器依赖较多，当前生产构建会产生较大的异步 chunk；后续可继续拆分编辑器扩展以优化首次进入交维工作区的加载体积。

## 运行注意事项

- `AI_TIMEOUT` 只限制单次模型调用。一次审核包含多次调用，总耗时可能明显更长。
- 正式审核任务队列仍是进程内单 Worker；一次审核内部的检查项可按 `REVIEW_ITEM_CONCURRENCY` 有限并发，信息提取旁路与检查项并行。Uvicorn 必须保持 `--workers 1`；多进程或多实例部署不在当前任务队列保证范围内。
- 审核报告源文件预览支持 PDF、DOC、DOCX、XLS、XLSX；Office 文件需要在后端机器安装 LibreOffice，或用 `LIBREOFFICE_PATH` 指定 `soffice` 可执行文件。TXT 保留证据文本，不提供版式预览。
- 若已保存的证据原句无法在源文件中精确命中，仍可打开源文件 PDF，界面会说明未高亮；不会用相似内容代替证据。
- 若模型接口不支持 `response_format=json_object`，进程会在首次失败后缓存该结果，后续请求不再携带该参数，避免每次都打两枪。
- 上传接口只等待文件落盘和任务创建，不等待完整审核；前端通过短轮询获取任务终态。
- 同步调试审核接口默认关闭，仅可通过 `DEBUG_REVIEW_ENDPOINTS_ENABLED=true` 在本地诊断环境启用。
- `.doc` 解析依赖 `antiword`；未安装时这类文件会被跳过，其他格式不受影响。
- `ZIP_FILENAME_ENCODING` 默认是 `gbk`，适合常见 Windows 中文 ZIP；异常时可尝试 `utf-8` 或 `cp437`。
- 确认交维档案模型与审核模型相互独立。未配置档案模型时只做确定性归并，不会回退调用审核模型。
- 发送配置不完整时，审核功能保持可用；发送接口返回 503，健康检查会报告 `handover_delivery=misconfigured`。
- Pending 表示 SMTP 结果未知，不等同于失败。在外部网关、发件箱或工单核对前不要重复发送。
- 当前数据按应用约定永久保留，并依赖操作系统 ACL 保护；生产部署需限制数据库、附件和备份目录访问权限。
