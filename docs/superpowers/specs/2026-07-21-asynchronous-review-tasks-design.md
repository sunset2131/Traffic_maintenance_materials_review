# 异步审核任务设计

## 1. 背景

当前前端通过 Axios 和 `async/await` 发起请求，但完整审核、已有系统完整审核和未通过项复审都在 FastAPI 的 `async def` 接口内直接调用同步审核管道。请求只有在 ZIP 解压、文档解析、AI 调用、报告生成和数据库保存全部完成后才返回。

这种实现会把一次审核和当前浏览器页面绑定在一起。用户等待审核时无法自然地切换到其他系统或历史轮次，页面刷新后也没有可恢复的任务状态。把同步函数简单改成 `async def` 不能解决问题，因为文档解析、同步 OpenAI 客户端和同步 SQLAlchemy 调用仍会占用执行线程。

本设计将审核改为单机后台任务：上传请求只创建持久化任务，现有同步审核管道由进程内单线程 Worker 串行执行，前端通过短轮询获取任务状态。审核期间，系统查询和历史报告浏览继续正常工作。

## 2. 目标与非目标

### 2.1 目标

- 上传被服务端接受后立即返回任务 ID，不等待审核完成。
- 全局最多执行一个审核任务，其余任务按创建顺序排队。
- 审核运行时，用户可以查看其他系统、当前系统的历史报告以及下载已有报告。
- 页面刷新或关闭后重新打开，仍能从 SQLite 恢复 `queued` 或 `running` 状态。
- 当前系统重新审核时，`System.latest_*` 和已完成报告保持不变，直到新结果成功提交。
- 任务成功后关联最终系统和审核轮次；任务失败不损坏已有报告。
- 保留现有同步审核管道，不要求将解析、AI 或 SQLAlchemy 全面改写成异步实现。

### 2.2 非目标

- 不支持多个审核任务并行执行。
- 不引入 Redis、Celery、RQ、WebSocket 或 SSE。
- 不提供精确百分比、逐检查项实时结果或中间报告。
- 不保证服务进程重启后自动续跑；中断任务由用户重新提交。
- 不支持多个 Uvicorn Worker 或多台应用实例共同消费任务。
- 不新增任务取消、暂停、重试或自动重试能力。

## 3. 已确认的使用约束

- 部署方式为单机、单应用进程、少量内网用户。
- 全局一次只运行一个审核任务。
- 任务状态必须持久化到 SQLite。
- 用户界面只展示 `排队中`、`审核中`、`已完成`、`失败`，不展示阶段或进度百分比。
- 服务重启导致的未完成任务允许人工重新提交。

### 3.1 统一语言

本设计固定使用以下术语，代码、API、数据库和界面文案不得混用：

| 术语 | 精确定义 |
|---|---|
| 审核任务（`ReviewTask`） | 一次已被服务端接受、等待或正在执行的工作请求。任务描述执行生命周期，不等同于审核结果。 |
| 审核轮次（`ReviewRun`） | 一次已经完整提交到数据库、可供查询和导出的不可变审核结果。失败或中断的任务不会产生审核轮次。 |
| 新系统完整审核（`new_full`） | 提交时尚无目标 `system_id`，由材料识别系统身份，成功后产生 `review_type=full` 的审核轮次。 |
| 已有系统完整审核（`existing_full`） | 提交时明确目标 `system_id`，成功后在该系统下产生 `review_type=full` 的新轮次。材料中识别出的系统名称不改变目标系统身份。 |
| 复审（`recheck`） | 以明确的 `base_run_id` 为基准，只重跑该轮次未通过项，并将新结果与该基准轮次合并。 |
| 活动任务 | 状态为 `queued` 或 `running` 的任务。 |
| 终态任务 | 状态为 `succeeded` 或 `failed` 的任务。 |
| 最新报告 | `System.latest_run_id` 指向的最近一个已完成审核轮次，不包括排队中或审核中的任务。 |

`ReviewTask.task_type` 使用 `new_full`、`existing_full`、`recheck`；`ReviewRun.review_type` 继续只使用现有的 `full`、`recheck`。不再使用同一个 `review_type` 字段同时表达“任务入口”和“结果类型”。

### 3.2 领域不变量

以下条件在任何成功事务后都必须成立：

1. 全库最多有一个 `running` 审核任务。
2. 同一非空 `system_id` 最多有一个活动任务。
3. `succeeded` 任务必须同时具有 `system_id`、`review_run_id`、`started_at` 和 `finished_at`，且关联的审核轮次属于同一系统。
4. `failed` 任务没有 `review_run_id`；任务失败不能改变任何系统的 `latest_*`。
5. `queued` 任务没有 `started_at`、`finished_at` 或 `review_run_id`。
6. `running` 任务具有 `started_at`，但没有 `finished_at` 或 `review_run_id`。
7. `new_full` 任务提交时 `system_id` 为空；`existing_full` 和 `recheck` 提交时 `system_id` 非空；只有 `recheck` 具有 `base_run_id`。
8. 一个审核轮次最多关联一个审核任务；一个成功任务只产生一个审核轮次。
9. 任务终态不可回退，任务也不能通过“重试”转回活动状态；人工重新提交会创建新的任务 ID。
10. 活动任务不会改变历史报告的可见性、内容或用户当前选择。

