# 交维材料 AI 审核系统

基于 AI 双阶段审核机制的交维材料自动审核工作台。系统接收交维材料 ZIP 压缩包，自动解压并识别 BM 域或 S 域，解析 Word、Excel、PDF、TXT 等材料内容，通过“信息提取 + 评分决策”的双阶段 AI 管道完成审核，并将每次完整审核和复审保存为可追踪的历史记录。

当前版本已具备完整审核、未通过项复审、审核历史、负责人维护、邮件通知、原始 JSON 查看与下载、PDF 报告导出及 SQLite 持久化能力。

## 快速开始

```powershell
# 后端
cd D:\All\xinju\AI-1\backend
pip install -r requirements.txt
python main.py

# 前端
cd D:\All\xinju\AI-1\frontend
npm install
npm.cmd run dev
```

当前 `.env` 推荐端口配置：

```env
BACKEND_PORT=8005
FRONTEND_PORT=8000
VITE_API_PROXY_TARGET=http://localhost:8005
DATABASE_URL=sqlite:///../data/ai_review.db

AI_API_KEY=xxx
AI_BASE_URL=https://api.xiaomimimo.com/v1
AI_MODEL=mimo-v2.5
AI_TIMEOUT=600
AI_MAX_RETRIES=3

NOTIFICATION_ENABLED=false
SMTP_HOST=smtp.example.com
SMTP_PORT=465
SMTP_USERNAME=xxx
SMTP_PASSWORD=xxx
SMTP_FROM=交维材料审核系统 <noreply@example.com>
SMTP_USE_SSL=true
SMTP_TIMEOUT=30
```

`AI_TIMEOUT` 是单次 AI 接口调用的超时时间，单位为秒，默认 600 秒。一次完整审核通常会包含多次 AI 调用，因此总耗时可能超过该值；前端审核请求和 Vite 开发代理不设置总请求超时，会持续等待后端返回。

访问前端：

```text
http://localhost:8000/
```

## 技术栈

| 层 | 技术 |
|----|------|
| 后端框架 | Python FastAPI |
| 前端框架 | Vue 3 + Tailwind CSS + Motion |
| 文档解析 | python-docx、antiword、openpyxl、xlrd、pdfplumber、chardet |
| AI 模型 | OpenAI 兼容接口 / 企业内部大模型（如小米 MiMo 2.5） |
| 数据存储 | SQLite + SQLAlchemy |

## 核心流程

```text
上传 ZIP
→ 解压过滤
→ BM/S 域识别
→ 规则匹配
→ 文档解析
→ AI 信息提取
→ 规则预判
→ AI 评分决策
→ 汇总报告
→ 保存系统、审核批次、单项结果和原始 JSON
```

复审流程：

```text
选择系统
→ 读取最新审核记录
→ 筛选未通过项
→ 只审核未通过项
→ 与上一轮已通过项合并
→ 保存新的复审历史
```

## 当前功能

- 上传新系统材料并执行完整审核
- 按系统维度保存历史记录
- 左侧系统列表展示最新状态、均分和审核次数
- 点击系统查看系统概览、审核历史和报告详情
- 对未通过系统复审未通过项
- 对已有系统重新完整审核
- 查看 `raw_report` 和 `merged_report`
- 复制或下载格式化 JSON
- 下载审核报告 PDF
- 维护每个系统的负责人及通知启用状态
- 完整审核或复审完成后发送邮件通知，并查看发送状态
- SQLite 持久化保存系统、审核批次、单项结果、负责人和通知记录
- 审核通过后创建一封可持续编辑、可多次正式发送的确认交维邮件
- Tiptap 富文本与 CodeMirror 6 HTML 源码双模式编辑
- XLSX 原子替换 To/Cc、人工附件、审核 PDF 和 CID 内嵌图片
- 不可变发送快照、逐地址结果、跨审核轮次发送历史和 Pending 人工对账
- 失败恢复统一向完整当前 To/Cc 再次正式发送，历史重试/补发批次仅保留查看

## 审核项

**BM 域（10 项）：**

统一服务台、监控服务、巡检服务、系统故障处理服务、业务连续性保障服务、安全加固服务、工程管理、资产配置管理、资源容量管理、后台账号管理

**S 域（6 项）：**

监控服务、系统故障处理服务、业务连续性保障服务、工程管理、资产配置管理、后台账号管理

## 后端接口

