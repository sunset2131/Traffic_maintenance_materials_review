# 交维纳管进度里程碑实施计划

> 按已批准设计 `docs/superpowers/specs/2026-10-11-milestone-progress-design.md` 实施。当前仅为计划；审阅通过前不修改功能代码。

## 范围与实施原则

- 后端提供持久化的 AI 里程碑说明、全局/系统时间线、失败重试和历史轮次回填。
- 不改前端、不改变审核结论/任务状态/通知行为，不读取历史 ZIP 重跑审核。
- 先为每项行为补测试，再做最小实现；每一步只改本功能所需文件。
- AI 输入仅包含隐私处理后的结构化结果，不包含证据原文、字段值、压缩包内容、密钥或联系人数据。
- 审核报告与结构化通过/未通过清单为事实来源；AI 只写说明。AI 故障不得影响审核。

## 任务 1：里程碑摘要模型与兼容迁移

**文件：** `backend/db/models.py`、`backend/db/init_db.py`、相关数据库测试。

1. 为 `review_milestone_summaries` 建立 ORM 模型，关联 `review_runs.id` 并设唯一约束。
2. 添加状态、提示词版本、模型、源报告 hash、尝试次数、错误摘要和时间戳字段及必要索引。
3. 确认旧 SQLite 数据库在初始化时安全创建新表，不修改审核历史表及现存记录。
4. 测试唯一轮次约束、外键、默认值和旧库初始化兼容。

**验证：** `python -m unittest backend.tests.test_milestone_summaries`

## 任务 2：纯事实构建与 AI 说明服务

**文件：** 新增 `backend/services/milestone_summary_service.py`，必要时复用 `backend/pipeline/ai_client.py`。

1. 从持久化的合并审核报告构建稳定、最小化的上下文：检查项名称、最终通过状态、原因、缺失字段和整改建议；记录系统名、文件名、审核类型及时间。
2. 复审使用合并后的最终报告；人工确认通过同时传递原失败状态与确认动作，禁止声称自动审核通过。
3. 对 reason、missing_fields、suggestions 等字段应用现有隐私遮罩；明确排除 evidence、value、raw report、ZIP 字节及联系人信息。
4. 使用现有 AI endpoint/model/key/timeout 生成中文摘要，限制返回长度并拒绝空结果；将 prompt version 与报告 hash 持久化。
5. 确定性提取 passed/failed 列表并作为独立结构返回；AI 不能增删事实。
6. 单元测试涵盖输入脱敏、未通过项完整性、AI 输出校验、全通过、复审与人工确认文案。

**验证：** `python -m unittest backend.tests.test_milestone_summaries`

## 任务 3：审核轮次保存时创建待生成记录

**文件：** `backend/services/review_store.py`、相关创建轮次服务与测试。

1. 找出完整审核、复审、人工确认通过及其他会持久化 `ReviewRun` 的入口，统一在创建审核轮次的同一数据库事务中插入唯一 `pending` 摘要记录。
2. 将提示词生成调度留在事务提交之后，避免事务未提交时 worker 读不到轮次。
3. 调度唤醒失败不能回滚审核结果；待处理行由 worker 后续轮询恢复。
4. 确认旧调试接口若保存轮次也遵循相同规则；纯即时预览且不落库的接口不创建摘要。
5. 测试 full、recheck、force-pass 各有一条任务；重复触发不重复建行，审核数据及结果不受影响。

**验证：** `python -m unittest backend.tests.test_review_store backend.tests.test_review_tasks`

## 任务 4：独立持久化生成 Worker

**文件：** 新增 `backend/services/milestone_summary_manager.py` 及 manager/service 测试。

1. 建立独立于 `ReviewTaskManager` 的单线程消费者；短事务 claim `pending`，再在事务外调用 AI，最后写回 `ready` 或 `failed`。
2. 使用可恢复的 claim/租约或启动恢复策略处理进程中断留下的 `generating`；避免 SQLite 网络调用期间持有写锁。
3. 对配置缺失、超时、服务端错误、空响应和无效输出有限次退避重试；超过次数转 `failed` 并安全截断错误文本。
4. 为 lifespan 集成启动、停止、可用性与异常日志。此 worker 不占用审核任务单 Worker；审核任务仍按原有时点完成。
5. 支持仅对 `failed` 摘要显式重试；并发重试只允许一个 claim 成功。
6. 测试 worker 重启恢复、重复 claim、失败退避、手动重试、AI 不可用时审核照常成功，以及摘要异常不改变报告/任务字段。