### 3.3 已决策的架构权衡

| 方案 | 决策 | 原因 |
|---|---|---|
| 进程内单 Worker 线程 + SQLite 状态 | 采用 | 满足单机、串行、可刷新查看的目标，能复用现有同步管道，部署成本最低。 |
| `BackgroundTasks` / 裸 `asyncio.create_task` | 放弃 | 缺少持久化队列、原子领取、全局串行和清晰的应用生命周期。 |
| 全面改用异步 OpenAI、异步 ORM 和异步文档解析 | 放弃 | 改动面大，且 CPU/第三方解析器并不会因 `async def` 自动异步；不是解耦页面等待的必要条件。 |
| 独立本地 Worker 进程 | 暂不采用 | 隔离更好，但增加进程管理和 SQLite 多进程协调；当前目标明确为单机轻量部署。 |
| Redis/Celery/RQ | 放弃 | 能提供持久重试和横向扩展，但超出当前可靠性与部署需求。 |
| WebSocket/SSE | 放弃 | 只有四态且允许 3 秒延迟，短轮询更简单可靠。 |

如果未来要求进程重启后自动续跑、多进程部署或多个审核并行，必须重新评估独立 Worker/外部队列，不能把本方案的线程执行器继续外推。

## 4. 总体架构

新增持久化的 `ReviewTask` 任务实体和进程内 `ReviewTaskManager`。审核结果实体与任务实体职责分离：

- `ReviewTask` 表示一次提交和执行过程。
- `ReviewRun` 只表示已经完整落库的审核结果。
- `ReviewTaskManager` 负责唤醒、原子领取任务并调度同步业务逻辑。
- 一个长生命周期的 `ThreadPoolExecutor(max_workers=1)` 消费循环保证进程内串行执行。
- FastAPI 主线程继续处理系统列表、历史报告和文件下载等请求。

数据流：

```text
上传 ZIP
  -> 校验请求并保存上传文件
  -> 创建 queued ReviewTask 并提交数据库事务
  -> 返回 202 Accepted + task_id
  -> 唤醒单线程 Worker
  -> Worker 按 created_at、id 顺序原子领取任务
  -> 状态变为 running
  -> 执行现有同步审核、复审合并和报告构建
  -> 在同一事务中保存审核结果并完成任务
  -> 状态变为 succeeded，关联 system_id 和 review_run_id
```

任务运行期间不修改目标系统的 `latest_run_id`、`latest_status`、`latest_score` 或 `latest_review_at`。用户仍然看到上一轮已完成结果，活动任务通过独立任务状态展示。

### 4.1 组件边界

为避免继续扩大现有 `backend/main.py` 和 `frontend/src/App.vue`，实现按以下最小边界组织：

| 组件 | 单一职责 | 不负责 |
|---|---|---|
| `backend/review_task_router.py` | 创建/查询任务的 HTTP 契约、状态码和请求校验 | 不执行审核、不直接管理线程 |
| `backend/services/review_task_service.py` | 入队事务、原子领取、状态转换、查询和资源序列化 | 不调用 AI、不持有长事务 |
| `backend/services/review_task_runner.py` | 按 `task_type` 加载输入、调用管道、组织结果 Unit of Work | 不管理 HTTP 或轮询 |
| `backend/services/review_task_manager.py` | Worker 生命周期、Event 唤醒、串行消费和健康状态 | 不包含任务类型业务分支 |
| `backend/db/models.py` | `ReviewTask` ORM 模型和关系 | 不实现状态转换规则 |
| `frontend/src/components/ReviewTaskStatus.vue` | 活动/最近任务展示、终态操作和无障碍播报 | 不拥有系统/报告导航状态 |
| `frontend/src/composables/useReviewTasks.js` | 活动/最近任务加载、轮询去重、终态检测和生命周期清理 | 不执行系统导航 |
| `frontend/src/App.vue` | 合并任务状态与现有系统导航，响应“查看报告”事件 | 不实现轮询时序或任务状态推断 |
| `frontend/src/api/index.js` | 创建和查询任务的 API 封装 | 不推断状态转换 |

`main.py` 只在 lifespan 中装配管理器并挂载 router。任务状态服务和 runner 通过显式依赖传入 Session factory、pipeline runner 和通知调度器，使并发测试可以使用隔离数据库和可控假管道。

## 5. 数据模型

新增 `review_tasks` 表，包含以下字段：

