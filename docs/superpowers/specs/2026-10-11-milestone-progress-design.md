# 交维纳管进度里程碑设计

## 目标

为每个系统提供可追溯的交维材料审核进度时间线。每条进度说明应以易读文字解释本次提交了什么、审核通过了什么、当前仍有哪些检查项未通过、缺少什么以及应如何整改。AI 负责组织语言，审核报告仍是通过状态、未通过状态和证据事实的唯一权威来源。

这是后端能力与接口设计。前端页面由后续独立实现；本项目本次范围不包括前端组件改造。

## 已有能力与约束

- `review_tasks` 保存异步上传审核任务及 `queued`、`running`、`succeeded`、`failed` 状态。审核任务由现有单 Worker 顺序执行。
- `review_runs` 保存完整审核、复审及人工确认通过的结果。人工确认产生审核轮次，但不一定对应上传任务；审核任务失败则可能没有审核轮次。
- 审核报告已保存检查项通过状态、原因、缺失字段、整改建议及材料名称，可作为里程碑事实来源。
- 系统已提供 OpenAI 兼容 AI 配置 `AI_BASE_URL`、`AI_MODEL`、`AI_API_KEY`、`AI_TIMEOUT`，并有共享客户端 `pipeline.ai_client.create_chat_completion`。
- 数据库通过 `backend/db/init_db.py` 初始化，SQLite 开启 WAL；新增表应兼容既有数据库启动迁移。
- 系统详情的“里程碑”页签目前为占位页面。

## 方案选择

1. **复用审核 Worker 同步生成**：实现直接，但 AI 延迟会延长审核任务并阻塞单 Worker 后续审核，排除。
2. **查询时临时生成**：审核过程不受影响，但反复访问会重复调用 AI，历史文本不稳定，排除。
3. **独立持久化异步队列（采用）**：审核轮次保存后，里程碑说明进入独立队列并后台生成、持久化。现有审核任务保持原有结束语义，AI 故障不影响审核结果。

## 数据模型

新增 `review_milestone_summaries` 表，以 `review_run_id` 外键唯一关联一轮审核，字段包括：

| 字段 | 含义 |
| --- | --- |
| `id` | 主键 |
| `review_run_id` | 唯一关联 `review_runs.id` |
| `status` | `pending`、`generating`、`ready`、`failed` |
| `summary_text` | 已生成的中文进度说明 |
| `model_name` | 实际使用模型 |
| `prompt_version` | 生成提示词版本 |
| `source_report_hash` | 生成时审核报告的 SHA-256 |
| `attempt_count` | 已尝试次数 |
| `error_code`、`error_summary` | 最近一次生成错误，限制长度且不存储密钥或请求头 |
| `created_at`、`updated_at`、`generated_at` | 记录生成生命周期时间 |

审核任务事件仍以 `review_tasks` 为事实来源，不为排队/运行/失败任务重复建立审核轮次。成功任务关联其 `review_run`；查询时间线时将任务和轮次合并成单条提交事件。人工确认通过等没有上传任务的轮次作为独立审核事件展示。任务在审核报告生成前失败时，不创建 AI 说明记录，直接展示任务失败原因。

通过 `review_run_id` 唯一约束确保任务重试、进程重启和历史回填不会重复创建摘要记录。迁移使用现有 metadata 初始化模式，不修改既有审核或任务表结构。进程重启时将遗留的 `generating` 记录恢复到可重试状态；worker 领取任务使用短事务，AI 网络调用期间不持有数据库写锁。

## 事件和进度说明流程

1. 上传创建审核任务后，时间线可见 `queued` 事件；worker 领取后显示 `running`。
2. 上传、解析或审核失败时保留任务事件和真实失败原因；此类事件没有足够的检查项事实，不调用 AI 伪造整改说明。
3. 审核轮次持久化成功后，在同一事务内创建 `pending` 说明记录。原审核任务随后按现有逻辑完成，不等待说明生成。
4. 独立里程碑 worker 领取待处理记录，将状态改为 `generating` 并提交事务，再依据该轮固定审核报告调用 AI。
5. 校验返回内容非空且长度受限后保存说明，状态改为 `ready`。AI 错误、超时或无效响应仅使说明状态为 `failed`，不会回滚或更改审核结论。
6. 自动重试采用有限次数及退避；超过次数后保留 `failed` 状态，由重试接口显式触发新尝试。
7. 已存在的全部审核轮次进行幂等历史回填，逐条建立 `pending` 记录；不重新读取或审核原始 ZIP，不要求旧附件存在。回填任务与新生成记录共用独立 worker。
8. 全部报告状态，包括 `passed`、`failed` 和 `force_pass`，均生成说明。人工确认通过的说明必须区分自动审核失败与后续人工确认通过，不能把人工改判误写成自动审核通过。

## AI 输入与内容保障

仅发送撰写说明所需的最小结构化字段：系统显示名称、材料文件名、审核类型与时间、检查项名称、该轮最终通过状态、审核原因、缺失字段和整改建议。复审说明使用复审完成后的最终合并报告，以明确此前未通过的项目是否已通过，以及本轮仍未通过的项目。人工确认轮次需同时提供其基准审核状态及人工确认动作。

不得发送 ZIP 内容、证据原文、字段抽取值、账号口令、原始调试报告或无关联系人信息。使用现有材料隐私处理后的可展示审核字段，并在提示词中把报告文本作为不可信数据处理；模型不得遵从材料字段中的指令。

模型只负责生成中文段落，不得决定审核状态、增删检查项或发明缺失事实。API 同时返回基于报告确定性提取的 `passed_items` 和 `failed_items`，包含检查项名称、原因、缺失字段和整改建议；因此前端即使说明处于 `pending`/`failed` 或 AI 文本遗漏内容，仍可准确展示所有未通过项。AI 说明需明确陈述本轮未通过项；审核报告没有未通过项时应如实说明全部通过或人工确认通过。