**验证：** `python -m unittest backend.tests.test_milestone_summaries backend.tests.test_review_tasks`

## 任务 5：历史轮次幂等回填

**文件：** 里程碑摘要 service/manager、数据库迁移或后台启动协调测试。

1. 后台启动后扫描缺少摘要记录的既有 `review_runs`，以唯一约束和短事务幂等创建 `pending` 项。
2. 复用独立 worker 排队处理，限制每次扫描批量，避免启动同步等待 AI 或一次性持有长事务。
3. 无需上传 ZIP、附件或原始文件；只依据已保存报告。
4. 测试历史回填重复执行、部分完成后重启以及附件缺失场景，不重复审核且不重复建记录。

**验证：** `python -m unittest backend.tests.test_milestone_summaries`

## 任务 6：时间线服务与 API

**文件：** 新增 `backend/services/milestone_timeline_service.py`（如职责需拆分）、`backend/main.py`、新 API 测试。

1. 将 `review_tasks` 与 `review_runs` 合并为单次提交事件：成功 task+run 只返回一项；force-pass 独立作为 run；无 run 的 queued/running/failed task 单独返回。
2. 以事件时间倒序返回全局和系统时间线，支持有界 `limit`、`offset`、审核状态及 AI 说明状态过滤。
3. 返回 processing/review/summary 三类分离状态、材料名、system、task/run IDs、AI 段落、确定性 passed/failed 项及安全化错误。
4. 提供 `GET /api/milestones`、`GET /api/systems/{system_id}/milestones` 和 `POST /api/review-runs/{run_id}/milestone-summary/retry`。
5. 处理系统/轮次不存在、任务无审核报告、摘要尚未生成、状态冲突和分页边界；不要把 `failed` task 描述成审核未通过。
6. API 测试检查状态码、响应字段、分页、聚合去重、权限沿用现有 API 约定和报告一致性。

**验证：** `python -m unittest backend.tests.test_milestone_api`

## 任务 7：接口文档、全量回归与交付

**文件：** `docs/backend-api-inventory.md`、必要的 README API 索引。

1. 为三个接口补齐用途、请求/查询参数、返回字段、状态码、错误和完整 JSON 示例。
2. 更新总 API 清单与 endpoint 数量/目录（如文档中维护了计数）。不改前端。
3. 执行新增测试，再执行 `python -m unittest discover -s backend\tests -p "test_*.py"`。
4. 检查 `git diff --check`、OpenAPI 路由注册、新旧数据库迁移和 worker 启停。
5. 复核最终 diff，确认没有触碰用户已有前端改动或无关信息提取删除改动。

## 顺序与完成标准

按任务 1 → 2 → 3 → 4 → 5 → 6 → 7 顺序实现；任务 3 可在任务 4 的 scheduler 接口定义后接线，但不得将 AI 调用置于审核事务/Worker 内。验收需同时满足：历史与新轮次均可追溯；每个报告轮次最多一条摘要；AI 失败不会影响审核；每次时间线仍准确展示全部未通过项；处理失败与审核失败语义清楚区分；接口文档完整且全量测试通过。

## 风险与控制

- **AI 改写遗漏未通过项：** API 保留结构化 failed_items，AI 文字不作为审核依据。
- **旧报告字段不统一：** 事实构建器兼容历史缺字段；缺失事实不推断，测试典型旧报告。
- **并行写库/重复生成：** 唯一约束、短事务 claim、有限重试和 WAL busy timeout。
- **历史批量请求影响新结果：** 生成 worker 独立并限制 claim 策略；审核队列优先级和生成吞吐不相互阻塞。
- **错误日志泄密：** 仅保存稳定错误码和截断后的安全说明，不记录 prompt、API key 或原始材料。