| 字段 | 类型 | 约束与含义 |
|---|---|---|
| `id` | Integer | 主键 |
| `task_type` | String(32) | `new_full`、`existing_full` 或 `recheck` |
| `status` | String(32) | `queued`、`running`、`succeeded` 或 `failed`，建立索引 |
| `system_id` | Integer nullable | 已有系统任务在提交时写入；新系统识别成功后回填，外键指向 `systems.id` |
| `base_run_id` | Integer nullable | 复审提交时锁定的基准轮次，外键指向 `review_runs.id` |
| `review_run_id` | Integer nullable unique | 成功任务产生的最终轮次，外键指向 `review_runs.id` |
| `source_file_name` | String(512) | 用户上传时的原始文件名 |
| `source_file_path` | String(1024) | 相对于 `UPLOAD_DIR` 的服务端 ZIP 路径；只供内部使用，不进入 API 响应 |
| `source_file_size` | Integer | 上传文件字节数 |
| `request_payload_json` | Text nullable | `new_full` 负责人等执行所需参数，不保存密钥或请求头；进入终态时清空 |
| `error_code` | String(64) nullable | 稳定、可判断的失败类型 |
| `error_message` | Text nullable | 面向用户的脱敏错误摘要 |
| `created_at` | DateTime | 排队时间，建立索引 |
| `started_at` | DateTime nullable | Worker 成功领取时间 |
| `finished_at` | DateTime nullable | 成功或失败时间 |

任务状态转换固定为：

```text
queued -> running -> succeeded
   |          |
   +--------> failed
```

| 转换 | 唯一责任方 | 允许场景 |
|---|---|---|
| 创建为 `queued` | 提交服务 | 文件和请求已校验、任务事务成功 |
| `queued -> running` | 审核 Worker | 原子领取任务 |
| `running -> succeeded` | 审核结果 Unit of Work | 审核结果和任务终态同一事务成功 |
| `running -> failed` | 审核 Worker | 执行或持久化失败 |
| `queued -> failed` | 启动恢复 | 服务重启使内存调度上下文丢失 |

除表中路径外的状态更新全部视为程序错误。

所有时间在数据库中按项目现有约定保存为 naive UTC，通过 API 序列化为带 `Z` 的 ISO 8601。任务表为 `task_type` 和 `status` 添加 `CHECK` 约束，并建立 `(status, created_at, id)`、`(system_id, status)` 索引；`review_run_id` 具有唯一约束。

任何终态都不能回退或被同一 Worker 再次执行。应用层必须校验状态转换；领取任务时使用数据库事务再次确认当前状态为 `queued`，并验证第 3.2 节的不变量。

同一系统最多有一个 `queued` 或 `running` 任务。提交服务必须通过 SQLite `BEGIN IMMEDIATE` 串行执行“检查活动任务、检查队列容量、插入任务”，不能使用普通的先查后写流程。应用只允许一个进程和一个 Worker；数据库事务是对同进程并发请求的第二层保护，不代表支持多实例部署。

## 6. 任务管理器

新增 `ReviewTaskManager`，生命周期与 FastAPI 应用一致：

- `init_db()` 完成且遗留任务恢复完成后，创建 `ThreadPoolExecutor(max_workers=1)`，只提交一个长生命周期消费循环。
- 消费循环使用 `threading.Event` 唤醒。任务事务提交成功后调用 `wake()`；即使丢失一次唤醒，消费循环也每 1 秒扫描一次数据库，数据库始终是队列真相来源。
- 每轮先清除 Event，再尝试领取任务；无任务时等待 Event 或 1 秒超时，避免“提交发生在检查与等待之间”造成永久休眠。
- 每个任务结束后立即继续领取下一条，不为每个任务反复创建线程或执行器。
- 每次数据库操作使用独立的 SQLAlchemy Session，不能跨线程共享 Session。
- Worker 捕获所有任务级异常，防止一个失败任务终止消费循环。
- 管理器保存在 `app.state.review_task_manager`，不使用可被模块重复导入创建的全局单例。
- 关闭时先拒绝新任务并设置停止标志，不再领取下一条；已经进入同步 OpenAI 调用的线程无法安全取消，正常关闭可能等待该任务结束，强制终止则由第 10 节的启动恢复处理。

内存中的 Future 只负责唤醒和运行，SQLite 中的 `ReviewTask` 才是状态来源。任务查询接口不能依赖 Future、线程 ID 或进程内字典。

现有 `run_pipeline()`、文档解析、同步 OpenAI 调用和报告生成继续在 Worker 线程中同步执行。该方案的目标是释放 FastAPI 请求处理路径，而不是提高单个审核任务的运行速度。

### 6.1 原子领取算法

领取任务必须在一个 `BEGIN IMMEDIATE` 事务中执行：

1. 如果已经存在 `running` 任务，不领取新任务并回到等待状态。
2. 按 `created_at ASC, id ASC` 查询第一条 `queued` 任务。
3. 再次确认其状态为 `queued`。
4. 原子更新为 `running`，设置 `started_at`，清空遗留错误字段并提交。
5. 提交后才读取文件并运行审核管道，不能在领取事务中执行文件或网络操作。

即使本版本只有一个 Worker，也必须保留第 1 步和事务边界，避免测试、开发热重载或误配置造成两个任务同时进入 `running`。

### 6.2 入队与容量保护

异步队列会让上传文件在磁盘上累积，因此新增配置：

```dotenv
REVIEW_MAX_UPLOAD_BYTES=209715200
REVIEW_MAX_QUEUED_TASKS=20
DEBUG_REVIEW_ENDPOINTS_ENABLED=false
```

