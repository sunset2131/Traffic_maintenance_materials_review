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
```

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