| 方法 | 路径 | 说明 |
|------|------|------|
| `POST` | `/api/review/full` | 上传新系统材料，执行完整审核并保存 |
| `POST` | `/api/systems/{system_id}/review/full` | 对已有系统重新完整审核 |
| `POST` | `/api/systems/{system_id}/recheck` | 复审最新审核中的未通过项 |
| `GET` | `/api/systems` | 获取系统列表 |
| `GET` | `/api/systems/{system_id}/contacts` | 获取某系统的负责人列表 |
| `PUT` | `/api/systems/{system_id}/contacts` | 覆盖保存某系统的负责人列表 |
| `GET` | `/api/systems/{system_id}/runs` | 获取某系统审核历史 |
| `GET` | `/api/review-runs/{run_id}` | 获取某次审核详情 |
| `GET` | `/api/review-runs/{run_id}/raw` | 获取某次审核原始 JSON 和合并 JSON |
| `GET` | `/api/review-runs/{run_id}/notifications` | 获取某次审核的通知发送记录 |
| `GET` | `/api/review-runs/{run_id}/report.pdf` | 下载某次审核的 PDF 报告 |
| `GET/POST` | `/api/review-runs/{run_id}/system-information-profile[/generate]` | 查询或生成审核轮次 AI 信息档案 |
| `POST` | `/api/review-runs/{run_id}/handover-email/drafts` | 幂等获取或创建该轮次的 current 交维邮件 |
| `GET/PUT` | `/api/handover-email-drafts/{draft_id}` | 查询或按 revision 保存当前邮件（`active`/`sent` 均可编辑） |
| `PUT` | `/api/handover-email-drafts/{draft_id}/recipients` | 原子替换完整 To/Cc |
| `POST` | `/api/handover-email-drafts/{draft_id}/deliveries/test` | 手动测试发送 |
| `POST` | `/api/handover-email-drafts/{draft_id}/deliveries/formal` | 二次确认后正式发送 |
| `POST` | `/api/handover-email-deliveries/{delivery_id}/resolve-pending` | 人工处理结果未知批次 |
| `GET` | `/api/systems/{system_id}/handover-email-deliveries` | 分页查询系统全部审核轮次的发送历史 |
| `GET` | `/api/handover-email-deliveries/{delivery_id}` | 查询单批次冻结快照和逐地址结果 |
| `GET` | `/api/handover-email/metrics` | 档案、草稿、发送、Pending 和存储容量指标 |

旧测试接口仍保留：

```text
POST /api/review
POST /api/test/raw
POST /api/test/pipeline
```

## 项目结构

```text
AI-1/
├── backend/
│   ├── main.py                  # FastAPI 入口与接口
│   ├── config.py                # 全局配置
│   ├── rules.json               # 审核规则配置
│   ├── db/                      # SQLAlchemy 模型和会话
│   ├── services/                # 审核保存、复审、系统服务
│   ├── pipeline/                # 审核管道
│   └── utils/
├── frontend/
│   ├── src/App.vue              # 工作台主页面
│   ├── src/api/                 # 前端 API 封装
│   └── src/components/          # 上传区、报告、检查项组件
├── data/                        # SQLite 数据库运行目录（忽略提交）
├── uploads/                     # 上传 ZIP 保存目录（忽略提交）
├── outputs/                     # 输出和交接文件目录（忽略提交）
├── 材料/                        # 样例材料和模板参考（忽略提交）
└── 归档/                        # 阶段计划书归档
```

## 数据库

默认数据库：

```text
data/ai_review.db
```

核心表：

```text
systems
review_runs
review_items
system_contacts
review_notifications
system_information_profiles
handover_email_drafts
handover_email_recipients
handover_content_objects
handover_email_attachments
handover_email_inline_images
handover_recipient_import_previews
handover_email_deliveries
handover_email_delivery_recipients
handover_email_delivery_events
```

旧原型的同名交维表会在首次启动时保留式改名为 `legacy_20260714_*`，历史行不会删除。迁移只移除旧表的显式查询索引，为新版表释放全局索引名。

## 确认交维邮件部署

发送功能默认关闭。开发环境至少需要配置精确 Origin；启用真实发送前还必须配置 CIDR、固定发件身份和 SMTP：