- 单个 ZIP 默认最多 200 MiB，超出返回 `413 REVIEW_UPLOAD_TOO_LARGE`。
- 最多允许 20 个 `queued` 任务；`running` 不计入该上限。队列已满返回 `429 REVIEW_QUEUE_FULL`，并提供 `Retry-After: 30`。
- 队列容量和同系统活动任务在读取完整上传内容前先做快速检查，在最终插入事务中再次检查；最终事务结果具有权威性。
- 上传以固定大小分块写入 `UPLOAD_DIR/review-tasks/.tmp/`，边写边计数，不再用 `await file.read()` 将整个 ZIP 长期保存在请求协程内存中。
- 临时文件使用服务端生成的 UUID，原始文件名只作为展示元数据。任务事务成功前，通过原子重命名移动到 `UPLOAD_DIR/review-tasks/{uuid}.zip`。
- `source_file_path` 只存相对路径；Worker 解析后必须确认最终路径仍位于 `UPLOAD_DIR` 内，防止路径逃逸。
- 请求校验或事务失败时删除对应临时/最终文件；启动时清理 `.tmp` 中超过 24 小时且未被任务引用的文件。
- 同步调试接口默认关闭，避免绕过队列直接并发执行审核管道；仅在显式启用的本地诊断环境中开放。

“立即返回”是指服务端接收并安全保存完整上传文件、提交任务记录后立即返回，不包含客户端上传 ZIP 所需时间。

## 7. API 设计

### 7.1 创建任务

保留现有路径，但将语义改为创建异步任务：

```text
POST /api/review/full
POST /api/systems/{system_id}/review/full
POST /api/systems/{system_id}/recheck
```

请求的文件和表单结构保持不变。成功响应改为 `202 Accepted`：

```json
{
  "task": {
    "id": 123,
    "task_type": "existing_full",
    "status": "queued",
    "system_id": 8,
    "base_run_id": null,
    "review_run_id": null,
    "source_file_name": "example.zip",
    "error_code": null,
    "error_message": null,
    "created_at": "2026-07-21T10:00:00Z",
    "started_at": null,
    "finished_at": null
  }
}
```

响应同时包含：

```text
Location: /api/review-tasks/123
Cache-Control: no-store
```

上传文件、负责人数据、目标系统和复审状态必须在创建任务前完成同步校验。校验失败返回对应 `4xx`，不创建任务。文件保存成功但任务事务失败时，删除本次未被任务引用的上传文件。请求路径中的 `system_id`、服务端生成的文件路径和规范化后的负责人数据是任务输入；Worker 不重新信任客户端原始表单。

复审是一个明确例外：如果提交时最新轮次已经通过或没有未通过项，接口沿用现有语义返回 `200`、提示“无需复审”并附 `latest_run_id`，不保存上传文件、不创建任务。前端必须同时处理 `202 + task` 和该 `200` 业务响应。

接口可以保留 `async def` 以分块读取 `UploadFile`，但同步文件写入、`BEGIN IMMEDIATE`、SQLAlchemy 查询和任务事务必须通过独立请求线程执行，不能在事件循环线程中等待 SQLite 锁。该请求线程来自 FastAPI/AnyIO 的通用线程池，不与唯一审核执行器或通知执行器共用。

现有三个接口由前后端协调发布，响应从完整报告变为任务资源属于有意的破坏性变更。仓库内前端必须在同一版本切换；OpenAPI 描述和 README 同步更新。保留的调试接口 `POST /api/review` 和 `POST /api/test/pipeline` 仍为同步诊断接口，不进入任务队列、不能被正式界面调用，并由默认关闭的 `DEBUG_REVIEW_ENDPOINTS_ENABLED` 控制。启用调试接口的环境不在“全局一次只运行一个审核”的生产保证范围内。

### 7.2 查询任务

新增：

```text
GET /api/review-tasks/{task_id}
GET /api/review-tasks?active=true
GET /api/review-tasks?recent=true&limit=20
```

单任务接口返回与创建响应一致的任务资源。不存在时返回 `404`。

活动任务列表返回所有 `queued` 和 `running` 任务，按 `created_at`、`id` 升序排列：

```json
{
  "items": [
    { "id": 123, "status": "running", "system_id": 8 },
    { "id": 124, "status": "queued", "system_id": 11 }
  ]
}
```

`recent=true` 返回最近任务，按 `created_at DESC, id DESC` 排列，`limit` 默认为 20、最小 1、最大 100；它包含活动和终态任务，用于刷新页面后恢复刚刚成功或失败的状态。`active` 与 `recent` 不能同时为真，否则返回 `400`。未提供参数时默认等价于 `active=true`。

任务成功后必须包含 `system_id` 和 `review_run_id`。新系统在识别完成前允许 `system_id` 为空。任务失败时返回稳定 `error_code` 和脱敏后的 `error_message`，完整异常只写服务日志。所有任务查询响应使用 `Cache-Control: no-store`。

API 任务资源不得返回 `source_file_path`、`request_payload_json`、负责人完整信息或内部异常堆栈。允许返回原始文件名，但前端必须按不可信文本渲染。

### 7.3 冲突响应

