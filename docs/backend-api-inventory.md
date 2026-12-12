# 后端接口清单

外部系统只读读取系统、审核评分/历史分项和正式资产台账时，使用独立版本化接口 `/api/integration/v1`，授权、网络要求和逐项接口表见[纳管审核数据只读集成接口](review-data-integration.md)。该凭证不等同于管理员会话或资产台账写入凭证，不提供回调。

## 2026-10-26 仅接口表概述

没有新增 HTTP 路径。B/M/S 缺少资产表或资产表解析失败、但接口表有有效数据时，原概述/重试接口支持基于接口清单生成说明，并由程序追加资产信息不足提示；清单状态仍如实保留。完整/元数据返回 `workbooks.assets.summary`，轻量 `/api/systems/{system_id}/extractions/assets-summary` 返回 `summary`。历史未生成概述按批次后台补入队列，不改审核结论或正式台账。详见 [提取数据对接指南](workbook-extraction-integration.md)。

## 2026-10-25 台账历史查询增量

`GET /api/asset-ledger/history` 新增重复参数 `source_type=api&source_type=direct`、`operation=api_update&operation=direct_update`，同参数 OR、不同条件 AND；新增 `request_id` 单值精确匹配（最长200，超过为FastAPI 422 detail数组）。每个 items 项新增 `table_name`；total仍为字段行数，排序及分页不变。完整12个操作值、3种来源标签、请求响应与错误示例见 [台账接口手册 §5.4](asset-ledger-integration.md#54-字段修改历史)。

旧参数保持可选，不强制 record_id/field_code 配对 table_code，不改变系统不存在返回空列表的行为。无时区 from/to 在解析层显式按UTC解释，带时区输入保留原偏移，边界仍为 >=/<=；created_at响应为UTC ISO8601。新页面使用北京时间自然日（微秒末尾），固定北京时间展示。HTTP写入request_id仍最长128，直连历史为TEXT，超过200的编号不能通过查询参数精确筛选，不得截断匹配。

本次没有新增写入口、依赖或预设数据库迁移；不实现历史UI、回滚、导出、record_label或操作级分页。业务错误detail对象、参数错误detail数组保留；台账未迁移/非PostgreSQL仍为明确503。性能实测和专项测试结论见台账手册。


外部助手使用独立的[纳管审核数据只读集成接口](review-data-integration.md)。正式台账见[资产台账接口](asset-ledger-integration.md)。

更新时间：2026-12-12

数据库升级补充：现支持 PostgreSQL 15 / SQLite，接口 URL、请求参数、响应字段和前端轮询方式均不变，前端无需为数据库切换修改调用。PostgreSQL 需停服、显式 schema 初始化及历史导入，详见 [PostgreSQL 部署与迁移](postgresql-migration.md)。仍保持单 API 协调器及单审核任务，不因换库增加 Uvicorn workers。下文 SQLite WAL 自动补列描述仅适用于 SQLite；PostgreSQL 启动校验 Alembic revision，不自动补列。

多域材料接口与完整前端调用示例见 [多域系统材料对接](multi-domain-api-guide.md)。前后端均已接入多域材料操作；系统详情使用各域最新轮次汇总，不再使用域切换。

前端页面直接对接请先阅读 [前端接口调用指南](frontend-api-guide.md)，其中包含 JSON 会话创建、原始 ZIP 上传、取消与任务轮询、台账/监控命令渲染、摘要刷新和文件下载示例；本文保留完整的字段、错误码和 legacy multipart 兼容约定。

本文档面向独立实现前端及对接提取数据的外部应用。除特别说明外，接口返回 JSON，错误返回 FastAPI 标准 `{"detail": ...}`。审核任务上传文件均为 `.zip`；上传会话 PUT 使用原始二进制流，仅 legacy multipart 接口使用 `file` 字段。

除 `GET /api/health` 外，本文所列业务 API 需要平台管理员登录会话。外部数据使用方不要直接复用此清单中的管理员接口；应使用上方专用只读集成接口。

## 调用顺序

1. `GET /` 仅检查服务存活状态，返回 `{"status":"ok"}`；详细依赖就绪检查使用需要管理员会话的 `GET /api/health`。
2. 新前端建议调用 `POST /api/review-uploads` 创建上传会话，再用 `PUT /api/review-uploads/{upload_id}/content` 传输原始 ZIP；上传完成后服务端自动创建审核任务。
3. 保存返回的 `task.id`，轮询 `GET /api/review-tasks/{task_id}`，直到 `succeeded` 或 `failed`；上传阶段使用 `GET /api/review-uploads/{upload_id}` 查询进度。
4. 成功后用任务中的 `system_id`、`review_run_id` 调用审核记录、证据和报告接口。
5. 复审创建上传会话时提供 `task_type: recheck`、`system_id` 和所选材料域最新轮次的 `base_run_id`，仍然沿用同一套任务轮询；过期基准返回 `409 REVIEW_RECHECK_BASIS_STALE`。

旧的三个 multipart 提交接口继续保留为 legacy 兼容入口，供旧前端和外部调用方使用；它们不提供可查询的上传会话进度。

任务状态通常为 `queued`、`running`、`succeeded`、`failed`；提交成功 HTTP `202`。

`GET /` 为匿名存活探针，只返回 `{"status":"ok"}`。`GET /api/health` 为管理员登录后的就绪探针，仅报告服务与数据库连接状态。

正式审核由绑定数据库的单 API 协调器串行调度独立子进程，任务队列存于 PostgreSQL 或 SQLite（WAL）；保持单 API worker 和 `BACKEND_RELOAD=false`。同步数据库操作移入同步路由/工作线程；审核详情、原始报告、全局/系统进度、人工确认通过、报告与清单导出、证据预览使用独立重请求线程池，JSON 编码也在池内完成。系统列表、任务查询、负责人和同名查询不占用重请求槽。

## 业务域、类型与系统身份（2026-10-15）

| 上传 `domain`（审核类别） | 响应 `domain`（业务域） | 响应 `system_type` | 响应 `review_domain` | 材料规则 |
| --- | --- | --- | --- | --- |
| B | B | 应用系统 | B | BM 模板 |
| M | M | 应用系统 | M | BM 模板 |
| S | S | 应用系统 | S | S 模板 |
| S-OS | S | OS纳管 | S-OS | OS 模板 |

请求 `domain` 保留原字段名，表示审核类别；输入兼容 `BM→B`、`OS→S-OS`，去首尾空白并转大写。空串、非字符串和其他值为 `400 REVIEW_DOMAIN_INVALID`。B/M 材料相同，只能根据上传选择区分。未传时新系统自动识别（BM→B），已有系统沿用当前 `review_domain`。S-OS 不能仅凭响应 `domain=S` 回填为 S。

系统可并存 B/M/S/S-OS 材料。系统对象的单值分类字段保留最近轮次口径，胶囊请用 `review_domains/business_domains/system_types`，整体成绩请用 `overall_*`；`latest_runs_by_domain` 给出各域最新轮次 ID。历史轮次、报告和指定 `run_id` 的提取、监控仍是单域快照。PDF/XLSX 报告显示该轮业务域与类型；台账下载只保留提取内容。

上传会话和任务保留 `requested_review_domain/previous_review_domain`、对应业务域和类型字段。新域没有该域基准，previous 为 null；同域更新 previous 为该域，两个 changed 字段均为 false。不得据此显示“切换域”。任务新增 `material_domain_action=new_system|add_domain|update_domain|unknown`、`material_domain_exists`、`material_domain_latest_run_id`；后两者描述提交时基准。Run 增加 `domain_run_no`（域内轮次），`run_no` 继续是系统全局轮次。`system_key` 为稳定身份。

新前端在上传前填写 `system_name`，先查同名候选；相同规范化登记名或展示别名在不同类别也算同名。用户明确选择已有候选后提交 `existing_full + system_id + base_run_id`，不提交新系统名称或负责人；或改成无冲突名称后提交 `new_full`。ZIP 识别名不会覆盖显式名称。旧客户端省略名称仍兼容目录识别，但后台发现同名会失败，不再静默归入已有系统。

### `GET /api/systems/name-conflicts?system_name=订单系统`

- `system_name` 必填，去首尾空白后 1～200 字，不含控制字符；比较时忽略空白。
- 成功 `200 {"items":[{"id":8,"system_name":"原登记名","system_alias":"订单系统","display_name":"订单系统","domain":"S","system_type":"应用系统","review_domain":"S","latest_run_id":25,"latest_run_no":5}]}`；无同名为 `{"items":[]}`。显示名优先使用修改后的别名；多个候选需明确选择，不推测目标。
- `Cache-Control: no-store`。查询是预检查，不预留名称；创建会话和入队会再次权威检查。参数缺失或过长为 422，空白/控制字符为 400。
- 新系统重名：`409 REVIEW_SYSTEM_NAME_CONFLICT`，`detail.context.candidates` 为同结构候选数组。名称已有活动新建上传/任务占用：`409 REVIEW_SYSTEM_NAME_BUSY`，context 含 `upload_id/task_id`。取消、过期或失败后释放名称；并发新建只接受一个申请。

原始 ZIP 内容流和 legacy multipart 上传共用接收准入，在读取请求体前限制并发，`API_UPLOAD_CONCURRENCY` 默认 2；重请求 `API_HEAVY_CONCURRENCY` 默认 2。槽满立即返回 `429`，分别为 `{"detail":{"code":"UPLOAD_BUSY","message":"上传接收繁忙，请稍后重试。"}}` 和 `{"detail":{"code":"HEAVY_REQUEST_BUSY","message":"文件处理繁忙，请稍后重试。"}}`，均带 `Retry-After: 5`。这是请求准入限制，任务排队上限仍由 `REVIEW_MAX_QUEUED_TASKS` 控制，默认 20，队列满的 `REVIEW_QUEUE_FULL` 保持 `Retry-After: 30`。

其中审核详情 `GET /api/review-runs/{run_id}`、原始报告 `/raw`、全局及系统 `/milestones` 遇到槽满时允许最多等待 1 秒；等待名额最多为重请求并发数的 4 倍（默认 8），满额或超时才返回上述 429。等待使用异步方式，不占工作线程或数据库连接，取消请求会释放等待名额；已开始执行的工作完成后才释放执行槽。其他重请求仍直接拒绝。前端仅对 GET 的 `HEAVY_REQUEST_BUSY` 按 `Retry-After` 自动重试一次，离开页面或切换系统/轮次时取消旧请求；POST/PUT 不自动重试，避免重复操作。

## 审核与复审

### 异步上传会话（推荐）

异步上传把大 ZIP 的网络接收与审核任务创建分开，避免前端在单个长 multipart 请求中等待。上传会话创建、状态查询和取消不会占用文件接收槽；原始内容接收受 `API_UPLOAD_CONCURRENCY` 限制，默认最多同时接收 2 个文件。服务器不会把 ZIP 读入内存，使用约 1 MiB 分块写入 `uploads/review-tasks/.tmp`，校验通过后才原子归档并自动入队。

#### `POST /api/review-uploads`

- 请求 `application/json`：`task_type=new_full|existing_full|recheck`，`domain=B|M|S|S-OS`。`existing_full` 提供 `system_id`；该域首次提交时省略 `base_run_id`，已有该域时必须提供该域最新轮次 ID，缺少返回 `400 REVIEW_BASE_RUN_REQUIRED`。`recheck` 的基准始终必填，域省略时由基准推导；显式域必须与基准一致。已有系统不提交名称/负责人。旧调用省略域时兼容最近轮次；新前端始终明确传域。
- 新系统新增 `system_name`（新前端必填，旧调用可省略），1～200 字，不得空白或包含控制字符；非法返回 `400 REVIEW_SYSTEM_NAME_INVALID`。只在 `new_full` 使用，已有系统必须使用 `system_id`，不能用此字段改名。会话和任务返回 `requested_system_name`（旧请求/已有系统为 null），任务结束后仍保留该字段以便重提。
- 新增域示例：`{"task_type":"existing_full","system_id":8,"domain":"S-OS","file_name":"完整材料.zip","file_size":43418586}`；更新该域时再提供该域 `base_run_id`。新系统仍为 `new_full + system_name + domain + contacts`。
- 保存后追加全局轮次及域内轮次，不覆盖其他域，系统 ID、名称、别名、负责人保持不变。目录冲突在后台解析/AI 前失败，错误码沿用 `REVIEW_DOMAIN_MISMATCH/REVIEW_DOMAIN_AMBIGUOUS/REVIEW_MATERIAL_STRUCTURE_INVALID`；无新增轮次。基准属于另一域返回 `409 REVIEW_BASE_RUN_DOMAIN_MISMATCH`，过期返回 `409 REVIEW_BASE_RUN_STALE` 或 `REVIEW_RECHECK_BASIS_STALE`。
- `file_name` 必须为 `.zip` 文件名，`file_size` 为正整数且不超过 `REVIEW_MAX_UPLOAD_BYTES`，默认 200 MiB（209715200 字节）。
- 成功 `201`：`{"upload": {"id":"随机会话 ID","status":"created","file_size":41943040,"received_bytes":0,"progress":0,...}}`。会话 ID 是后续上传、查询和取消的凭证，不要把客户端本地路径发送给服务端。
- `409` 表示同一系统已有活动审核或上传会话，或复审基准已不是最新轮次；`413` 表示超过文件大小限制；`429 REVIEW_QUEUE_FULL` 表示审核队列已满。创建会话本身不要求审核管理器已启动；如果文件已完成校验并入队但管理器暂时未唤醒，内容上传接口仍返回 `202`，同时返回 `warning`，前端应继续轮询任务，不要重复上传。

#### `PUT /api/review-uploads/{upload_id}/content`

- 请求头 `Content-Type: application/zip`，请求体直接放 ZIP 二进制，不使用 multipart；非浏览器客户端建议提供准确的 `Content-Length`，浏览器自行管理此头。
- Axios/XHR 使用上传进度回调 `loaded / total` 绘制进度条，100% 只表示浏览器已发送文件，仍须等待校验和入队的 `202`。服务端同时持久化 `received_bytes`，接收期间每次更新至少间隔 500 ms（约每秒最多两次），并在接收结束时刷新，减少高速上传的 SQLite 写锁竞争；查询进度也可能在入队前达到 100%，应以 `status` 判断阶段。
- 实际字节数必须等于会话 `file_size`；超过声明大小或配置上限返回 `413 REVIEW_UPLOAD_TOO_LARGE`，接收结束后大小不足返回 `400 REVIEW_UPLOAD_SIZE_MISMATCH`。
- 入队前校验 ZIP 格式与元数据：最多 5000 个条目，单个条目声明解压大小最多 100 MiB，合计最多 500 MiB，拒绝越界路径和加密条目。此阶段不全量解压或校验成员 CRC，材料解压、解析和 AI 审核交给 worker；通过后自动创建原有 `ReviewTask`，返回 `202`：`{"upload":{"status":"review_queued","review_task_id":42,...},"task":{"id":42,"status":"queued",...}}`。
- 入队成功后管理器不可用返回 `202`，附 `warning: {"code":"REVIEW_TASK_MANAGER_UNAVAILABLE","message":"..."}`；唤醒失败同样返回 `202`，警告码为 `REVIEW_TASK_MANAGER_WAKE_FAILED`。文件和任务已保存，继续查询任务，不重复上传，也不将会话改成失败。
- 业务处理失败返回 `4xx/5xx` 的 `detail.code`、`detail.message`，可查询 `failed`、`error_code` 和 `error_message`；取消后的内容请求也可能返回状态冲突，应读取会话状态。客户端断开会记录 `UPLOAD_CLIENT_DISCONNECTED` 并清理临时文件；准入拒绝发生在进入会话处理前，可查询会话状态后再决定重试。

#### `GET /api/review-uploads/{upload_id}`

返回 `{"upload": UploadSession}`。字段包括 `id`、`task_type`、`system_id`、`base_run_id`、`requested_system_name`、本页分类表中的目标/来源字段和两个 changed 字段，以及 `file_name`、`file_size`、`received_bytes`、`actual_file_size`、`progress`、`error_code`、`error_message`、`review_task_id`、`created_at`、`started_at`、`last_progress_at` 和 `finished_at`。分类为冻结快照，不代表审核完成前系统当前类别已改变。时间使用 UTC ISO 格式，未发生的时间及实际大小允许 null。`status` 为 `created`、`uploading`、`validating`、`review_queued`、`failed` 或 `cancelled`。刷新后先查询状态，未入队先取消再重传，不能断点续传。

#### `DELETE /api/review-uploads/{upload_id}`

可取消 `created`、`uploading`、`validating`，以及 `failed` 且 `error_code: UPLOAD_CLIENT_DISCONNECTED` 的会话，返回 `200` 和 `status: cancelled`，重复取消保持幂等。`review_queued` 和其他原因的 `failed` 返回 `409 REVIEW_UPLOAD_NOT_CANCELLABLE`，不存在返回 `404 REVIEW_UPLOAD_NOT_FOUND`。

推荐先 DELETE，服务端确认 `cancelled` 后再 abort Axios/XHR 控制器，避免入队已经完成时误报取消成功。POST 创建会话尚未返回时记录取消意图，等待 `upload.id` 后直接 DELETE，不开始内容 PUT。若 DELETE 返回 `409`，GET 上传会话；存在 `review_task_id` 时再 GET 审核任务并恢复轮询。只有服务端确认取消成功才展示已取消。

上传会话和审核任务均写入 SQLite；`init_db()` 自动创建 `review_uploads` 表和索引，不进行上传中断恢复，回填脚本或单独调用 `init_db()` 不会中断活动上传。只有 `main` lifespan 服务启动阶段调用 `recover_interrupted_uploads`，将遗留的 `created/uploading/validating` 会话标记为 `failed/UPLOAD_INTERRUPTED`，并删除对应部分临时文件及已改名但尚未入队的正式孤立 ZIP。上传会话的 `review_queued` 状态及任务关联保留，但现有审核重启逻辑会将遗留的 `queued/running` 任务标记为 `failed/REVIEW_TASK_INTERRUPTED`，需重新提交，不承诺自动恢复执行。启动时另清理超过一天的临时上传文件；异步上传无需新增依赖。

### Legacy multipart：`POST /api/review/full`

- 用途：新系统完整审核。
- 请求：`multipart/form-data`；必填 `file`（ZIP）、`contacts_json`（负责人 JSON 数组）；可选 `domain=B|M|S|S-OS`、`system_name`，名称与同名限制同新上传接口。
- 示例（以服务地址 `http://localhost:8000` 为例）：`curl -F 'file=@materials.zip' -F 'contacts_json=[{"name":"运维负责人","email":"ops@example.com","enabled":true}]' http://localhost:8000/api/review/full`。
- 至少一名负责人，每名负责人必须有合法且不重复的 `email`。可选 `name`、`phone` 和通知开关 `enabled`（默认 true）。
- 成功：`202`，返回 `{"task": Task}`（完整 Task 字段见后文），响应头 `Location: /api/review-tasks/{id}`、`Cache-Control: no-store`。
- 常见错误：`400` 文件类型、空文件或负责人 JSON 无效；`413` 超过上传限制；`429` 上传接收繁忙或任务队列满；`503` 任务管理器不可用。

### Legacy multipart：`POST /api/systems/{system_id}/review/full`

- 用途：已有系统重新完整审核。
- 请求：`multipart/form-data`；必填 `file`；`domain=B|M|S|S-OS`，该域首次可不传基准，更新已有域传该域最新 `base_run_id`。
- 成功：同上，`task_type` 为 `existing_full`。
- 常见错误：`400` 文件无效，`404` 系统不存在，`409` 存在冲突任务，`413` 超过上传限制，`429` 上传接收繁忙或任务队列满，`503` 服务不可用。

### Legacy multipart：`POST /api/systems/{system_id}/recheck`

- 用途：只复审上一轮未通过检查项；系统已通过时不创建任务。
- 请求：`multipart/form-data`；必填 `file`；查询参数 `review_domain=B|M|S|S-OS` 指定复审域，不传时兼容最近域；服务端取得该域最新基准。新上传会话仍要求显式提交 `base_run_id`。
- 已通过：`200 {"status":"passed","message":"该系统最新审核已通过，无需复审","latest_run_id":1}`。
- 成功：`202`，`task_type` 为 `recheck`，服务端固定当前最新审核记录作为复审基准。
- 复审合并历史已通过检查项与本轮目标检查项，重新计算评分与覆盖率；不恢复旧的全材料实体提取。本页“标准清单信息提取”是独立的固定文件表格快照，不参与评分。

### `GET /api/review-tasks/{task_id}`

- 返回：`{"task": Task}`，完整示例见后文。
- `failed` 时查看 `task.error_code`、`task.error_message`；不会在任务响应中内嵌报告。
- `404` 任务不存在。

### `GET /api/review-tasks`

- 查询：`active=true|false`、`recent=true|false`、`limit=1..100`；`active=true` 与 `recent=true` 不能同时使用。
- 返回：`{"items":[Task]}`，无额外数量字段。默认列出活动任务；`recent=true` 列出最近任务。当前实现是否仅查活动任务由 `recent` 控制，不能用 `active=false` 获取历史。

## 材料模板下载

`GET /api/material-templates` 返回当前磁盘存在的模板数组，每项为 `{"id":"s-container-v2.1","name":"S域容器模板","filename":"统一运维纳管文档_S域_容器_V2.1.zip","review_domains":["S"]}`。B/M 两模板适用 `["B","M"]`；OS 模板适用 `["S-OS"]`（S 域 OS纳管）。

| ID | 名称 | ZIP 文件 |
| --- | --- | --- |
| `container-v1.2` | B/M域容器模板 | `统一运维纳管文档_BM域_容器_V1.2.zip` |
| `s-container-v2.1` | S域容器模板 | `统一运维纳管文档_S域_容器_V2.1.zip` |
| `bm-v2.1` | B/M域模板 | `统一运维纳管文档_BM域_V2.1.zip` |
| `s-v2.1` | S域模板 | `统一运维纳管文档_S域_V2.1.zip` |
| `os-v1` | OS操作系统模板 | `统一运维纳管文档_OS操作系统_V1.zip` |

`GET /api/material-templates/{template_id}/download` 成功返回 `200 application/zip`，`Content-Disposition` 提供下载文件名；未知 ID 返回 `404 {"detail":"模板不存在"}`，文件缺失返回 `404 {"detail":"模板文件不存在"}`。BM 容器模板沿用原 ID，调用方应从列表读取显示名称和文件名；OS 没有容器模板。

## 系统、记录与报告

### `GET /api/systems`

返回 `{"items":[System]}`，每个 System 额外包含 `run_count`；空列表返回 `{"items":[]}`。

可选 `domain=B|M|S` 按业务域筛选（S 包括应用系统与 OS纳管）；`review_domain=B|M|S|S-OS` 精确筛选审核类别；`system_type=应用系统|OS纳管` 筛选类型。多条件取交集，非法值返回 400；`domain=BM` 兼容 B，`review_domain=OS` 兼容 S-OS。`run_count` 包含所有历史类别轮次。

### `PUT /api/systems/{system_id}/alias`

- 请求 JSON：`{"alias":"展示名称"}`；清空可传空字符串。
- 成功返回更新后的系统对象；`400` 缺少或非法别名，`404` 系统不存在。

### `GET /api/systems/{system_id}/runs`

返回 `{"system":System,"runs":[Run],"latest_by_domain":{"B":Run,"S":Run}}`；`review_domain=all` 或省略返回全部历史，单域值仅返回该域。按全局轮次降序，Run 含域内 `domain_run_no`，previous 指该域上一轮。

### 系统级审核汇总与检查项

`GET /api/systems/{id}/review-summary?review_domain=all` 返回各域最新轮次的 `domains:Run[]` 及 `total/passed/failed/warning_count/average_score/coverage_rate/status/review_types/review_domains`。均分、覆盖率按检查项数加权；所有域最新状态通过才整体通过，人工确认通过也按轮次状态处理。可指定单域；无记录时统计为 0、均分和覆盖率为 null。

`GET /api/systems/{id}/review-items?review_domain=all&status=failed&offset=0&limit=100` 只返回各域最新轮次的检查项，响应 `system_id/review_domain/total/offset/limit/items`。`status` 可省略或 `passed|warning|failed`；`limit=1..200`。每项增加 `domain/review_domain/system_type/run_no/domain_run_no`，保留原 `id/run_id` 供证据跳转。系统不存在为 404，非法域为 `400 REVIEW_DOMAIN_INVALID`，非法分页/状态为 422。两个接口使用重请求池，繁忙返回 429。

System 新增 `overall_status/overall_score/overall_coverage_rate/overall_total/overall_passed/overall_failed/overall_warning_count`。`latest_status/latest_score` 保留最近单轮语义，列表和概览应改读 `overall_*`。

### 多域提取、监控与进度

完整提取、metadata、rows、assets-summary、monitor-commands 及两个 XLSX 接口均支持 `review_domain=all|B|M|S|S-OS`。`all` 且不带 `run_id` 时合并每域最新轮次；单域不带 `run_id` 时取该域最新；省略两个参数时兼容系统最近轮次；指定 `run_id` 始终读取历史快照，域不一致为 404。合并结果单值 `domain/system_type` 为 null、`review_domain=all`，另返分类集合与 `source_runs`。合并规则、字段、分页示例见 [多域对接指南](multi-domain-api-guide.md)。

全局 `/api/milestones` 与 `/api/systems/{id}/milestones` 支持 `review_domain`；系统进度新增 `current_by_domain` 和分段 `summary_text`，使用每域最新事件组合，保留每轮原 AI 文本。原 `current` 仍只代表所选范围最近事件；整体进度请用新增字段。

### 标准清单信息提取

审核提交成功后，后端从 BM/S V2.1 模板指定的接口清单、系统资产表提取 Sheet 表头和单元格值；BM 域另会提取可选的 `8.资产配置管理/8.2 容器K8S资产表.xlsx`，S 域对应 `5.资产配置管理/5.2 容器K8S资产表.xlsx`；OS 域没有 K8S 清单。不检索其他文档，不调用 AI 进行字段提取或去重，不影响审核评分。K8S文件只在当前审核上传压缩包中精确匹配到时才出现在响应中；完整审核或复审材料未提交该文件时，不生成/继承 `workbooks.k8s`，前端可据此不渲染。无上传材料的人工确认通过轮次仍继承快照。解析失败且存在历史数据时返回旧值并标记 `stale`。每轮历史独立保留。重复行、重复名称原样返回；变化只报告 Sheet 名，重排序不算变化、重复数量变化算变化。资产清单的 `系统信息` 不作为普通表返回，但其两组字段纳入 AI 摘要和 Sheet 级变化检测；填写说明仍返回前端。AI 摘要输入排除填写说明和示例行，只异步生成系统概述；状态通过下方查询读取，失败可单独重试。

#### `GET /api/systems/{system_id}/extractions?run_id={run_id}`

- OS纳管（`review_domain=S-OS, domain=S, system_type=OS纳管`）返回 `workbooks.devices/accounts`，不返回 `interfaces/assets/k8s` 或 AI `summary`。B/M/S 应用系统继续返回 `interfaces/assets` 及可选 `k8s`。
- `devices` 精确匹配 `1.交维设备清单/1.1 交维设备清单.xlsx`，返回全部工作表，目前依次为：交维设备清单、文件系统规划、用户规划、网络映射关系。设备主表增加存储网IP、网卡、HBA卡、登陆端口等字段，前端应遍历 `sheets[].headers` 动态渲染。
- 旧版 `accounts` 匹配 `11.后台账号/11.1 主机账号清单.xlsx`。平台逐表定位表头，以已知业务列重建工作簿，保留原数据行号，丢弃表头前的说明、密码列、未知列、公式与批注。仅修改密码不会产生变化提示。非空表无法识别或列映射冲突时，平台将此清单排除在审核解析之外，标准提取报告失败，预览返回 `409 conversion_failed`。原始上传 ZIP 保持不变。
- OS 不提取 `6.1 监控接入清单.xlsx`，该表仍参与监控交接审核；已删除的 1.3 表不列为检查要求。设备和账号表不调用 AI 生成概述。
- OS 两项沿用本节状态和变化结构：本轮缺表且有可用历史时继承；没有历史返回 `missing`；新文件不可解析且有历史时返回 `stale`。复审提供新文件则重新提取并比较全部返回工作表，旧轮数据不改写。人工确认通过轮次继承快照。

OS 响应示例（字段值按实际上传内容返回）：

```json
{
  "system_id": 12, "review_run_id": 45, "run_no": 1,
  "workbooks": {
    "devices": {
      "status": "ready", "source_run_id": 45,
      "source_file": "1.交维设备清单/1.1 交维设备清单.xlsx",
      "sheets": [{"name": "交维设备清单", "headers": ["业务IP", "操作系统类型及版本"], "rows": [{"row_number": 2, "values": ["10.1.2.3", "Redhat 7.9"]}]}],
      "changes": {"status": "baseline", "from_run_id": null, "added": [], "removed": [], "changed": []}, "error": null
    },
    "accounts": {
      "status": "ready", "source_run_id": 45,
      "source_file": "11.后台账号/11.1 主机账号清单.xlsx",
      "sheets": [{"name": "主机账号清单", "headers": ["主机名", "主机IP", "用户名"], "rows": [{"row_number": 2, "values": ["app-01", "10.1.2.3", "ops_admin"]}]}],
      "changes": {"status": "baseline", "from_run_id": null, "added": [], "removed": [], "changed": []}, "error": null
    }
  }
}
```

- `run_id` 可选，省略时读取最新审核轮次；轮次必须属于路径中的系统。
- 成功 `200` 返回系统 ID、审核轮次 ID/序号；BM/S 返回 `workbooks.interfaces` 和 `workbooks.assets`，OS 返回 `workbooks.devices` 和 `workbooks.accounts`。BM/S 域当轮提交 K8S 工作簿时额外返回 `workbooks.k8s`；解析错误通过其状态及 `error` 字段返回。OS 域及 K8S 文件缺失的完整审核/上传复审响应不包含该键。
- 每项含 `status`、`source_run_id`、`source_file`、`sheets`、`changes`、`error`。状态为 `ready`、`inherited`、`stale`、`missing`、`failed` 或 `ambiguous`。`stale` 与 `inherited` 仍返回来源快照的表格数据；错误结构为 `{code,message}`。
- Sheet 按上传工作簿顺序返回 `name`、有序 `headers`、`rows`；每行含原始 Excel `row_number` 和与表头顺序对应的 `values` 数组。空单元格为 null；重复表头/行保留。除 OS 账号表清除公式外，无缓存值的公式为 `{"formula":"=...","cached":false}`。
- changes 含 `status`（`baseline|unchanged|changed|unavailable`）、`from_run_id` 及新增/删除/修改的 Sheet 名数组，不返回单元格值差异。
- assets 额外含 `summary`：`status`（`pending|generating|ready|failed`）、`text`、`source_run_id`、`input_truncated` 和 `error`。摘要独立于 Sheet 数据，失败不影响其可读性。
- `workbooks.k8s`（可选）与其他工作簿使用同一状态、Sheet、变化和错误结构，不含 `summary`。K8S模板的首行是分组标题，第二行是真正字段表头；返回的每个数据行保留 `row_number` 和 `values`，跳过“分类”分组行及首列标有“【示例】”的模板示例行。字段包含环境状态、集群名称、命名空间、服务名称、是否启用、映射端口、内存/CPU配额、功能用途、所属域、负责人、镜像及部署信息。压缩包未提供该可选文件时，整个 `k8s` 键省略，而非返回 `status: missing`。
- 系统不存在返回 `404 SYSTEM_NOT_FOUND`；审核轮次不存在或不属于该系统返回 `404 REVIEW_RUN_NOT_FOUND`。响应设置 `Cache-Control: no-store`。

#### `GET /api/systems/{system_id}/extractions/metadata?run_id={run_id}`

返回与全量提取相同的工作簿/来源/变化结构，但每个 Sheet 仅含 `name`、`headers`、`row_count`，不返回 `rows`；适合页面首屏和大表台账。响应仍遵守 BM/S/OS 与可选 K8S 规则。

#### `GET /api/systems/{system_id}/extractions/rows`

按工作表分页读取行：必填 `workbook_type`（`interfaces|assets|k8s|devices|accounts`）和 `sheet_name`，可选 `run_id`、`offset`（默认 0）、`limit`（默认 100，最大 200）和 `q`（最多 200 字符）。返回 `headers`、原始 `row_count`、匹配总数 `total`、`offset`、`limit` 和 `rows`。`q` 会匹配所有单元格及公式，结果按原始行顺序返回；工作簿/工作表不存在返回 `404 EXTRACTION_SHEET_NOT_FOUND`。

多域合并显式传 `review_domain=all`；新增可选 `source_review_domain=all|B|M|S|S-OS`（省略为 all），按来源域和 `q` 过滤后再分页。响应回显来源域筛选，`total` 为过滤后条数，`row_count` 仍为整表条数。单轮快照指定其他来源域返回空列表；非法域返回 400。切来源域或搜索条件时前端重置 offset，不要在当前页内自行筛选。

#### `GET /api/systems/{system_id}/extractions/assets-summary?run_id={run_id}`

仅读取资产概述状态和文本，返回 `system_id`、`review_run_id`、`run_no`、`summary`。页面应轮询此接口，不要反复请求全量台账。

#### `GET /api/systems/{system_id}/monitor-commands?run_id={run_id}`

- 用途：根据指定审核轮次已经保存的标准清单快照，生成主机、磁盘、数据库、中间件/业务、接口、容器六类 Bash 与 PowerShell 监控命令参考。此接口只生成字符串，不执行、不保存命令；不重读 ZIP、不调用 AI、不访问监控目标、不改变审核或提取数据。前端及调用方由其他实现负责展示、选择 Shell 和执行。
- `run_id` 可选并须为正整数；省略时与信息提取接口一致读取系统最新审核轮次。成功返回 `200` 及 `Cache-Control: no-store`；系统不存在 `404 SYSTEM_NOT_FOUND`；轮次不存在或不属于该系统 `404 REVIEW_RUN_NOT_FOUND`；非法参数 `422`。尚无审核轮次时返回 `404 REVIEW_RUN_NOT_FOUND`。
- 无可用清单仍返回 `200`、固定六类空数组及 `workbook_states`。`ready`、`inherited`、`stale` 且有 Sheet 快照时才生成项；继承/过期来源保留 `source_run_id`、状态，`stale` 项带 `STALE_SOURCE` 警告。
- 一项一个指标；TCP 与 HTTP 各拆状态/耗时，磁盘拆总量/可用量/使用率。每项含稳定于同一轮次的 `item_id`、`check_type`、`target`、总体及 Shell 级 `readiness`、`missing_parameters`、`warnings`、`source` 和 `commands.bash/powershell`。ready 仅表示参数完整，不表示目标可达。缺字段或 Shell 平台不兼容时返回 `template` 和明确占位符；禁止推测默认端口、容器 context 或跨表关联。
- 仅读取 BM/S 资产工作表中的物理主机、云主机、数据库及特殊服务器、中间件、文件系统规划；OS 只从交维设备清单、文件系统规划取主机与磁盘，不读取 OS 账号表/6.1。OS `存储网IP` 参与主机拨测，`外接存储IP（如有使用需填写）` 不作为该主机地址。BM/S 可选 K8S 表以 Service 的 EndpointSlice 就绪端点作为容器检查。接口清单仅接受 HTTP/HTTPS URL，默认命令使用 GET；非 GET 方法附 `HTTP_METHOD_NOT_TESTED`。中间件端口与进程分开；Nginx、Keepalived、Tomcat、Hadoop 明确角色、Apache HTTP Server/httpd、Codis 明确角色、ZooKeeper 服务端角色、Storm 明确 Nimbus/Supervisor 角色有静态映射，未知产品或角色返回待填进程标识。材料中的启动/停止命令、密码和脚本不会用于命令。
- 输出契约：存活/状态/进程/K8S 输出 `OK` 或 `ERROR`；TCP/HTTP 耗时为毫秒；磁盘大小为 bytes，使用率为 percent；失败输出 `ERROR` 并非零退出。命令执行位置为 `remote`、`local` 或 `kubeconfig`，依赖在每个 Shell 命令中列出。
- 当前 `generator_version=monitor-commands-v3`，在 v2 单行 Bash/PowerShell 命令及既有字段基础上增加“日志更新检测”；六个类别、路由及参数不变。item 包含 `ip_list`、`monitor_service_name`、`alarm_level`、`check_interval_seconds`、`expected_business_impact`；Shell 对象包含 `execution_label`。`local` 显示“适用于本机”（检查执行主机自身），`remote` 显示“适用于所有机器”（其他机器检查我方目标），`kubeconfig` 显示“适用于所有机器（需配置集群访问权限）”。
- `ip_list` 为目标 IP 字符串数组，通常一个元素；未知绑定或域名目标为空，不做 DNS 查询或跨表关联。接口 URL 的 IP 字面量可进入列表，域名仍保留在 `target.url`。`monitor_service_name` 按目标及检查类型生成，通常等于 title，不保证唯一。检测命令直接使用 `commands.bash.command` / `commands.powershell.command`。
- 告警参考配置：`icmp_alive`、`tcp_connect_status`、`process_exists`、`http_status`、`k8s_service_ready` 为 `alarm_level=5`、`check_interval_seconds=120`；TCP/HTTP 耗时、三种磁盘数值项以及日志更新检测为 `alarm_level=4`、`check_interval_seconds=300`。日志项虽输出状态，也按异常预警使用 4 级/5 分钟。`expected_business_impact` 按类型生成中文说明，不调用 AI，不代表已经发生故障；数值告警阈值仍由监控平台配置。
- Bash 普通进程命令依赖 `pgrep`，Java 类名检查依赖 ps/awk；完整依赖见响应。PowerShell 请由独立 `powershell.exe -NoProfile -Command` 进程执行，失败的 `exit 1` 会终止该进程；调用块不能隔离交互会话。磁盘使用率继续为 `(total - available) / total * 100`，不是 GNU df 的显示百分比。

响应示例（命令文字缩短仅为文档展示；实际返回完整 Bash/PowerShell 命令）：

```json
{
  "system_id": 5,
  "review_run_id": 14,
  "run_no": 3,
  "generator_version": "monitor-commands-v3",
  "workbook_states": {
    "assets": {"status": "ready", "source_run_id": 14, "error": null},
    "interfaces": {"status": "ready", "source_run_id": 14, "error": null}
  },
  "categories": [
    {"key": "host", "name": "主机", "items": []},
    {"key": "disk", "name": "磁盘", "items": []},
    {"key": "database", "name": "数据库", "items": []},
    {"key": "middleware_business", "name": "中间件/业务", "items": []},
    {"key": "interface", "name": "接口", "items": [
      {
        "item_id": "interface:interfaces:0:2:http_status:1:6:7",
        "title": "查询订单 HTTP 状态",
        "monitor_service_name": "查询订单 HTTP 状态",
        "ip_list": [],
        "alarm_level": 5,
        "check_interval_seconds": 120,
        "expected_business_impact": "接口不可达或返回非预期状态时，相关调用和系统集成可能失败；本项仅检查 GET 可达性。",
        "check_type": "http_status",
        "target": {"url": "https://api.example.com/orders"},
        "readiness": "ready",
        "missing_parameters": [],
        "warnings": [],
        "source": {
          "workbook": "interfaces", "sheet_index": 0,
          "fields": [
            {"name": "接口名称", "column_index": 1},
            {"name": "URL/地址", "column_index": 6},
            {"name": "请求方法", "column_index": 7}
          ],
          "source_run_id": 14, "extraction_status": "ready",
          "sheet": "接口信息", "row_number": 2
        },
        "commands": {
          "bash": {
            "execution": "remote", "execution_label": "适用于所有机器", "readiness": "ready", "missing_parameters": [],
            "command": "<完整 Bash 命令>", "dependencies": ["bash", "curl"],
            "output": {"type": "status", "success": "OK", "failure": "ERROR"}
          },
          "powershell": {
            "execution": "remote", "execution_label": "适用于所有机器", "readiness": "ready", "missing_parameters": [],
            "command": "<完整 PowerShell 命令>", "dependencies": ["PowerShell", ".NET HttpWebRequest"],
            "output": {"type": "status", "success": "OK", "failure": "ERROR"}
          }
        }
      }
    ]},
    {"key": "container", "name": "容器", "items": []}
  ]
}
```

- `missing_parameters[].reason` 为 `missing`、`invalid`、`ambiguous`、`platform_mismatch` 或 `unsupported_mapping`；`host_binding` placeholder 为 null。每个 item 的 Shell 命令可有不同 readiness，例如 Linux 挂载点只使 Bash 磁盘命令 ready，PowerShell 保持 template。
- `check_type` 为 `icmp_alive`、`tcp_connect_status`、`tcp_connect_latency_ms`、`process_exists`、`disk_total_bytes`、`disk_free_bytes`、`disk_used_percent`、`http_status`、`http_latency_ms`、`k8s_service_ready`、`log_recently_updated`。`source.sheet_index/fields[].column_index` 为返回快照内零基下标，`row_number` 为原始 Excel 一基行号。
- Bash 面向 Linux Bash 4+，PowerShell 面向 Windows PowerShell 5.1+；HTTP 不跟随重定向、不跳过 TLS 校验，非 2xx 时状态和耗时均失败。磁盘采集实际路径所在文件系统，不返回清单填写的容量，不自动互译 Linux/Windows 路径；`主机名/主机组` 需人工绑定唯一执行主机。K8S 始终需要填写 `context`，不使用当前默认 context，禁用服务不生成项；启用状态未知附 `SERVICE_ENABLEMENT_UNKNOWN` 警告。
- 监控项不持久化，升级生成器后同一历史轮次可能返回新版命令；需要保留原命令的调用方应自行存档。升级只需部署新的后端代码并重启，无新依赖、数据库迁移或历史摘要重新生成要求。
- 调用示例：`curl "http://localhost:8000/api/systems/5/monitor-commands?run_id=14"`。完整字段映射与数据来源限制见 [提取数据对接指南](workbook-extraction-integration.md)。

##### 日志更新检测（v3）

- 每条可用的 `assets/中间件清单` 数据行新增一项 `check_type=log_recently_updated`，归入 `middleware_business`，标题如“Nginx 日志更新检测”。原 TCP 和进程项不变；不从其他材料、启停命令或 AI 推测日志位置。没有中间件行时不凭空生成日志项。
- 日志字段支持 `日志路径`、`日志文件路径`、`日志文件`。仅自动填入绝对路径，文件名须以 `.log/.out/.err/.txt` 结尾，可带数字/日期后缀，如 `app.log.1`、`app.log.2026-10-23`。此处只是保守的文本识别，不检查目标文件是否实际存在。目录、通配符、相对路径、不确定的值以及不支持的文件名保留 `__FILL_LOG_FILE__`，由用户填写真实文件。不要自动给目录附加 `app.log` 等文件名。
- 日志停止更新阈值始终保留 `__FILL_MAX_IDLE_MINUTES__`，需要人工填写 1～999999999 的整数分钟，不设隐含默认值。此参数与 `check_interval_seconds=300` 不同：前者为允许未更新的时长，后者是监控平台的建议检测周期。由于阈值待填，该项初始 `readiness=template`。
- `target` 保留明确的 `host/log_path`；每种 Shell 的 `missing_parameters` 包含 `max_idle_minutes`，缺少文件时另含 `log_path`，无法确定执行主机时另含 `host_binding`。Linux 路径仅填 Bash，Windows 盘符路径仅填 PowerShell，不互译，另一 Shell 附 `platform_mismatch` 并保留文件占位符。占位符仍由外部使用者补齐，不新增执行或修改参数接口。
- 双 Shell 均为 `execution=local`、`execution_label=适用于本机`；输出 `OK/ERROR`，`ERROR` 时退出码为 1。实际文件修改时间距现在不超过阈值（含等于）返回 `OK`；超过阈值、未来修改时间、无效阈值、文件不存在、目录、无读取权限或读取元数据失败均返回 `ERROR`。Bash 使用 GNU `stat/date`；PowerShell 读取 `LastWriteTimeUtc` 并尝试以共享只读方式打开文件以检查可读性，不扫描正文、不写文件。
- 警告 `LOG_ACTIVITY_NOT_HEALTH` 提醒调用方：日志不更新不等于应用卡死，更新也不证明服务健康；低频业务、日志切割和时钟偏差可能误报。应选择持续写入的实际日志文件，结合原有端口及 HTTP 检查使用，不能展示为“已确认应用夯住”。本功能不读取日志内容、匹配 ERROR 关键字或自动重启应用。
- 同轮 `.xlsx` 导出自动包含新项，仍为六类、固定九列、四边细边框及 24 磅行高。原始历史快照不变，升级后读取历史轮次也会生成新项，无需重审、重新提取或数据库迁移。

#### `GET /api/systems/{system_id}/monitor-commands.xlsx?run_id={run_id}`

- 用途：下载供审核人员阅读的监控命令 Excel，不是平台导入文件。数据与同轮 `/monitor-commands` 一致，一项一行，同时包含 Bash、PowerShell 两列；不执行命令。
- 文件包含“导出概览”和主机、磁盘、数据库、中间件业务、接口、容器六个 Sheet，空类别保留表头。概览只显示系统名称，不输出轮次、来源、提取状态等辅助信息。
- 分类表固定九列：IP列表、监控服务名称、适用范围、检测命令（Bash）、检测命令（PowerShell）、检测间隔（分钟）、告警级别、预计业务影响、目标。
- 间隔在 JSON 中是秒，在 Excel 中是分钟（2/5）；告警级别为数值 5/4。IP 未知留空，目标列保留 DNS/URL/路径等；参数状态、待填参数与警告、继承和 stale 来源信息仍通过 JSON 接口读取。

#### `GET /api/systems/{system_id}/extractions.xlsx?run_id={run_id}`

- 用途：下载指定轮次的材料提取快照。包含“导出概览”以及每个已有来源工作簿/Sheet 的数据页；不重新解析 ZIP、不触发 AI，不改变原 JSON 或历史数据。
- 每个数据 Sheet 仅包含快照原表头和原值，不追加轮次、来源、状态、行号等辅助列；保留列顺序、重复/空表头、原行顺序和重复记录。示例/说明行按提取快照保留，账号密码已脱敏，不从原文件恢复。
- Sheet 名使用工作簿简称和原 Sheet 名，处理非法字符、31字符上限及重名；概览只包含系统名称及已生成的系统资产概述（保留段落），不输出来源、状态、变化和映射。系统信息不输出原始 Sheet，不等待摘要生成。没有任何可用内容时概览显示暂无提取内容；未提交 K8S 不创建该表。
- 数字、布尔值、空值及字符串按快照类型保存；公式对象保存为 JSON 文本。以 `= + - @` 开头的字符串强制文本，不执行公式；禁止字符会移除，其他空白保留。

两种下载共同契约：所有表格单元格具有四边细边框，表头和数据行统一固定行高24磅，内容自动换行但不按内容撑高；长内容完整保留，可选中单元格查看。`run_id` 可选且为正整数，省略读取最新轮次；成功 `200`，MIME 为 `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`，`Content-Disposition` 提供当前系统显示名、轮次和导出类型的 UTF-8 文件名及 ASCII 回退，`Cache-Control: private, no-store`，`X-Content-Type-Options: nosniff`。系统不存在为 `404 SYSTEM_NOT_FOUND`，轮次不存在/不属于系统/尚无轮次为 `404 REVIEW_RUN_NOT_FOUND`，参数错误为 `422`。超过 Excel 单表 1,048,576行、16,384列或单元格 32,767字符时返回 `422 XLSX_EXPORT_LIMIT_EXCEEDED`，不静默截断。错误正文为 JSON；下载调用方应解析 blob 中的 JSON 错误。

```bash
curl -OJ "http://localhost:8000/api/systems/5/monitor-commands.xlsx?run_id=14"
curl -OJ "http://localhost:8000/api/systems/5/extractions.xlsx?run_id=14"
```

#### `POST /api/systems/{system_id}/runs/{run_id}/extractions/assets-summary/retry`

- 无请求体，仅重新生成该轮已保存的资产摘要；不重解析文件、不重跑审核、不修改表格快照。
- 成功 `202` 返回 `{"status":"pending","system_id":12,"review_run_id":45}`。已在排队或生成时幂等返回当前摘要状态。
- `404 REVIEW_RUN_NOT_FOUND` 表示审核轮次不属于该系统；`409 ASSET_EXTRACTION_UNAVAILABLE` 表示无可用资产快照/摘要输入；`503 EXTRACTION_SUMMARY_WORKER_UNAVAILABLE` 表示摘要后台服务不可用。

对接顺序：审核任务到达 `succeeded` 后用返回的 `system_id`、`review_run_id` 调用 GET；后续查看历史轮次时传对应 `run_id`。摘要 pending/generating 时轮询 GET，failed 时显示错误并可调用重试接口。读取结构化数据无需等待摘要。外部应用获取主机、程序、端口和路径的字段映射、状态处理、访问方式及 Python 示例见 [提取数据对接指南](workbook-extraction-integration.md)。

当前接口返回工作簿快照，不提供统一的 `hosts`、`programs` 实体数组。提取顶层返回 `domain/system_type/review_domain`，名称需结合系统对象；B/M/S 程序信息来自 `assets.sheets` 的“中间件清单”，OS 设备工作簿没有独立程序清单。普通表保留示例和重复行，提取成功不代表每行均为审核合格的真实资产。外部访问控制结合部署环境配置。

## 交维进度里程碑

审核提交、审核结果和 AI 进度说明在时间线上分开展示。成功的上传任务与其审核轮次合并成一条事件；人工确认通过等没有上传任务的审核轮次独立展示；尚无审核轮次的排队、处理中或失败任务按任务事件展示。审核失败与任务处理失败是不同状态。

审核轮次持久化后，后台使用现有 AI 配置异步生成并保存中文进度说明，不阻塞审核队列。AI 生成失败不会影响审核结果；失败的摘要可重试。历史审核轮次会由后台幂等补生成，读取已有报告，不重新审核原始材料。

进度说明采用 `milestone-progress-v3`：固定四个段落，依次为“当前材料：”“已通过项：”“未通过项：”“整改要求：”，段间以两个换行符分隔。审核结果按检查目录分组，每个编号目录独占一行，例如 `已通过项：\n1. 统一服务台：……\n2. 监控服务：……`；段首与第一项、相邻编号项之间使用单个换行符，不插入空行。前端保留正文中的换行即可，字段和调用方式不变。通过、未通过和整改要求尽量逐项对应。每个未通过检查项必须同时出现在未通过项和整改要求段中；无未通过项或缺少检查项明细时明确说明，人工确认通过与材料审核结果分别说明，复审依据合并报告生成。

文案风格调整（2026-10-17）：正文使用项目负责人日常同步进度的语气，以短句直接说明情况，避免公文套话、翻译腔和重复开场白，不刻意加入语病。通过项、未通过项和整改要求均按检查目录逐行编号，整篇尽量控制在 800 字内。四段结构、未通过项覆盖校验、预警与强制整改的区分不变，接口字段不变。版本升级后后台会将旧版说明分批排队重生成，不重新审核原材料；升级不重新发送已发送的审核通知邮件。手动重试若保留了发送通知的请求，生成成功后仍可能发送通知。

升级后启动服务，后台每批最多将 100 条旧版本说明加入重新生成队列，也为没有说明的历史轮次补生成。加入队列时立即清空旧正文、模型和生成时间，避免将旧版内容误认为当前版；新说明成功后写入新内容，生成中或失败时正文为空。正在执行且租约有效的任务先完成再升级。每条记录针对本版本只自动升级一次，失败不会因重启反复重置；普通 AI 失败最多尝试三次，AI 未配置时直接失败，可通过原重试接口恢复。手动重试同样清空之前的正文后重新生成。升级仅生成进度文字，不修改审核结论或发送审核通知。

### `GET /api/milestones`

- 用途：查询全局交维进度时间线，供前端汇总不同系统当前进度。
- 查询参数：`limit`（默认 50，范围 1–100）、`offset`（默认 0，非负）；可选 `processing_status=queued|running|succeeded|failed`、`status=passed|failed`（审核结论）、`summary_status=pending|generating|ready|failed`。三类状态独立过滤，不可互换。
- 排序：`event_at` 倒序；`total` 为符合筛选条件的事件数。
- 成功：`200`，返回 `{"items":[MilestoneEvent],"total":1,"limit":50,"offset":0}`。

### `GET /api/systems/{system_id}/milestones`

- 用途：查询指定系统的当前进度和审核/提交时间线。
- 查询参数：与 `GET /api/milestones` 相同。
- 成功：`200`，返回 `{"current":MilestoneEvent|null,"items":[MilestoneEvent],"total":1,"limit":50,"offset":0}`。`current` 为该系统时间上最新的一条事件，不受列表过滤与 offset 影响；系统没有事件时为 null。
- `404` 系统不存在。

### `POST /api/review-runs/{run_id}/milestone-summary/retry`

- 用途：重试指定审核轮次的 AI 进度说明；无请求体。
- 仅 `summary_status=failed` 时重试并返回 `202 {"review_run_id":42,"summary_status":"pending"}`。没有摘要行时会幂等创建待处理记录，也返回 `202`。
- `404` 审核记录不存在；`409` 摘要仍在 `pending`/`generating` 或已经 `ready`；`503` 里程碑后台服务不可用。
- 重试只影响进度说明，不会重跑审核、修改审核结论或重置任务状态。

### MilestoneEvent

```json
{
  "event_id": "run:42",
  "system": {"id": 7, "name": "订单系统", "system_name": "订单系统", "domain": "B", "review_domain": "B", "system_type": "应用系统"},
  "task_id": 91,
  "review_run_id": 42,
  "run_no": 3,
  "event_at": "2026-10-11T09:00:00Z",
  "source_file_name": "材料.zip",
  "processing_status": "succeeded",
  "review_status": "failed",
  "summary_status": "ready",
  "summary_text": "当前材料：本次提交材料.zip，完成本轮审核。\n\n已通过项：系统架构材料完整，检查通过。\n\n未通过项：接口清单未通过，缺少调用方信息。\n\n整改要求：请补充接口清单的调用方信息后重新提交。",
  "passed_items": [{"item_name": "系统架构", "reason": "材料完整", "missing_fields": [], "suggestions": []}],
  "failed_items": [{"item_name": "接口清单", "review_status": "failed", "reason": "关键信息缺失", "missing_fields": ["调用方"], "critical_missing_fields": ["调用方"], "optional_missing_fields": [], "critical_semantic_findings": [], "suggestions": ["补充接口调用方"]}],
  "error": null
}
```

- `event_id` 为 `run:{run_id}` 或 `task:{task_id}`。全新材料在识别系统前处理失败时，`system` 可为 null；否则包含 `id`、`name`（别名优先的展示名）、`system_name` 和当前 `domain/review_domain/system_type`。事件顶层分类字段对应当次轮次或任务，历史事件的分类可能不同于系统当前分类。
- `task_id` 对人工确认轮次为 null；人工确认轮次仍有 `review_run_id` 和 `run_no`。
- `processing_status` 是任务处理状态；无上传任务但已有审核轮次时为 `succeeded`。
- `review_status` 是审核轮次结论；无审核轮次时为 null。人工确认通过轮次为 `passed`，AI 说明必须区分人工确认与自动审核。
- `summary_status` 是本轮 AI 说明生成状态；无审核轮次时为 null。`summary_text` 是当前版本正文，首次生成或重新生成排队、生成中、失败时为 null，仅新说明生成成功后有值。`pending`/`generating` 时继续轮询，`failed` 时显示错误及重试操作。前端保留正文换行（例如 CSS `white-space: pre-wrap`）。
- `passed_items`、`failed_items`、`warning_items` 是审核报告中的确定性结构化事实。预警属于规则结论通过的项，不构成独立轮次状态。说明待生成或失败时仍返回，确保通过、预警与未通过项均可见。
- 每个进度项包含 `review_status`、`reason`、`missing_fields`、`critical_missing_fields`、`optional_missing_fields`、`critical_semantic_findings`、`suggestions`；列表字段无数据时为空数组。旧审核报告按已有 `pass` 字段兼容分类。
- 报告前任务失败没有审核结论：`review_run_id`、`run_no`、`review_status`、`summary_status` 为 null，检查项数组为空；`error` 为 `{"code":"REVIEW_SOURCE_FILE_MISSING","message":"审核材料文件不存在或无法读取。"}` 等任务错误。
- `error` 为摘要生成失败时的安全错误码及简短说明，或任务失败原因；成功时为 null。不会返回 AI 请求密钥、prompt 或原始材料内容。
- AI 仅接收隐私处理后的系统/材料名称、检查项名称、结论、原因、缺失字段和整改建议，不发送证据原文、字段值或 ZIP 内容。结构化检查项为权威审核事实，AI 说明不改变结论。

### `GET /api/review-runs/{run_id}`

返回 `{"run":Run,"report":Report,"items":[ReviewItem]}`；`404` 审核记录不存在。`report.check_results[].review_item_id` 与 `items[].id` 是证据接口的 `item_id`，不是数组下标。

信息提取功能已移除，Report 不再包含 `extracted_information`，不提供主机、接口、账号或程序列表。历史报告接口同样省略该字段，数据库中的原始历史数据保持不变。

### `GET /api/review-runs/{run_id}/raw`

返回 `{"run_id":1,"review_type":"recheck","raw_report":Report,"merged_report":Report}`；`404` 记录不存在。复审 raw_report 仅本轮，merged_report 合并历史；仍遵守服务端敏感信息清理。

### `GET /api/review-runs/{run_id}/items/{item_id}/materials`

登录后按检查项目录列出有效材料。响应含 `run_id`、`run_no`、`item_id`、`item_name`、`can_compare` 和 `materials`。只读取 ZIP 目录，沿同系统同域的实际基准链追溯，按检查项目录内相对路径合并。改名或移动视作不同文件。缺档、基准链中断或归属冲突返回 409，不猜测旧版本。

| 行内字段 | 含义 |
|---|---|
| `id`、`path`、`source_file_name` | 服务端材料标识、来源包内相对路径、文件名。请求只接受标识 |
| `evidence_run_id`、`evidence_run_no`、`inherited` | 实际来源记录、系统轮号、是否沿用 |
| `referenced` | 本检查项是否引用该成员。短路径有多处匹配时为 `null` |
| `parse_status` | 来源报告的 `error` 或 `warning`，无记录为 `unknown`，另有 `restricted` 和 `unsupported` |
| `status`、`markdown_status`、`can_compare` | 分别由 `ready`、`available`、`true` 表示可预览、可读正文、有可比前版 |

在该路径追加 `/{material_id}/preview.pdf`、`/{material_id}/markdown` 或 `/{material_id}/comparison`，均用 GET。返回结构沿用下方证据接口，正文和对比响应以 `evidence_id` 回传材料标识。材料 PDF 无原句标记，返回 `ready` 与空匹配。仅本轮替换且两版均可阅读的文件支持对比。每次请求重新核验来源，伪造或过时标识返回 404。账号口令文件不通过这些材料接口交付。正文关闭时 Markdown 与对比返回 404。

### `GET /api/review-runs/{run_id}/items/{item_id}/evidence`

返回 `{"run_id":101,"run_no":3,"item_id":10,"item_name":"资产配置管理","evidences":[{"id":"服务端生成的证据标识","field_name":"主机信息","value":"app01","source_file_name":"资产清单.xlsx","evidence":"主机名 app01","evidence_run_id":77,"evidence_run_no":2,"status":"ready"}]}`。

顶层 `run_no` 是检查项在该系统的审核轮次，`evidence_run_no` 是核实后的来源轮次。无法确认来源时，`evidence_run_id` 与 `evidence_run_no` 均为 `null`。来源已确认但档案缺失时仍保留编号。预览请求沿用检查项的 `run_id`、`item_id` 和原样返回的证据标识。状态也可能是 `unsupported_format` 等。轮次或检查项不存在时返回 `404`，错误码为 `run_missing` 或 `item_missing`。

### `GET /api/review-runs/{run_id}/items/{item_id}/evidence/{evidence_id}/preview.pdf`

成功响应类型为 `application/pdf`。`X-Evidence-Preview-Status` 提供预览状态（`ready`、`evidence_not_found`、`scanned_pdf_unsupported` 三种均返回可读 PDF），`X-Evidence-Matches` 为逗号分隔的 `page:x:y` 匹配位置，页码从 1 开始。未命中或扫描件仍返回可读 PDF 与空匹配，不应仅凭 200 假定高亮成功。客户端中途断开时平台取消预览并回收工作进程。

来源成员按保存路径定位：证据带可信整包相对路径时只选 ZIP 内该精确成员；历史报告仅有短路径或基本名时，先按成员基本名收集候选，短路径只保留完整成员路径尾部（含目录部分，大小写不敏感）一致的候选，再用保存原句唯一消歧。候选多于一个时仅当恰好一个候选命中保存原句才返回高亮 PDF，零命中或多命中返回 `409 source_ambiguous`；唯一候选未命中仍返回可读 PDF 与 `evidence_not_found`。

预览错误保留 `{"detail":{"code","message"}}` 结构，排查用请求标识有两个且含义不同：平台请求标识看响应头 `x-request-id`，文档服务请求标识看 `detail.request_id`（32 位小写十六进制，上游提供可信标识时可附带，包括文件级错误）。二者同时存在时前端可分别展示。

| HTTP | code |
| --- | --- |
| `404` | 证据、检查项或轮次不存在 |
| `409` | `archive_missing`、`source_missing`、`source_ambiguous`（多个同名候选无法唯一对应）、`unsupported_format`（含旧版 Office，提示另存为 `.docx`/`.xlsx`）、`conversion_failed`、`evidence_missing`、`processing_timeout`（源文件处理超时，需调整文件或处理时限后再试） |
| `502` | `preview_worker_failed`（预览工作进程失败）、`service_response_invalid`（文档服务响应不符合契约） |
| `503` | `service_unavailable`（文档服务暂不可用，恢复后可重试）、`service_configuration_error`（检查服务地址与 Token） |

平台 401/403 继续走登录处理；平台 429 `HEAVY_REQUEST_BUSY` 沿 `Retry-After` 提示。Office 原件经独立文档服务统一生成 `preview_pdf`，原 PDF 仍由平台读取原件标注；旧版 `.doc`/`.xls` 无法重新生成预览，提示另存为新格式。

### `GET /api/review-runs/{run_id}/items/{item_id}/evidence/{evidence_id}/markdown`

使用检查项所属记录和列表中的证据 ID。要求已完成改密的登录会话。服务端按实际基准链核验来源，仅读取唯一对应的 ZIP 成员。列表的 `markdown_status=available` 表示可以尝试，与 PDF 的 `status` 独立。关闭 `EVIDENCE_MARKDOWN_ENABLED` 后列表省略该字段。

成功返回 `200` JSON，含 `run_id`、`item_id`、`evidence_id`、`evidence_run_id`、`evidence_run_no`、`file_name`、`format`、`markdown`、`warnings` 和文档服务 `request_id`。响应带 `Cache-Control: no-store`。只在点击阅读时调用一次解析服务，客户端从同一响应下载。UTF-8 正文上限 2 MiB。

- `401/403` 会话失效或受限。`404` 功能关闭或记录不存在。
- `409` 包括 `sensitive_source`、档案或来源缺失、歧义、格式不支持、`markdown_empty`、`markdown_too_large`、`document_limit_exceeded`、`processing_timeout` 和 `document_unreadable`。
- `429` 平台或服务忙，按 `Retry-After` 手动重试。`502/503` 表示工作进程、响应、服务配置或可用性异常。读取失败不写入审核报告。

### `GET /api/review-runs/{run_id}/items/{item_id}/evidence/{evidence_id}/comparison`

复审证据列表顶层有 `can_compare: true` 且行内 `markdown_status=available` 时可尝试。采用正文相同的身份、超时、取消及来源限制。禁止指定档案路径。返回原请求三元组、原句来源 ID 与轮次、复审基准 `base_run_no`、基准材料实际来源 `previous_run_no` 和本轮 `current_run_no`。

`status` 为 `inherited`（本轮未交同路径文件）、`identical`（同字节）、`no_baseline`（基准无对应文件）时无正文。字节不同才提交两次串行解析，`same_text` 和 `changed` 均返回 `before`、`after` 两份阅读结果。变化时 `lines` 每行为 [基准行号, 本轮行号, 文本]，行号为空表示该侧没有此行。`limited` 标记省略，`coarse` 表示整段对照。两次解析共用同一预算，任一侧失败均不交付部分正文。缺档或来源冲突返回 409，繁忙返回 429。对比不写回审核结果。

### `GET /api/review-runs/{run_id}/report.pdf` / `GET /api/review-runs/{run_id}/report.xlsx`

返回审核报告 PDF (`application/pdf`) 或 XLSX (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`)，`Content-Disposition:attachment`、`Cache-Control:no-store`。建议使用服务端文件名。`404` 记录不存在、`501` 缺少导出依赖、`500` 导出超限或其他导出失败，错误 detail 为字符串。现有导出聚焦审核与整改，不导出实体列表；本次没有修改该行为。

### `POST /api/systems/{system_id}/force-pass`

查询参数 `review_domain=B|M|S|S-OS` 指定人工确认的材料域；仅追加该域轮次、保留其他域结论，不支持 `all` 批量确认。新调用方必须明确选择域；不传仅兼容全局最近单轮。响应 `run` 同时包含全局 `run_no` 与域内 `domain_run_no`。

无需请求体。成功 `200 {"system":System,"run":{"id":2,"system_id":1,"run_no":2,"review_type":"force_pass","status":"passed","result_message":"人工确认通过","domain":"S","review_domain":"S-OS","system_type":"OS纳管"},"report":Report,"message":"已人工确认通过。"}`。精简 run 及报告使用被确认轮次的业务域、审核类别和类型。报告整理、JSON 编码和台账继承准备在写锁外完成；保存时锁内再次校验最新轮次和活动上传/任务，避免并发确认生成重复轮次或覆盖新提交。`400` 当前状态不允许、`404` 系统不存在、`409` 存在活动审核/上传或最新轮次已改变、`429 HEAVY_REQUEST_BUSY` 处理槽繁忙、`500` 持久化错误。进度说明进入 ready 或 failed 终态后，后台发送本轮审核通知；邮件和 PDF 含进度段落，发送状态不在此响应中返回。

## 运行设置接口

设置页使用 `GET /api/settings`、`PATCH /api/settings/groups/{group}`、`POST /api/settings/reload-env`、`POST /api/settings/groups/{group}/test` 和 `GET /api/settings/history`。字段版本、内网访问规则、配置恢复及部署说明见[运行设置接口与部署](runtime-settings.md)。`document_tools` 分组现名为「通用文档解析服务」，其服务地址与 Token 字段、配对校验和服务探针契约见下文。

设置响应在顶层返回 `deployment_mode`：`compose`（项目 `compose.yaml` 后端固定注入）、`container`（backend Dockerfile 预置，或存在 `/.dockerenv`、`/run/.containerenv` 兕底识别）或 `native`，识别只看后端进程启动快照，不从网页 `.env` 或请求推断。容器模式下仅 `deployment` 组锁定：进程注入字段返回 `read_only:true`、`managed_by:"environment"`（注入的池参数同样锁定）；`FRONTEND_HOST`、`FRONTEND_PORT`、`VITE_API_PROXY_TARGET`、`PROXY_READ_TIMEOUT` 返回 `managed_by:"frontend"` 且 `value:null`；`ENTITY_INFORMATION_ENABLED` 返回 `managed_by:"build"`，值为后端镜像内 `settings-build.json` 的严格布尔或 `null` 未知。锁定字段保留 `source`、`pending=false`，无 `next_*`/`file_*`，`DATABASE_URL` 只有 `secret_configured`。PATCH 提交被管理字段（`set`、`restore_file` 或混合批次）及对应草稿测试整体返回 `422`，`detail.fields` 为逐字段维护提示；未注入的池与超时字段照常保存，版本语义不变。原生部署响应无锁定字段，保留备用值语义。行为口径与部署侧操作见[运行设置接口与部署](runtime-settings.md)与[网页部署参数在容器中何时生效](../deploy/operations.md#网页部署参数在容器中何时生效)。

### 通用文档解析服务字段与测试

通过 [Compose 初始化](../deploy/README.md) 新装时，若进程和后端配置文件都未指定地址或 Token，平台将内部地址 `http://document-service:8000` 和专用凭证作为一对默认值，接口显示 `source="file"`。网页仍可修改这两个字段，成对恢复后重新使用默认值。内部变量 `DOCUMENT_SERVICE_DEFAULT_TOKEN` 不属于网页字段，不能通过设置接口读取或修改。

`document_tools` 分组只提供 `DOCUMENT_SERVICE_URL`（服务接口地址）和 `DOCUMENT_SERVICE_TOKEN`（访问 Token，秘密字段）两个字段；本机工具字段与 `SETTINGS_TOOL_ROOTS` 已随 2026-12-12 切换删除。网页保存与草稿测试均支持内网 HTTP 和 HTTPS，无需在 `.env` 预设服务地址。`GET /api/settings` 中 Token 仅以 `secret_configured`、`next_secret_configured`、`file_secret_configured` 表示配置状态，地址返回经过校验的基址；Token 明文不出现在任何设置响应、历史记录或日志中，历史仅记录字段名。

- 保存（`PATCH /api/settings/groups/document_tools`）：地址与 Token 按规范化基址成对校验。同一基址可以单独轮换 Token。仅切换 HTTP 和 HTTPS 且规范化主机、实际端口和路径都不变时，草稿测试与保存可省略 Token，后端沿用有效的网页凭证，保存时更新加密绑定。部署凭证不适用该规则。更换目标须提交与当前值不同的新 Token。对基址使用 `restore_file` 会同时移除两个字段的网页覆盖，使用配套的部署配置，仅恢复 Token 时也校验其绑定基址等于当前基址。进程环境提供的字段只读，网页提交改写返回 `422` 及具体字段。仅由进程提供基址时，管理员可为该地址设置或轮换网页 Token。`.env` 文件层凭证仅在其绑定基址等于生效基址时可用。错配、格式无效为 `422`，版本过期为 `409`。保存只校验配置，连通验证由测试触发。
- 测试（`POST /api/settings/groups/document_tools/test`）：文档服务探针需携带 `"probe":"document_service"`。`{"mode":"saved"}` 读取当前有效配置，`changes` 可为空；`{"mode":"draft"}` 需携带同样的 `group_version`、`effective_version`、`file_version` 和只含这两个字段操作的 `changes`，探针在同一快照上校验版本并模拟保存，拒绝过期草稿。流程为先查 `GET /health/ready`，再用合成 DOCX 验证 Token 与解析契约，结果以 `200` 返回 `{"status":...,"message":...,"code":...?,"request_id":...?}`；`status` 取 `ok`、`not_configured`、`invalid_config`、`unreachable`、`timeout`、`auth_failed`、`unavailable`、`busy`、`protocol_error`。上游 `401` 为 `auth_failed`，平台管理员会话失效仍是平台自身的 `401`。接口仅接受 `probe="document_service"`；省略或其他取值返回 `422`，旧本机工具探针已随切换删除。草稿字段错误 `422`、版本冲突 `409`、探针限流 `429`。探针仅在内存使用候选值，不保存修改，也不发送真实材料。
- 服务与限额：审核与复审材料解析（`.docx`、`.xlsx`、`.pdf`、`.txt`，含解析子进程与懒加载）、Office 证据预览和材料阅读均经该服务完成，它是唯一链路；本机解析回退已随 2026-12-12 切换删除，两键均未配置时解析因缺配置失败（`DOCUMENT_SERVICE_NOT_CONFIGURED`），服务故障不回退本机，登录修复与历史读取不受影响。平台客户端上传限单文件 40 MiB，响应上限为解析 JSON 32 MiB、PDF 64 MiB，文件调用总时限 135 秒并受 `REVIEW_FILE_TIMEOUT - 5` 秒及调用方剩余预算约束；独立服务实例的部署限额为单文件 40 MiB、300 页。对同一规范化服务基址的请求经 `UPLOAD_DIR/.document-service-locks` 锁文件串行化，覆盖审核、预览和连接测试；锁按单次 HTTP 请求持有，等待计入调用预算。错误分类、请求 ID 与重试规则见[通用文档解析服务接入执行方案](superpowers/plans/2026-12-11-document-service-integration.md)；审核、预览各自的失败处理见[运行设置接口与部署](runtime-settings.md)。

## 负责人接口

### 可复用负责人列表

功能名称为“负责人”。为兼容已确认设计，路径仍使用 `/api/address-book/contacts`，该列表与每个系统已经保存的负责人独立。修改、停用或删除列表条目不会修改系统负责人或历史记录。现有系统负责人不自动导入列表。

| 方法与路径 | 用法 | 成功返回 |
| --- | --- | --- |
| `GET /api/address-book/contacts` | 搜索、过滤和分页 | `200 {"items":[SavedContact],"total":1,"offset":0,"limit":50}` |
| `GET /api/address-book/contacts/{contact_id}` | 获取一名负责人 | `200 SavedContact` |
| `POST /api/address-book/contacts` | 保存可复用负责人，JSON 请求体 | `201 SavedContact` |
| `PUT /api/address-book/contacts/{contact_id}` | 整条替换，JSON 请求体 | `200 SavedContact` |
| `DELETE /api/address-book/contacts/{contact_id}` | 删除列表条目 | `204`，无响应体 |

列表查询的 `q` 可选，最多 100 字符，匹配姓名、邮箱或联系电话，忽略输入两侧空白与英文大小写，`%` 和 `_` 按普通字符匹配。`enabled=true|false` 可选，省略时返回全部。`offset` 默认 0 且非负，`limit` 默认 50，范围 1–200。结果按 ID 倒序，`total` 是筛选后分页前的总数。表单选择时传 `enabled=true`。

POST 和 PUT 请求示例：

```json
{"name":"张三","email":"ops@example.com","phone":"13800000000","enabled":true}
```

`email` 必填，最多 255 字符，保存时去两侧空白并转小写，全列表唯一。`name` 和 `phone` 可选，分别最多 255 和 64 字符，省略时为空字符串。`enabled` 是通知开关，接受 JSON 布尔值，默认 true。PUT 完整替换可编辑字段，省略字段使用默认值。旧版客户端传入的 `role` 会被忽略，通讯录仍校验其他额外字段和已声明字段的类型。

SavedContact 完整返回示例（时间为 UTC ISO 8601）：

```json
{"id":1,"name":"张三","email":"ops@example.com","phone":"13800000000","enabled":true,"created_at":"2026-10-12T02:00:00Z","updated_at":"2026-10-12T02:00:00Z"}
```

错误格式：`{"detail":{"code":"CONTACT_EMAIL_EXISTS","message":"该邮箱已存在于负责人列表。"}}`。

| HTTP 状态 | 错误码或说明 |
| --- | --- |
| 400 | `CONTACT_INVALID`，请求不是有效 JSON 对象、字段类型/长度错误、邮箱无效或额外字段 |
| 404 | `CONTACT_NOT_FOUND`，该负责人 ID 不存在 |
| 409 | `CONTACT_EMAIL_EXISTS`，新增或替换后的邮箱与已有条目重复，包括大小写差异 |
| 422 | 路径或查询参数不合法，使用 FastAPI 标准 `detail` 数组 |

### 提交材料和系统内维护负责人

1. 新系统材料页以及系统负责人编辑页先调用 `GET /api/address-book/contacts?enabled=true`，需要时添加 `q` 搜索。
2. 选中后只复制 `name`、`email`、`phone` 和 `enabled` 到表单。以去空白、转小写后的邮箱去重，同邮箱已在表单时保留用户编辑的字段。
3. 手工录入并选择保存到负责人列表时，显式调用上述 POST；提交系统表单不会自动保存到可复用列表。
4. 提交新系统材料继续调用 `POST /api/review/full`，使用 multipart `file` 和 `contacts_json`（序列化后的负责人数组字符串）。文件及至少一名负责人必填；无需负责人列表 ID。
5. 点击系统内负责人时通过下述 GET 加载该系统的实际负责人；选择列表条目后，通过下述 PUT 提交完整负责人数组，避免遗漏其他负责人。列表中的修改不会自动同步到系统。

### 系统实际负责人

- `GET /api/systems/{system_id}/contacts`：`200 {"items":[Contact]}`，`404` 系统不存在。
- `PUT /api/systems/{system_id}/contacts` 接收 `{"contacts":[{"name":"张三","email":"ops@example.com","phone":"","enabled":true}]}`，整批替换，至少一名负责人，邮箱必填且不重复。成功返回 `200 {"items":[Contact]}`。`400` 表示校验失败，`404` 表示系统不存在，`500` 表示保存失败。
- Contact 示例为 `{"id":1,"name":"张三","email":"ops@example.com","phone":"","enabled":true}`。这些信息由用户录入，用于审核通知。

## 已移除的接口

当前 `main.app` 未注册 `handover_router`。交维邮件草稿、发送、确认交维、系统信息档案及通知记录路径不属于可调用接口，返回 404。后台审核通知发送保留：每轮审核、复审或人工确认的 AI 进度说明进入 ready 或 failed 终态后，通知负责人一次；失败时邮件注明进度生成失败并仍附结构化审核报告。邮件正文和 PDF 附件均包含本轮四段进度说明。系统名称使用发送时系统当前别名（如已设置），否则使用系统名，不使用审核记录里的“未知系统”占位名。历史进度摘要批量重生成不群发邮件；显式重试后再次终态时会重新通知。普通审核通知受 `NOTIFICATION_ENABLED` 控制；发送状态不通过审核 API 响应展示。前端不应展示是否发送成功。本次不恢复或新增邮件接口。

## 内部实现说明

材料分类索引是单次任务内存数据，不提供分类查询 API，也不要求前端依赖它。它仅用于章节/表格块排序和审核证据检索回退。分类失败时保留规则标签并回退全文/关键词检索，不改变审核评分和通过规则。

审核字段可包含 `source_block_id`、`source_location`。主机信息、接口资料、账号权限等仍可作为审核检查项的必需字段，但不会生成独立实体列表。

审核材料分类使用 `MATERIAL_CLASSIFICATION_ENABLED`、`MATERIAL_CLASSIFICATION_CONCURRENCY`、`MATERIAL_CLASSIFICATION_CHUNK_SIZE`、`MATERIAL_CLASSIFICATION_MAX_CHUNKS`，默认开启 AI 预览分类。原 `ENTITY_*` 配置已删除，不再生效。原材料脱敏开关已移除。

正式审核子进程整体默认时限 `REVIEW_TASK_TIMEOUT=3600` 秒，单个材料解析子进程默认 `REVIEW_FILE_TIMEOUT=300` 秒（含发往文档服务的单文件调用，其自身总时限 135 秒）。任务整体超时以 `failed` / `REVIEW_TASK_TIMEOUT` 返回；服务停止或重启后的活动任务以 `REVIEW_TASK_INTERRUPTED` 失败，需重新提交。子进程退出但未提交结果时可返回 `REVIEW_WORKER_EXITED`，启动/执行异常可返回 `REVIEW_WORKER_FAILED`。单文件解析失败/超时记入解析错误，继续处理其他文件，由审核规则决定结果。

`AI_TIMEOUT` 为 SDK 请求超时，`AI_TOTAL_TIMEOUT` 为单次请求子进程的整体响应时限，未配置时跟随 `AI_TIMEOUT`，默认 600 秒；等待 AI 槽另有同等时限，每次重试单独计时。SDK 自带重试关闭，提取/评分的 `AI_MAX_RETRIES` 默认 3 是包含格式回退在内的实际请求次数预算。审核 AI 固定最多 3 槽，后台摘要单独 1 槽；这不是整轮审核总时限。

API 和工作进程日志默认写入 `outputs/logs/review-{YYYYMMDD}-{pid}.log`（`LOG_DIR` 可配置），日期取日志初始化时的本地日期；使用 `RotatingFileHandler` 按大小轮转，单文件上限 20 MiB（20 × 1024 × 1024 字节），保留 3 个备份（`.1`～`.3`）。日志初始化时按文件修改时间清理超过 8 天的 `review-*.log*` 文件。日志记录请求标识、任务阶段/心跳、文件解析和 AI 请求耗时；正常任务轮询访问日志降噪。经静态服务代理时生成并向后端传递 `X-Request-ID`；后端正常处理路径在响应中附该标识，上传准入直接拒绝的响应不保证携带。代理连接超时 10 秒、连接池等待 5 秒，读写无固定超时；池等待超时返回 `503 PROXY_POOL_TIMEOUT`，连接失败返回 `502 PROXY_CONNECTION_FAILED`，代理错误使用 `{"code":"...","detail":"..."}`。

材料解析在文件范围复用全文和内容块；复审按需扩大解析索引；时间线通过 SQL 过滤、计数与分页后再读取本页报告事实。空任务/摘要队列先只读预检，减少轮询写锁。

隔离负载实测：42,026,878 字节 ZIP、10 个查询客户端、2 次实际上传会话内容流，同时执行文件落盘、SQLite 操作、实际解压、3 个受控解析子进程（逐文件解析含 40 MiB 媒体的 DOCX、共 7,500 个数据行的 XLSX、12 页 PDF）、XLSX 报告导出和模拟 AI 等待。677 次查询错误 0，整体查询 P95 48.28 ms；两次上传均返回 202，分别约 2.71、2.71 秒；负载测试全流程 4.95 秒。接口调用使用同进程 ASGI，不经过网络或静态服务代理，未调用真实 Office/AI；该耗时不代表真实完整审核耗时，也不保证服务器指标。结果记录在 `outputs/review-load-check.json`，场景见 `backend/tests/review_load_check.py`。

增量部署保留生产 `.env`、`data/`、`uploads/` 和 `outputs/`，仅更新代码及所需离线依赖；本次异步上传没有新增依赖。后端启动自动创建 `review_uploads` 表和索引，并给旧 SQLite 表补充可空任务进度字段、审核汇总缓存及摘要通知字段，保留历史记录。类别/名称升级还会补充 `review_domain`、上传/任务的名称快照以及 `systems.normalized_alias`，规范化已有登记名/别名并创建索引；同名查询按索引检索，不逐个加载全部系统。Windows 必须具备 pywin32 的 Office COM、Job Object、Mutex 模块，即使禁用 Office 自动化也需要 Job/Mutex；启动器和离线脚本均检查这些依赖。

## 调试接口

`POST /api/review`、`POST /api/test/pipeline` 需要 `DEBUG_REVIEW_ENDPOINTS_ENABLED=true`，关闭时返回 404；均使用 multipart `file`。`POST /api/test/raw` 当前不受该开关保护，仅用于开发，不持久化结果，生产前端不要调用。`/api/review` 返回 Report；`/api/test/raw` 返回未经过展示脱敏的原始 Report；`/api/test/pipeline` 返回 `{"test":"pipeline","summary":"已实现: 5, 待实现: 0, 错误: 0","steps":{"1_extract":{},"2_domain":{},"3_rules":{},"4_parse":{},"5_pipeline":{}}}`，步骤对象包含 `status` 和解析结果或错误 `detail`。三个接口都有 400（非 ZIP / 空文件）；其他管道错误可为 500。

## 公共响应结构

以下示例采用虚构系统与文件。时间字段允许 null；不要依赖示例 ID 或固定文件名。

### Task（完整）

```json
{"id":1,"task_type":"new_full","status":"queued","system_id":null,"system_name":null,"system_alias":null,"system_display_name":null,"base_run_id":null,"requested_system_name":"订单系统","requested_domain":"B","requested_review_domain":"B","requested_system_type":"应用系统","previous_domain":null,"previous_review_domain":null,"previous_system_type":null,"domain_changed":false,"review_domain_changed":false,"review_run_id":null,"run_no":null,"average_score":null,"warning_count":null,"review_status":null,"source_file_name":"materials.zip","source_file_size":12345,"error_code":null,"error_message":null,"created_at":"2026-10-11T00:00:00+08:00","started_at":null,"finished_at":null,"phase":null,"phase_label":null,"current_file":null,"completed_files":null,"total_files":null,"completed_items":null,"total_items":null,"last_progress_at":null,"heartbeat_at":null}
```

成功后 `status=succeeded`，`system_id/review_run_id/finished_at` 有值；失败看 `error_code/error_message`。目标材料域冻结于 `requested_review_domain`，新增域不会删除原域。`material_domain_action` 表示新增或更新，基准字段描述提交时状态。关联结果后返回 `run_no/domain_run_no/average_score/review_status`，此前为 null。任务成功不代表审核通过，应读该轮 status；系统整体读 overall_status。

任务详情与列表新增下列可空进度字段；旧任务、排队任务或尚未进入相应阶段时允许 null。关联轮次时另有 `warning_count`（预警项数），未关联时为 null。

| 字段 | 类型与用途 |
| --- | --- |
| `phase` / `phase_label` | string 或 null，阶段代码及中文名称 |
| `current_file` | string 或 null，当前材料相对路径，无服务器绝对路径 |
| `completed_files` / `total_files` | int 或 null，当前解析范围的文件计数 |
| `completed_items` / `total_items` | int 或 null，当前审核范围的检查项计数 |
| `last_progress_at` | ISO 时间或 null，最近一次进度变化时间 |
| `heartbeat_at` | ISO 时间或 null，运行进程最近心跳时间 |

当前阶段包括 `reading_archive`、`extracting`、`detecting_domain`、`parsing`、`classifying`、`reviewing`、`extracting_workbooks`、`persisting`、`cleanup`、`completed`、`failed`。计数可能随复审扩大解析范围而变化，不应作为整轮百分比；阶段不是终态判断依据，仍以 `status` 为准。进度写入约按 2 秒节流，运行心跳约每 30 秒刷新；心跳变化不代表业务进度变化，也不是剩余耗时承诺。

### System（完整）

```json
{"id":1,"system_key":"订单系统_BM","system_name":"订单系统","system_alias":null,"display_name":"订单系统","normalized_name":"订单系统","domain":"B","review_domain":"B","system_type":"应用系统","latest_run_id":1,"latest_status":"failed","latest_score":72.0,"latest_review_at":"2026-10-11T00:00:00+08:00","created_at":"2026-10-11T00:00:00+08:00","updated_at":"2026-10-11T00:00:00+08:00"}
```

系统列表额外有 `run_count:int`；别名接口返回此结构，不含 run_count。

### Run（完整）

```json
{"id":1,"system_id":1,"run_no":1,"review_type":"full","source_file_name":"materials.zip","source_file_size":12345,"status":"failed","result_message":"交维材料审核未通过，请复审","domain":"B","review_domain":"B","system_type":"应用系统","previous_domain":null,"previous_review_domain":null,"previous_system_type":null,"domain_changed":false,"review_domain_changed":false,"system_name":"订单系统","total":1,"passed":0,"failed":1,"pass_rate":0.0,"average_score":72.0,"min_score":72.0,"max_score":72.0,"coverage_rate":0.5,"target_item_names":null,"created_at":"2026-10-11T00:00:00+08:00"}
```

`review_type`: full / recheck / force_pass。`status`: passed / failed。score、coverage_rate 等字段允许 null；`pass_rate`、`coverage_rate` 是 0..1，不是百分数。轮次对象包含 `warning_count` 整数及 `review_outcome`（passed / failed）。人工确认接口的 run 是精简结构，见该接口定义。

### ReviewItem（完整）

```json
{"id":10,"run_id":1,"system_id":1,"item_name":"资产配置管理","score":72.0,"pass_threshold":80.0,"passed":false,"pass":false,"score_level":"warning","reason":"缺少部分材料","missing_fields":["账号权限"],"suggestions":["补充账号清单"],"deductions":[],"fields":{"主机信息":{"found":true,"value":"app01","source":"资产清单.xlsx","evidence":"主机名 app01","confidence":"high","time":{"value":null,"source":null,"kind":"unknown","confidence":"low","evidence":null}}},"raw_item":{},"created_at":"2026-10-11T00:00:00+08:00"}
```

`raw_item` 是该检查项的完整报告条目（随检查项结果变化，不是固定空对象）。`time` 统一包含 `value`、`source`、`kind`、`confidence`、`evidence`；未知时间通常为 `value:null`、`kind:"unknown"`、`confidence:"low"`。审核字段值是字符串或 null。

### Report 结构

Report 顶层：`system_name:str`、`domain:B|M|S`、`system_type:应用系统|OS纳管`、`review_domain:B|M|S|S-OS`、`check_results:CheckResult[]`、`rectification_items:RectificationItem[]`、`warning_items:CheckResult[]`、`coverage:dict[str,bool]`、`summary:Summary`。兼容旧未知材料时分类可能为“未知”。

Summary 字段：`total`、`passed`（通过项目数，含预警项）、`warning_count`、`failed`、`unknown`（兼容字段，固定为 0）、`pass_rate`、`review_outcome`（passed / failed）、`average_score`、`min_score`、`max_score`、`threshold`、`score_distribution`、`coverage_total`、`coverage_found`、`coverage_missing`、`coverage_rate`。

`score_distribution` 为 `{"excellent":0,"pass":0,"warning":0,"fail":0,"unknown":0}`；各值是检查项数量。

CheckResult 包含检查项 `item_name`、`pass`、`review_status`、`score`、`pass_threshold`、`score_level`、`score_detail`、`reason`、`deductions`、`missing_fields`、`critical_missing_fields`、`optional_missing_fields`、`semantic_findings`、`critical_semantic_findings`、`suggestions`、`fields`，以及实际可获取的时间元数据。`review_status` 为 `passed|warning|failed`；预警项 `pass=true`。普通项默认适用，每个确认缺失普通项扣 1 分，每检查项最多扣 10 分；只有材料或模板明确标注不适用才跳过。关键字段缺失仍直接阻断；关键语义问题还必须同时具备原文证据、`certainty=confirmed` 和明确的 `impact`，才能阻断。疑似测试地址、数字 URL 路径、待核实描述等不确定问题仅作预警，数字路径本身不代表地址无效。旧版 AI 结果没有 `certainty` 或 `impact` 时按预警兼容处理。证据来源缺失、解析失败或 AI 不可用时采用规则降级，并在规则通过时标为预警；规则不通过仍标为未通过。`optional_missing_fields` 列出普通缺项；`semantic_findings` 是有材料原文证据支持的语义不足项，每项包含 `field`、`issue`、`evidence`、`source`、`certainty`、`impact`。保存后可能有 `evidence_run_id`、`review_item_id`。RectificationItem 同样包含缺失字段、语义问题及整改建议。

检查规则按 BM/S/OS 模板分别配置关键项、普通项和语义检查标准。OS 独立检查 11 类目录，不要求 BM/S 专有材料。普通项缺失每项扣 1 分（每检查项最多 10 分），并形成预警；关键项缺失阻断通过。检查项的语义审查用于检查内容是否清楚、具体、可执行，不能仅凭关键词命中判定合格；语义问题区分普通提醒与关键阻断。AI 评分失败时采用规则降级。缺少整项材料目录会生成明确的失败检查结果，不再静默跳过。

附加字段：`review_scope=full|partial|merged`、`target_item_names:string[]`；复审另有 `recheck_scope=partial`、`raw_review_scope`、可选 `missing_target_items`。人工确认报告额外有 `force_pass`、`force_pass_base_run_id`、`force_pass_base_run_no`。历史报告允许缺少这些字段。

所有审核报告响应均不再包含 `extracted_information`。历史旧实体信息不删除；已删除的全材料实体提取接口不恢复。当前标准清单提取仅读取各域固定清单及 BM/S 可选 K8S 工作簿，不生成主机/账号实体，也不参与审核结论。审核、复审、证据、报告导出和通知发送功能保持保留。

## 通用错误与下载规则

- 参数类型、缺少 multipart 字段：`422 {"detail":[{"loc":["body","file"],"msg":"Field required","type":"missing"}]}`（校验项可能有 input 等附加属性）。
- 一般业务错误：`400/404/500 {"detail":"说明"}`；查询参数、ID 类型错误 422。
- 任务业务错误：`{"detail":{"code":"REVIEW_TASK_ALREADY_ACTIVE","message":"说明","context":{"task_id":1}}}`，实际 code 由服务端返回。
- `409` 同系统已存在排队/运行任务、活动上传或复审基准过期；`429` 队列满（`REVIEW_QUEUE_FULL`，默认 20，`Retry-After: 30`）；`413` 上传大小超限（默认 200 MiB，受 `REVIEW_MAX_UPLOAD_BYTES` 配置影响）。legacy multipart 的管理器不可用返回 `503`；新会话内容入队后管理器不可用或唤醒失败返回 `202` 和 `warning`。
- `429 UPLOAD_BUSY` / `HEAVY_REQUEST_BUSY` 为上传接收/重请求槽已满，均带 `Retry-After: 5`；调用方等待后再重试。上传请求体另允许约 1 MiB multipart 开销，正式提交仍检查 ZIP 文件本身的大小。预览、报告下载及两种清单 XLSX 下载也可能返回重请求繁忙的 JSON，下载方应先检查状态再处理 blob。
- 任务在后台失败仍通过任务查询 HTTP 200 返回，检查 `status`，不要只检查 HTTP 状态。
- 下载用二进制响应（fetch 后 blob）；先判断 HTTP 状态，错误 JSON 不能作为 PDF 保存。所有路径参数 ID 原样使用服务端返回值。
- `/docs`、`/redoc`、`/openapi.json` 是 FastAPI 自带接口说明与参数定义入口；本项目多数返回值为动态 dict，上述业务结构比自动生成的空响应 schema 更完整。

## 请求示例

以下为 Bash 风格的 curl 示例；PowerShell 可使用 `curl.exe` 并按当前终端调整 JSON 引号。替换 ID 与文件路径后使用；未声明请求体的 GET、force-pass 不需要 body。负责人 PUT、别名 PUT 和上传会话 POST 使用 `application/json`，内容 PUT 使用 `application/zip` 原始二进制；仅下方标明 legacy 的调用使用 multipart。

```bash
curl -X POST http://localhost:8000/api/review-uploads -H 'Content-Type: application/json' -d '{"task_type":"recheck","system_id":1,"base_run_id":14,"file_name":"supplement.zip","file_size":41943040}'
curl -X PUT http://localhost:8000/api/review-uploads/UPLOAD_ID/content -H 'Content-Type: application/zip' --data-binary @supplement.zip
curl http://localhost:8000/api/review-uploads/UPLOAD_ID
curl -X DELETE http://localhost:8000/api/review-uploads/UPLOAD_ID
```

上例 `base_run_id` 必须是系统 1 的最新轮次，`file_size` 替换为实际 ZIP 字节数。DELETE 仅用于取消，不能在入队成功后取消审核；`409` 时按会话中的 `review_task_id` 查询任务。其余查询/维护接口与 legacy multipart 示例：

```bash
curl http://localhost:8000/api/systems
curl -X PUT http://localhost:8000/api/systems/1/alias -H 'Content-Type: application/json' -d '{"alias":"订单生产系统"}'
curl -X PUT http://localhost:8000/api/systems/1/contacts -H 'Content-Type: application/json' -d '{"contacts":[{"name":"运维负责人","email":"ops@example.com","enabled":true}]}'
curl -F 'file=@materials.zip' http://localhost:8000/api/systems/1/review/full
curl -F 'file=@supplement.zip' http://localhost:8000/api/systems/1/recheck
curl http://localhost:8000/api/review-tasks/1
curl 'http://localhost:8000/api/review-tasks?recent=true&limit=20'
curl http://localhost:8000/api/systems/1/runs
curl http://localhost:8000/api/review-runs/1
curl http://localhost:8000/api/review-runs/1/raw
curl http://localhost:8000/api/review-runs/1/items/10/evidence
curl -f -o evidence.pdf http://localhost:8000/api/review-runs/1/items/10/evidence/EVIDENCE_ID/preview.pdf
curl -f -o report.pdf http://localhost:8000/api/review-runs/1/report.pdf
curl -f -o report.xlsx http://localhost:8000/api/review-runs/1/report.xlsx
curl -X POST 'http://localhost:8000/api/systems/1/force-pass?review_domain=B'
curl http://localhost:8000/api/systems/1/contacts
```

前端创建审核任务后先保存 `task.id`，轮询成功后读取 `task.review_run_id`，通过审核详情展示检查项、评分、证据和整改建议。信息提取页面使用独立标准清单接口，不再读取旧 `report.extracted_information`。
# 2026-10-26：域材料操作接口增量

- `POST /api/review-uploads`、`POST /api/systems/{system_id}/review/full` 增加显式 `update_domain/add_domain/switch_domain` 及切换源域/源基准参数。
- 上传、任务及轮次返回操作来源；任务/轮次提供 `domain_switch_applied`，完整审核保存前校验执行规则集合，返回 `review_scope/expected_item_count/completed_item_count`。
- 不增加独立删除/切换入口，不修改前端。契约、错误码、前端步骤及结构升级见 [域材料操作接口](review-domain-replacement-integration.md)。
