# Context Handoff

## 当前目标
本轮对话围绕交维材料审核系统做了几组增量改造：

1. 增加“整改项清单”
2. 增加 PDF 报告下载
3. 修正时间展示时区问题
4. 删除 `openapi` 第 5 次复审结果
5. 开始统一“提取结果时间字段”标准

## 已完成的改动

### 1) 整改项清单
已实现：

- 后端在 `backend/pipeline/report_builder.py` 中新增 `rectification_items`
- 前端在 `frontend/src/App.vue` 中新增“整改项清单”展示
- 支持旧数据兜底：若 `rectification_items` 不存在，则由 `check_results` 临时生成
- “整改项清单”和“报告详情”均支持收起/展开

相关文件：

- `backend/pipeline/report_builder.py`
- `frontend/src/App.vue`

### 2) PDF 报告下载
已实现：

- 新增 PDF 生成模块 `backend/services/pdf_report.py`
- 新增接口 `GET /api/review-runs/{run_id}/report.pdf`
- 前端新增下载 API `downloadReviewRunPdf(runId)`
- 前端“报告详情”标题栏新增“下载报告”按钮

PDF 内容包含：

- 报告摘要
- 整改项清单
- 检查项详情
- 材料覆盖情况

相关文件：

- `backend/services/pdf_report.py`
- `backend/main.py`
- `backend/requirements.txt`
- `frontend/src/api/index.js`
- `frontend/src/App.vue`

### 3) 时区修正
已修正：

- 后端 API 返回时间统一带 `Z`
- PDF 报告中的审核时间按 `Asia/Shanghai` 显示

相关文件：

- `backend/services/review_store.py`
- `backend/services/pdf_report.py`

### 4) 删除 openapi 第 5 次复审
已完成：

- 删除 `openapi` 系统第 5 次复审结果
- 删除对应的 `review_items`
- 系统 `latest_run_id` 已回退到上一条历史
- 已备份数据库文件：
  - `data/ai_review.before-delete-openapi-run7.db`

### 5) 时间字段标准化
已开始落地：

- 新增统一时间结构 `time`
- 提取层、决策层、前端字段弹层都已接入该结构的兜底展示

新增文件：

- `backend/utils/time_utils.py`

涉及文件：

- `backend/pipeline/ai_extractor.py`
- `backend/pipeline/ai_decision.py`
- `frontend/src/components/CheckItemCard.vue`

## 当前统一的时间结构
建议的标准是：

```json
{
  "time": {
    "value": "2026-07-08 14:30:00",
    "source": "document_content|file_metadata|zip_entry",
    "kind": "issued_time|created_time|updated_time|unknown",
    "confidence": "high|medium|low",
    "evidence": "编制时间：2026年7月8日"
  }
}
```

目前状态：

- 已实现 `time` 结构的统一兜底
- 还没有实现真正的时间识别/抽取逻辑

## 验证结果

已完成验证：

- 后端 `py_compile` 通过
- 前端 `npm.cmd run build` 通过
- PDF sample report 生成验证通过，返回非空 PDF bytes，文件头正确为 `%PDF-`

## 已确认的环境信息

- 当前 Python 环境已安装 `reportlab`
- 可用中文字体：
  - `C:\Windows\Fonts\simhei.ttf`
  - `C:\Windows\Fonts\msyh.ttc`
  - `C:\Windows\Fonts\simsun.ttc`
  - `C:\Windows\Fonts\NotoSansSC-VF.ttf`

## 后续建议

如果继续做“时间信息”功能，建议按以下顺序推进：

1. 先补文件时间 `file_time`
2. 再抽取文档正文中的时间
3. 再把时间挂到字段提取结果里
4. 最后在前端和 PDF 中完整展示

## 备注

本文件仅用于对话上下文交接，不会改变业务代码逻辑。