- 同一系统已有活动任务：返回 `409 REVIEW_TASK_ALREADY_ACTIVE`，并附现有任务 ID。
- 复审提交时系统不存在：返回 `404`。
- 复审提交时没有未通过的最新轮次：返回 `400`。
- Worker 执行前发现 `base_run_id` 不再是最新轮次：任务进入 `failed`，错误码为 `RECHECK_BASE_RUN_STALE`。
- 服务正在关闭或任务管理器未就绪：返回 `503 REVIEW_TASK_MANAGER_UNAVAILABLE`，不创建任务。
- 上传超过限制：返回 `413 REVIEW_UPLOAD_TOO_LARGE`。
- 队列达到上限：返回 `429 REVIEW_QUEUE_FULL`。

结构化错误统一为：

```json
{
  "detail": {
    "code": "REVIEW_TASK_ALREADY_ACTIVE",
    "message": "该系统已有未完成的审核任务。",
    "context": { "task_id": 122 }
  }
}
```

`context` 只包含客户端采取下一步操作所需的非敏感标识。

## 8. 审核结果事务

Worker 领取任务后，业务执行分为计算和持久化两个阶段：

1. 在短只读 Session 中加载并验证任务输入，然后关闭 Session。
2. 在数据库事务外读取 ZIP 并运行解析、AI 和报告构建。长时间 AI 调用期间不能持有 SQLite 写事务。
3. 计算成功后打开短写事务，同时保存或更新 `System`、创建 `ReviewRun`、创建 `ReviewItem`、写入负责人变更，并将 `ReviewTask` 更新为 `succeeded`。

审核结果和任务成功状态必须由同一 Session、同一次 `commit` 提交。现有结果保存服务需要支持由调用方控制事务，不能在任务成功状态写入前内部提前提交。

当前 `save_full_review()`、`save_full_review_for_system()`、`save_recheck_review()` 和 `replace_system_contacts()` 都会自行 `commit/rollback`。实现时应拆成两层：

- `stage_*` 内部函数只校验、创建/更新 ORM 对象并 `flush`，不 `commit`、不 `rollback`、不关闭 Session。
- 现有需要独立事务的公共服务使用薄包装器调用 `stage_*` 后提交，以保持其他调用方语义。
- Review Worker 只调用 `stage_*`，由 Worker 的 Unit of Work 统一提交审核结果、负责人和任务终态。

不得通过给多个服务随意增加 `commit=False` 参数来形成隐式事务协议；事务所有者必须在函数命名和调用层级上明确。

事务提交失败时整体回滚，任务随后在独立短事务中标记为 `failed`。如果进程在数据库提交结果后、发送响应或日志前退出，SQLite 中仍然同时存在成功任务和对应审核轮次，不会产生一边成功、一边运行中的状态。

复审不能继续调用当前“运行时读取最新轮次并直接保存”的 `recheck_failed_items()` 整体流程。它应拆分为：

1. 提交时读取最新轮次，将其 ID 固化为 `base_run_id`，并确认存在未通过项。
2. Worker 计算前按 `base_run_id` 加载基准报告和未通过项，而不是重新选择“此刻最新轮次”。
3. 在计算开始前和结果写事务开始时，分别确认 `System.latest_run_id == base_run_id`。
4. 基于固定基准报告合并结果，再通过无提交的 `stage_recheck_review()` 写入。

第二次校验失败时不写审核结果，将任务标记为 `failed/RECHECK_BASE_RUN_STALE`。这使“复审的对象”始终是提交时用户看到的轮次，不会静默切换到另一份报告。

### 8.1 各任务类型的成功语义

- `new_full`：根据报告中的系统名称和域获取或创建系统，保存首轮或新一轮 `full` 结果，在同一事务中覆盖该系统负责人；如果材料识别到已有 `system_key`，任务关联已有系统，不创建重复系统。
- `existing_full`：始终写入提交时指定的系统，不因材料中的名称不同而切换系统，也不覆盖现有负责人。
- `recheck`：始终写入提交时指定的系统，以 `base_run_id` 的未通过项为目标并产生 `review_type=recheck` 的新轮次。

成功提交后将 `request_payload_json` 清空，减少负责人邮箱、电话等重复留存。审核 ZIP 的保留策略沿用现有项目约定，本设计不自动删除已被任务引用的上传文件。

## 9. 前端设计

### 9.1 状态管理

前端不再 `await` 完整审核结果，只等待创建任务响应。收到任务资源后立即恢复表单和导航能力。

现有全局 `loading` 拆分为局部状态：

- `reviewSubmitting`：上传和任务创建尚未返回。
- `systemsLoading`：系统列表加载。
- `runsLoading`：审核历史加载。
- `detailLoading`：报告详情加载。
- `activeReviewTasks`：来自服务端的活动任务列表。
- `recentReviewTasks`：首次加载时读取的最近任务，用于恢复刚完成或失败的状态。

`reviewSubmitting` 只禁用重复提交，不禁用系统导航、历史轮次、报告详情或下载功能。后台任务的 `queued/running` 状态不能被当作页面加载状态。

### 9.2 任务展示