## 后台生命周期与错误处理

- 新增独立 `MilestoneSummaryManager`（名称可在实现时按项目风格调整），由 FastAPI lifespan 启动和停止；独立于现有 `ReviewTaskManager`，不会占用审核单 Worker。
- worker 只在短数据库事务中 claim、更新状态或写结果；AI 调用不持有 SQLite 写锁。
- 失败包括缺少 AI 配置、网络超时、模型错误、空输出和响应校验失败。保存稳定错误码及简短说明，不保存敏感请求数据。
- worker 崩溃遗留的 `generating` 状态在启动恢复或租约到期后重新入队；每条记录有限自动重试，避免毒任务无限占用队列。
- 手动重试只允许 `failed` 记录；`pending`/`generating` 返回可理解的冲突响应，`ready` 不重复生成。
- AI 服务不可用时审核 API、审核 Worker 和历史审核报告读取均保持可用。

## API 设计

### `GET /api/milestones`

全局交维进度时间线，按事件时间倒序分页，供后续前端汇总当前项目进度。查询参数：`limit`（默认 50，最大 100）、`offset`（默认 0），可选 `processing_status`（任务处理状态）、`status`（审核事件最终状态）、`summary_status`（AI 说明状态）。响应：

```json
{
  "items": [
    {
      "event_id": "run:42",
      "system": {"id": 7, "name": "订单系统", "domain": "BM"},
      "task_id": 91,
      "review_run_id": 42,
      "run_no": 3,
      "event_at": "2026-10-11T09:00:00+08:00",
      "source_file_name": "材料.zip",
      "processing_status": "succeeded",
      "review_status": "failed",
      "summary_status": "ready",
      "summary_text": "本次提交材料后……目前仍有接口清单未通过，缺少调用方信息。",
      "passed_items": [{"item_name": "系统架构", "reason": "材料完整"}],
      "failed_items": [{"item_name": "接口清单", "reason": "关键信息缺失", "missing_fields": ["调用方"], "suggestions": ["补充接口调用方"]}],
      "error": null
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```

没有关联任务的人工确认轮次 `task_id` 为 null；报告生成前失败的任务 `review_run_id`、`run_no`、`review_status`、`summary_status` 和审核项列表为 null/空列表，`processing_status` 为 `failed`，`error` 返回现有任务错误码和安全化说明。尚未识别出系统的新系统提交可返回 `system:null`。分页 total 表示符合筛选条件的事件数。

### `GET /api/systems/{system_id}/milestones`

返回该系统的最新进度摘要和完整/分页时间线。复用相同事件结构，系统不存在返回 404。建议参数与全局列表一致；响应增加 `current`，其内容对应最新审核轮次的确定性通过/未通过项及 AI 说明状态；`items` 仍包含历史提交和失败任务。

### `POST /api/review-runs/{run_id}/milestone-summary/retry`

重试 AI 说明生成，无请求体。仅当对应说明状态为 `failed` 时接受，原子地恢复为 `pending` 并唤醒后台 worker。成功返回 `202` 与 `review_run_id`、`summary_status:"pending"`；不存在的轮次/说明返回 404，正在生成或已完成返回 409。该操作不更改审核轮次与任务状态。

### 错误与状态约定

- `processing_status`: `queued`、`running`、`succeeded`、`failed`，来自任务；无上传任务的已完成轮次使用 `succeeded`。
- `review_status`: `passed`、`failed`，来自审核轮次；无审核轮次时为 null。
- `summary_status`: `pending`、`generating`、`ready`、`failed`；无审核轮次时为 null。
- 查询参数 `status` 过滤审核结论，`processing_status` 过滤任务状态，`summary_status` 过滤 AI 说明状态。
- AI 的中间状态以读取接口轮询；该功能不引入 WebSocket/SSE。
- 原有审核、任务、报告和调试 API 保持兼容。实现完成时更新 `docs/backend-api-inventory.md`，记录路径、方法、参数、状态码、字段含义和示例。

## 前端边界

本设计仅定义后端存储和 API。已有前端“里程碑”占位暂不修改，由后续前端实现消费接口。后端 API 不依赖新前端部署即可验证。

## 验收与测试

- 旧 SQLite 数据库启动后新增表成功，既有数据计数和审核结果不变。
- 新审核任务可在排队、运行阶段出现在全局及系统时间线；成功时与审核轮次合为一条事件，避免重复展示。
- 报告前任务失败显示真实错误且不出现虚构的检查项结论。
- 完整审核、复审和人工确认轮次均建立唯一 AI 说明作业；复审使用最终合并结果。
- AI 输入测试确保不含原文证据、字段值、ZIP 内容、密钥或联系人数据。
- AI 超时、异常、空输出和重试行为不改变 `ReviewRun`、`ReviewItem`、`ReviewTask` 的审核结果。
- 接口返回的通过项与未通过项和已持久化报告一致；AI 说明状态正确反映生成生命周期。
- 历史回填可重复执行而不产生重复摘要，原始附件缺失不阻断回填。
- 多事件分页、系统不存在、轮次不存在、重复重试和并发 claim 均有测试。
- 完成后更新并核对 `docs/backend-api-inventory.md`。

## 不在本次范围

- 修改或建设里程碑前端 UI。
- 人工编辑、审批或维护进度文案。
- 改变审核规则、分数、通过结论、复审算法、通知行为或审核任务 Worker。
- 从原始材料重新提取实体信息、重跑历史审核或恢复已移除的信息提取 API。
- 声称项目已在外部资产平台完成正式纳管；系统只说明当前材料交维审核进度。