```dotenv
HANDOVER_DELIVERY_ENABLED=false
HANDOVER_ALLOWED_CLIENT_CIDRS=127.0.0.1/32
HANDOVER_TRUSTED_PROXY_CIDRS=
HANDOVER_ALLOWED_ORIGINS=http://127.0.0.1:5173
HANDOVER_ALLOW_NON_BROWSER_CLIENTS=false
HANDOVER_REPLY_TO=reply@example.com

SMTP_HOST=
SMTP_PORT=465
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM=
SMTP_USE_SSL=true
SMTP_TIMEOUT=30
```

档案模型独立于现有审核 AI。未配置或调用失败时只做确定性归并，不会回退到现有外部模型：

```dotenv
HANDOVER_AI_DIRECT_PREFILL_ENABLED=true
HANDOVER_PROFILE_AI_BASE_URL=
HANDOVER_PROFILE_AI_MODEL=
HANDOVER_PROFILE_AI_API_KEY=
HANDOVER_PROFILE_AI_ALLOWED_CIDRS=
HANDOVER_PROFILE_AI_TIMEOUT=600
HANDOVER_PROFILE_LEASE_SECONDS=900
HANDOVER_DEFAULT_TEMPLATE_VERSION=v1
```

文件、正文和远程图片资源限制：

```dotenv
HANDOVER_ATTACHMENT_DIR=data/handover_attachments
HANDOVER_MAX_SINGLE_CONTENT_BYTES=15728640
HANDOVER_MAX_TOTAL_CONTENT_BYTES=20971520
HANDOVER_MAX_HTML_BYTES=2097152
HANDOVER_RECIPIENT_IMPORT_MAX_BYTES=5242880
HANDOVER_RECIPIENT_PREVIEW_TTL_SECONDS=900
HANDOVER_REMOTE_IMAGE_ALLOWED_HOSTS=
HANDOVER_REMOTE_IMAGE_PRIVATE_HOSTS=
HANDOVER_REMOTE_IMAGE_MAX_REDIRECTS=3
HANDOVER_REMOTE_IMAGE_CONNECT_TIMEOUT=5
HANDOVER_REMOTE_IMAGE_READ_TIMEOUT=15
```

所有确认交维写请求必须携带 `Origin` 和 `X-Handover-Request: 1`。只有可信代理 CIDR 可以提供 `X-Forwarded-For`。发送启用但强制配置不完整时，审核功能保持可用，交维发送接口返回 503，根健康接口报告 `handover_delivery=misconfigured`。

`sent` 表示该 current 邮件至少完成过一次正式发送，不是编辑终态。每次正式发送都冻结当时的主题、正文、附件、CID 图片、To/Cc 和 revision；后续编辑不会改变历史快照。测试发送、正式发送和 Pending 对账均不采集操作人字段。

`pending` 表示快照已提交但 SMTP 结果未知。Pending 存在期间，正文、To/Cc、附件、CID 图片及新发送全部冻结。核对 SMTP 网关、发件箱或工单后，需要提交 `sent|failed` 结论、非空原因、可选外部引用和固定对账确认文本。失败或部分失败不提供按地址重试；再次正式发送会面向完整当前 To/Cc，并以结构化事件结束旧未完成链路。

数据库与 `HANDOVER_ATTACHMENT_DIR` 必须联合备份，恢复后校验内容对象 SHA-256。SQLite 已启用 WAL，备份应使用 SQLite Online Backup（例如 `.backup`）或停服并完成 checkpoint 后复制，不能只复制正在运行的 `.db` 主文件。应用和备份目录依赖操作系统 ACL，数据按规范明文永久保留。

常用查看命令：

```powershell
cd D:\All\xinju\AI-1
& 'C:\Program Files\sqlite-tools-win-x64-3530300\sqlite3.exe' data\ai_review.db '.tables'
```

## 文档归档

计划书已归档到：

```text
归档/第一阶段计划书.md
归档/计划书2.md
```

## 注意事项

- `.doc` 旧 Word 解析依赖 antiword，可通过 `ANTIWORD_PATH` 配置。
- 前端和 Vite 开发代理不会主动中断长时间运行的审核请求；生产部署时还需同步检查 Nginx、网关或负载均衡器的上游超时配置。
- 后端 `AI_TIMEOUT` 只限制单次模型调用，不限制整个审核流水线的总执行时间。
- `data/`、`uploads/`、`outputs/`、`frontend/dist/` 为运行产物或构建产物，不建议提交。
- PowerShell 下如果 `npm run dev` 受执行策略影响，可使用 `npm.cmd run dev`。