- 页面顶部增加紧凑的审核任务状态区，显示一个 `审核中` 任务和其后的 `排队中` 任务。
- 已有关联系统的任务在左侧系统列表中增加独立任务标识。
- 系统原有 `通过/未通过` 标识继续表示上一轮已完成结果。
- 新系统任务在 `system_id` 为空时显示原始 ZIP 文件名；完成后使用识别出的系统显示名称。
- 任务状态区始终完整显示所有活动任务，并在其下折叠显示最近 20 条终态任务；活动任务不能因 recent 数量限制被截断。
- 失败任务显示错误摘要和“重新提交”入口，但不清空或覆盖历史报告。浏览器不能自动恢复本地文件选择，因此“重新提交”只打开正确的上传模式，用户仍需重新选择 ZIP；它不会复用服务器上的旧文件，也不会改变原失败任务。

任务状态文案映射：

| 后端状态 | 前端文案 |
|---|---|
| `queued` | 排队中 |
| `running` | 审核中 |
| `succeeded` | 已完成 |
| `failed` | 失败 |

### 9.3 轮询

- 应用初始化时查询活动任务。
- 应用初始化时同时查询最近 20 条任务，使刷新后仍能看到刚刚成功或失败的任务。
- 存在活动任务时，每 3 秒查询一次 `GET /api/review-tasks?active=true`。
- 页面重新获得焦点时立即刷新一次。
- 没有活动任务时停止定时轮询。
- 组件卸载时清理定时器，防止重复轮询。
- 单次轮询失败不清空上一份任务状态；显示连接错误并在下一周期继续尝试。
- 同一时刻只允许一个活动任务轮询请求在途。新的刷新触发时应复用在途 Promise 或取消旧请求。
- 每次请求带本地递增序号，只有最新序号的响应可以更新状态，防止慢响应覆盖更新结果。

前端保留本次会话中已知的活动任务 ID。当某个 ID 从活动列表消失时，查询单任务接口确认其终态，不能仅根据“列表中消失”推断成功。终态确认完成后刷新最近任务列表。

### 9.4 完成后的行为

- 任务成功后刷新系统列表和对应系统的审核历史。
- 不强制切换当前系统、工作区页签或审核轮次。
- 显示“审核已完成”，并提供“查看报告”操作。
- 用户点击“查看报告”后，根据任务返回的 `system_id` 和 `review_run_id` 导航。
- 如果用户正在查看同一系统的旧轮次，仍保留当前选择，直到用户主动打开新轮次。
- 浏览器关闭期间完成的任务不需要弹出历史通知；重新打开后，系统列表和审核历史自然反映新结果。
- 后台刷新系统和轮次必须使用不改变选择的静默刷新函数，不能复用当前 `loadSystems(true)` 的“选择最新系统/轮次”语义，也不能触发 `flushHandoverIfNeeded()`、关闭交维编辑区或覆盖未保存交维内容。
- 完成提示使用 `aria-live="polite"`，状态轮询本身不反复播报；仅在任务从活动状态进入终态时播报一次。

### 9.5 API 客户端与提交行为

- `uploadFullReview()`、`reviewExistingSystemFull()` 和 `recheckSystem()` 返回任务资源，不再返回 `system/run/report`。
- Axios 审核提交仍允许长上传，但不再需要为服务端完整审核设置无限等待语义；报告查询和下载配置保持不变。
- `handleUpload()` 收到 `202` 后登记任务、清空提交中状态并启动轮询，不调用 `loadSystems(true)`，也不尝试从响应读取 `result.run`。
- `handleUpload()` 收到复审的 `200 无需复审` 响应时只展示消息并保留当前报告，不登记虚假任务。
- 新系统任务提交成功后可以清空负责人表单；任务失败后的重新提交由最近任务中已保存的 `task_type/system_id` 决定打开哪个上传入口，但联系人仍由用户确认。
- 系统列表中的活动标识通过 `system_id` 关联；`new_full` 在成功前没有系统列表归属，只显示在全局任务状态区。

## 10. 错误处理与恢复

### 10.1 提交错误

ZIP 扩展名、空文件、负责人数据、目标系统或复审状态不合法时，接口直接返回 `4xx`。这类错误发生在任务创建前，不能产生失败任务记录。

### 10.2 执行错误

ZIP 解压、文档解析、AI 请求、报告生成或数据库保存失败时：

- 记录包含任务 ID 的完整服务端异常日志。
- 将任务标记为 `failed` 并写入 `finished_at`。
- `error_message` 只包含适合用户查看的摘要，不包含 API Key、SMTP 密码、材料正文、模型原始响应或服务器绝对路径。
- Worker 继续领取下一条排队任务。

任务执行期错误码至少固定为：

| 错误码 | 场景 |
|---|---|
| `REVIEW_SOURCE_FILE_MISSING` | 任务引用的 ZIP 不存在、不可读或路径越界 |
| `REVIEW_TASK_PAYLOAD_INVALID` | 持久化请求参数损坏或不符合任务类型 |
| `REVIEW_PIPELINE_FAILED` | 解压、解析、AI 或报告构建失败 |
| `REVIEW_PERSIST_FAILED` | 审核结果事务提交失败 |
| `RECHECK_BASE_RUN_STALE` | 复审基准不再是系统最新轮次 |
| `REVIEW_TASK_INTERRUPTED` | 服务重启导致活动任务中断 |

底层异常不得直接作为 `error_message` 返回；错误码映射到固定中文摘要，完整原因通过带 `task_id` 的日志记录。若连“标记失败”的独立事务也失败，记录 `CRITICAL` 日志并停止消费后续任务，避免数据库不可用时继续产生无法追踪的执行。

### 10.3 服务重启

应用启动时，在接受新任务和启动 Worker 之前扫描所有 `queued` 和 `running` 任务，统一更新为：

```text
status = failed
error_code = REVIEW_TASK_INTERRUPTED
error_message = 服务重启导致审核任务中断，请重新提交。
finished_at = 当前时间
```

本版本不自动重新执行遗留任务，避免对同一材料重复调用 AI 或生成重复审核轮次。

恢复事务必须在 FastAPI lifespan 的 `yield` 之前完成，恢复完成后才启动任务管理器和接受请求。若恢复失败，应用启动失败，不能在任务状态未知时继续提供入队能力。

### 10.4 通知邮件

审核结果事务成功后，任务即可标记为 `succeeded`。负责人通知在结果提交后执行：

- 通知成功或失败继续写入现有通知记录。
- 通知失败不修改审核任务状态和审核结果。
- 通知通过独立的非审核后台执行路径调度，不占用唯一的审核执行器，不延迟下一条排队审核。
- 通知不得阻塞系统报告查询或改变审核队列顺序。
- 通知调度失败记录日志，但不能重新执行审核管道。

通知规则保持现有业务语义：

- `new_full` 只在生成该系统第 1 个 `full` 轮次且存在启用联系人时通知。
- `existing_full` 和成功产生新轮次的 `recheck` 在通知开关开启时通知当前启用联系人。
- 复审提交时若最新轮次已经通过，应在创建任务前返回现有“无需复审”业务响应，不创建空任务。

通知执行使用独立的 `ThreadPoolExecutor(max_workers=1)` 和独立 Session。它是尽力而为的进程内后台动作，不是持久化消息队列：如果进程在审核结果提交后、通知开始前退出，本版本不承诺重放该通知。该限制必须写入运行说明和测试预期，不能把 `succeeded` 解释为“通知已发送”。

## 11. 并发与部署约束

- Uvicorn 必须以单 Worker 运行；开发环境 `reload=True` 不等于多业务 Worker。
- 不允许通过 `--workers 2` 或多实例方式部署本版本。
- README 的正式启动命令必须明确 `--workers 1`，生产配置不得设置 `WEB_CONCURRENCY > 1`。当前实现无法可靠检测所有外部进程管理器，单实例是部署合同而非自动获得的分布式保证。
- `ThreadPoolExecutor(max_workers=1)` 只保证单进程内串行，不是分布式锁。
- SQLite 保持 WAL、外键和 `busy_timeout=5000`。
- 长时间解析和 AI 调用不持有数据库事务。
- Worker 与 Web 请求不能共享 SQLAlchemy Session。
- 审核 Worker 与 FastAPI 仍共享 Python 进程和 GIL；AI 网络等待期间查询可正常运行，但 CPU 密集型解析可能提高查询延迟。本设计保证“请求不再等待整个审核”，不承诺进程级资源隔离。
- 如果未来需要多进程、自动恢复或水平扩容，应将任务领取迁移到独立队列和 Worker，不应继续扩展当前进程内执行器。

## 12. 迁移、可观测性与运维

### 12.1 数据库迁移

- `review_tasks` 是新表，由现有 `Base.metadata.create_all()` 创建；现有 `systems`、`review_runs` 和历史报告无需回填。
- 新表创建后显式创建声明的索引，沿用当前 `init_db()` 对中断迁移的恢复方式。
- 首次部署不存在可恢复任务，因此启动恢复是空操作。
- 事务服务重构不得改变历史轮次序列化、系统别名、报告导出或交维邮件读取行为。
- 不修改已有 `ReviewRun.review_type` 数据；任务类型映射只存在于新表。

### 12.2 启动与健康检查

lifespan 顺序固定为：

```text
创建目录
  -> 初始化/迁移数据库
  -> 清理过期上传临时文件
  -> 将遗留活动任务标记为 interrupted
  -> 创建通知执行器
  -> 启动审核任务管理器
  -> yield，开始接受请求
```

根健康检查新增但不泄露任务内容：

```json
{
  "review_task_manager": "ready",
  "review_task_running": 1,
  "review_task_queued": 2
}
```

管理器停止或消费循环异常时状态为 `unavailable`，审核任务创建接口返回 `503`；只读报告查询仍可使用。

### 12.3 日志与指标

每条任务日志使用结构化上下文字段 `task_id`、`task_type`、`system_id`、`base_run_id`、`review_run_id`，但不记录负责人负载、材料正文或原始模型响应。至少记录：

- `review_task_created`
- `review_task_started`
- `review_task_succeeded`
- `review_task_failed`
- `review_task_interrupted`
- `review_task_notification_scheduled`

健康检查之外，复用应用日志即可，不引入新的指标系统。日志中的耗时由 `started_at` 和 `finished_at` 计算，排队耗时由 `created_at` 和 `started_at` 计算。

### 12.4 数据保留

- `ReviewTask` 作为审核操作记录永久保留，与现有审核历史策略一致。
- 进入终态时清空 `request_payload_json`，不在任务历史中重复保留联系人详情。
- 已被任务引用的 ZIP 继续遵循现有 `uploads/` 保留策略；本功能只自动清理未形成任务的临时文件。
- 任务查询默认限制数量，不能一次返回全部历史。

## 13. 测试设计

### 13.1 后端自动化测试

- 使用可阻塞的假管道验证：管道尚未完成时，上传接口已经返回 `202` 和任务 ID。
- 验证全局只有一个任务为 `running`，其余为 `queued`，并按创建顺序执行。
- 审核运行时，系统列表、审核历史、报告详情和报告下载接口仍可响应。
- 页面轮询对应的任务查询接口能读取最新持久化状态。
- 同一系统重复提交活动任务返回 `409` 和现有任务 ID。
- 使用两个并发提交线程验证 `BEGIN IMMEDIATE` 下同一系统只能创建一个活动任务。
- 队列达到上限时返回 `429`，超大上传返回 `413`，失败上传不遗留孤儿文件。
- 同步调试审核接口默认不可用，不能绕过正式队列。
- 不同系统的任务允许进入队列。
- 新系统任务成功后正确回填 `system_id` 和 `review_run_id`。
- 已有系统完整审核和复审任务成功后生成正确轮次。
- 管道异常后任务进入 `failed`，且下一条排队任务继续执行。
- 启动恢复将遗留 `queued/running` 任务标记为 `REVIEW_TASK_INTERRUPTED`。
- 复审基准轮次过期时任务失败，不写入新审核轮次。
- 最新轮次已通过的复审请求返回“无需复审”且不创建任务。
- 验证复审始终基于 `base_run_id`，不会静默读取后来产生的新轮次。
- 模拟事务提交失败，验证审核结果和任务成功状态不会部分提交。
- 验证现有保存服务拆分后，Worker 的 Unit of Work 中不存在提前 `commit`。
- 通知失败不改变任务的 `succeeded` 状态。
- 审核通知运行时下一条审核仍能开始，证明通知未占用审核执行器。
- recent 查询能在刷新后返回刚成功和刚失败的任务，且任务 API 不暴露内部路径或请求负载。
- 管理器不可用时提交返回 `503`，报告只读接口仍正常。
- 模拟 SQLite 短时繁忙，任务提交等待不能阻塞事件循环上的其他只读请求。
- 错误摘要不包含测试密钥、材料正文或服务器绝对路径。

涉及后台线程的测试必须使用事件或屏障控制执行顺序，不使用不稳定的固定 `sleep`。每个测试结束时关闭执行器并清理测试数据库，防止线程泄漏和跨测试任务串扰。

### 13.2 前端验证

- 提交任务后立即恢复系统导航和历史报告操作。
- 当前系统审核中仍能查看上一轮及更早轮次。
- 可以切换到其他系统并查看、下载已有报告。
- 刷新页面后恢复排队中或审核中的任务状态。
- 刷新发生在任务完成或失败瞬间时，recent 查询仍能恢复终态，不会让任务无提示消失。
- 多个任务正确显示一个“审核中”和其余“排队中”。
- 任务完成后不强制跳转，“查看报告”能打开准确的新轮次。
- 失败任务显示错误，已有报告保持不变。
- 轮询停止、恢复和页面焦点刷新行为正确。
- 慢轮询响应不能覆盖较新的任务状态；同一时刻不存在重复轮询请求。
- 后台完成刷新不会切换当前系统、当前轮次或破坏交维编辑区的未保存内容。
- 前端生产构建成功。
- 桌面和移动视口的任务状态区不遮挡导航，长文件名和错误信息不会溢出容器。

## 14. 验收标准

使用一个可控的阻塞审核任务占住后台 Worker，并在该任务仍为 `running` 时完成以下操作：

1. 上传接口已经返回任务 ID，浏览器不再等待完整审核响应。
2. 用户可以打开其他系统，切换历史轮次并查看已有报告。
3. 用户可以返回当前系统并查看上一轮报告。
4. 用户可以下载任一已完成轮次的 PDF 或 XLSX。
5. 刷新页面后任务仍显示为审核中。
6. 第二个任务显示为排队中，且不会与第一个任务并行执行。
7. 第一个任务完成后不强制跳转，用户可通过“查看报告”打开新轮次。
8. 在任务从活动状态进入成功或失败的临界时刻刷新页面，最近任务区域仍能显示其终态。
9. 模拟审核失败后，旧报告和 `System.latest_*` 保持不变，下一条任务继续执行。
10. 停止任务管理器后，只读报告查询仍可用，新提交返回明确的 `503`。

以上条件全部满足，且后端自动化测试与前端生产构建通过，视为本功能验收完成。
