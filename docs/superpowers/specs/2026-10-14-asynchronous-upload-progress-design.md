# 异步上传进度与自动审核设计

日期：2026-10-14

状态：前后端已实现，包含后台上传进度、取消失败重试与刷新后的会话恢复提示

## 1. 背景与目标

原有投递接口使用一次 multipart 请求完成文件接收、落盘和审核任务创建，现作为 legacy 兼容接口保留。此前用户无法稳定看到 ZIP 的接收进度；在大文件上传期间，前端也容易把长时间等待误认为请求中止或服务无响应。

当前后端实现将上传接收独立成可查询的上传会话。前端接入后可创建会话并开始异步文件传输、展示进度；文件完整落盘、校验成功后，后端自动创建现有审核任务，随后沿用现有审核任务状态和审核阶段进度。

目标是：

- 支持 ZIP 上传进度展示，包括已上传字节、总字节、百分比和当前状态。
- 上传完成后自动进入审核队列，不要求用户再次点击开始审核。
- 上传失败时返回可读原因和稳定错误码，前端直接提示上传失败。
- 支持用户取消当前上传，取消只影响当前上传会话，不影响其他任务、系统历史和已完成审核。
- 服务重启、浏览器刷新或网络断开后，状态可通过接口查询，不产生半成品审核任务。
- 继续保护普通查询请求，不让上传文件直接占用审核执行线程。

## 2. 范围

### 2.1 本次包含

- 新增上传会话持久化记录和状态迁移。
- 新增创建上传会话、上传内容、查询进度、取消上传接口。
- 提供前端上传进度展示和取消操作所需的接口及调用示例，页面接入上传会话并支持收起弹窗继续上传。
- 上传完成后自动创建现有 `ReviewTask`，保留现有完整审核、重新完整审核和复审逻辑。
- 更新上传并发、文件大小、错误码和调用顺序文档。
- 增加断开连接、超过大小、磁盘写入失败、服务重启和重复完成的测试。

### 2.2 本次不包含

- 不做断点续传、分片上传、跨设备续传或秒传。
- 不引入 Redis、Celery、RabbitMQ 或 PostgreSQL。
- 不改变审核规则、AI 调用、评分、报告、信息提取或历史轮次数据结构。
- 不允许上传未完成时开始解压、解析或调用 AI。
- 不让前端自行创建 `ReviewTask` 或直接写入上传目录。

## 3. 设计原则与约束

- 继续使用现有 SQLite、单协调器和审核任务消费者；上传会话只负责安全接收文件。
- 原有三个 multipart 审核提交接口保留，作为兼容调用方的旧接口；新前端使用上传会话接口。
- 上传会话和审核任务分开建模。上传状态不能复用审核状态，避免把“文件正在传输”误显示成“审核中”。
- 临时文件始终写入 `uploads/review-tasks/.tmp`，只有完整接收、大小校验和 ZIP 基础校验成功后，才通过同目录原子改名进入正式目录。
- 所有状态变化使用短事务；文件读写、流接收和 ZIP 校验不持有数据库事务。
- `Content-Length` 用于提前拒绝明显超限请求，实际接收仍按字节计数，不能信任客户端声明。
- 不保存上传文件正文到数据库，不把文件内容写入日志；状态接口只返回文件名、大小、进度、阶段和错误信息。

## 4. 用户流程

### 4.1 正常流程

1. 用户在现有投递弹窗选择 ZIP，并填写新系统负责人。
2. 前端调用创建上传会话接口，提交审核类型、系统 ID、文件名、文件大小和负责人；复审必须提交该系统最新轮次的 `base_run_id`。
3. 后端快速校验系统、复审基准、负责人、文件扩展名、文件大小、系统活动任务和队列容量，返回 `upload_id`。
4. 前端用 `XMLHttpRequest`/Axios 上传文件内容，使用上传进度回调渲染进度条，并保留取消控制器。
5. 后端边读边写临时文件，持续更新已接收字节数和心跳；不读取整个 ZIP 到内存。
6. 内容接收完成后，后端校验实际大小、ZIP 格式和元数据安全边界，原子归档文件；不进行全量解压或 CRC 校验。
7. 后端再次以原子事务校验任务冲突和队列容量，创建现有审核任务并唤醒审核管理器。
8. 上传会话进入 `review_queued`，响应中同时返回上传会话和审核任务；前端切换到现有审核任务轮询。

浏览器上传进度达到 100% 只表示文件已发送，仍需等待校验、归档及入队后的 `202`；服务端字节进度也不能替代 `status`。任务已入队后管理器不可用或唤醒失败，仍返回 `202` 和 `warning`，继续查询关联任务，不重复上传。

### 4.2 取消流程

1. 用户点击取消时，前端先发送 DELETE，服务端确认 `cancelled` 后再调用 `AbortController`/Axios cancel 停止内容请求并展示已取消；重复取消幂等。
2. 如果创建会话的 POST 尚未返回，先记录取消意图，等待 `upload.id` 后 DELETE，不中止创建请求或开始内容 PUT。
3. 后端允许取消 `created`、`uploading`、`validating`，以及 `failed` 且错误码为 `UPLOAD_CLIENT_DISCONNECTED` 的会话，将其置为 `cancelled`、清空错误并清理临时文件。
4. 已进入 `review_queued` 的会话和其他原因的 `failed` 会话返回 `409 REVIEW_UPLOAD_NOT_CANCELLABLE`。前端 GET 上传会话，存在 `review_task_id` 时再 GET 审核任务并恢复轮询，不能显示取消成功。
5. 取消与入队通过数据库短事务协调；只有服务端成功确认取消才显示已取消，取消不影响已有审核轮次和系统资料。

### 4.3 失败流程

- 客户端断开但未调用取消：会话置为 `failed`，错误码为 `UPLOAD_CLIENT_DISCONNECTED`，临时文件清理。
- 文件超过大小：置为 `failed`，错误码为 `REVIEW_UPLOAD_TOO_LARGE`。
- 会话创建时扩展名或声明大小不合法：直接拒绝，不创建会话；接收字节超过声明大小或配置上限：`413 REVIEW_UPLOAD_TOO_LARGE`；接收结束大小不足：`400 REVIEW_UPLOAD_SIZE_MISMATCH`。
- ZIP 格式或元数据安全校验失败：置为 `failed`，返回 `400 REVIEW_UPLOAD_ARCHIVE_INVALID`；入队前元数据检查不保证所有成员正文或 CRC 完整。
- 磁盘写入失败：置为 `failed`，错误码为 `UPLOAD_STORAGE_FAILED`，对外消息不泄露服务器路径。
- 审核队列在上传完成前变满：会话置为 `failed`，返回 `429 REVIEW_QUEUE_FULL` 和 `Retry-After: 30`，内容路由清理临时/已归档文件，不创建半成品任务。
- 入队成功后审核管理器不可用或唤醒失败：保留 `review_queued` 和关联任务，返回 `202` 与 `warning`；警告码分别为 `REVIEW_TASK_MANAGER_UNAVAILABLE`、`REVIEW_TASK_MANAGER_WAKE_FAILED`，前端继续查询任务，不显示上传失败或要求重新上传。

## 5. API 契约

### 5.1 创建上传会话

`POST /api/review-uploads`

请求体：`application/json`

```json
{
  "task_type": "new_full",
  "system_id": null,
  "base_run_id": null,
  "file_name": "系统材料.zip",
  "file_size": 41943040,
  "contacts": [
    {"name": "张三", "email": "zhangsan@example.com", "role": "负责人", "phone": "", "enabled": true}
  ]
}
```

字段规则：

- `task_type` 只能是 `new_full`、`existing_full`、`recheck`。
- `system_id` 仅已有系统完整审核和复审必填；新系统必须为空。
- `base_run_id` 仅复审必填，必须属于目标系统且等于其最新审核轮次；新系统和已有系统完整审核必须为空。创建会话和最终入队均校验，过期返回 `409 REVIEW_RECHECK_BASIS_STALE`。
- `file_name` 必须是 `.zip` 文件名；服务端只保留文件名，不使用客户端路径。
- `file_size` 必须为正整数且不超过 `REVIEW_MAX_UPLOAD_BYTES`，默认 200 MiB（209715200 字节）。
- `contacts` 仅新系统使用 JSON 数组，沿用现有负责人校验规则；已有系统省略此字段或传空数组。legacy multipart 的 `contacts_json` 字符串不用于新接口。

成功返回 `201`：

```json
{
  "upload": {
    "id": "0f2b6e0d8c1c4a5a9f2d5f4d8a2a4f90",
    "status": "created",
    "task_type": "new_full",
    "system_id": null,
    "file_name": "系统材料.zip",
    "file_size": 41943040,
    "received_bytes": 0,
    "progress": 0,
    "error_code": null,
    "error_message": null,
    "review_task_id": null,
    "actual_file_size": null,
    "created_at": "2026-10-14T07:00:00Z",
    "started_at": null,
    "last_progress_at": null,
    "finished_at": null
  }
}
```

此接口只创建上传会话，不创建审核任务；系统级活动任务和队列容量需要在完成归档时再次校验。

### 5.2 上传文件内容

`PUT /api/review-uploads/{upload_id}/content`

请求头：

- `Content-Type: application/zip`
- `Content-Length:` 非浏览器客户端推荐发送准确的文件字节数；浏览器自行管理此头，服务端仍进行实际计数。

请求体为 ZIP 原始二进制流，不使用 multipart，不需要把文件读入浏览器之外的 JSON。实际大小必须等于会话 `file_size`。入队前按 ZIP 元数据限制最多 5000 个条目、单条目声明解压大小最多 100 MiB、总声明解压大小最多 500 MiB，并拒绝越界路径和加密条目。此阶段不全量解压或校验 CRC，完整材料处理交给审核 worker。

成功完成并自动入队返回 `202`：

```json
{
  "upload": {
    "id": "0f2b6e0d8c1c4a5a9f2d5f4d8a2a4f90",
    "status": "review_queued",
    "received_bytes": 41943040,
    "file_size": 41943040,
    "progress": 100,
    "review_task_id": 42
  },
  "task": {"id": 42, "status": "queued"}
}
```

如果浏览器请求仍在传输，进度以 Axios/XHR 的 `loaded / total` 即时展示；100% 表示已发送，此时等待 `202` 才确认入队。服务端查询状态用于刷新、恢复和跨页面查看。任务已保存后审核管理器不可用或唤醒失败，仍返回上述 `202`，附 `warning: {"code":"REVIEW_TASK_MANAGER_UNAVAILABLE","message":"..."}` 或 `REVIEW_TASK_MANAGER_WAKE_FAILED` 警告，不将已入队会话标记失败。

### 5.3 查询上传进度

`GET /api/review-uploads/{upload_id}`

返回相同的上传字段，并根据状态补充：

- `status`: `created`、`uploading`、`validating`、`review_queued`、`failed`、`cancelled`。
- `received_bytes`、`file_size`、`actual_file_size`、`progress`。
- `error_code`、`error_message`。
- `review_task_id`：自动入队后返回。
- `created_at`、`started_at`、`last_progress_at`、`finished_at`：UTC ISO 时间，未发生的时间允许 null。

前端建议上传期间以事件回调更新界面，每 2 至 5 秒查询一次状态；进入 `review_queued` 后停止上传轮询，改为现有 `GET /api/review-tasks/{task_id}` 轮询。

### 5.4 取消上传

`DELETE /api/review-uploads/{upload_id}`

成功返回 `200`：

```json
{
  "upload": {
    "id": "0f2b6e0d8c1c4a5a9f2d5f4d8a2a4f90",
    "status": "cancelled",
    "received_bytes": 1048576,
    "file_size": 41943040,
    "progress": 2.5,
    "review_task_id": null
  }
}
```

允许取消 `created/uploading/validating`，以及 `failed` 且 `error_code` 为 `UPLOAD_CLIENT_DISCONNECTED` 的会话；重复取消同一已取消会话返回当前状态，保证幂等。已入队或因其他错误失败的会话返回 `409 REVIEW_UPLOAD_NOT_CANCELLABLE`，不存在返回 `404 REVIEW_UPLOAD_NOT_FOUND`。DELETE 确认取消后再 abort 控制器；`409` 时 GET 上传会话及关联审核任务恢复轮询，不能宣称取消成功。

## 6. 状态与并发

上传会话状态只允许以下迁移：

```text
created -> uploading -> validating -> review_queued
created -> cancelled
uploading -> cancelled
validating -> cancelled
failed (UPLOAD_CLIENT_DISCONNECTED only) -> cancelled
created/uploading/validating -> failed
```

`review_queued` 是上传生命周期的终态，审核结果只在 `ReviewTask` 中表达。不能从 `failed`、`cancelled` 或 `review_queued` 重新写入内容。

上传内容接收和 legacy multipart 共用 `API_UPLOAD_CONCURRENCY` 限制，默认最多同时接收 2 个内容流；会话创建、查询和取消不占用上传接收槽。超过限制返回 `429 UPLOAD_BUSY` 和 `Retry-After: 5`。审核任务仍由现有单消费者顺序执行，审核队列上限为 `REVIEW_MAX_QUEUED_TASKS`，默认 20，队列满返回 `429 REVIEW_QUEUE_FULL` 和 `Retry-After: 30`。

完成归档时需要在同一数据库短事务内：

1. 锁定并确认上传会话仍为 `validating`。
2. 重新检查目标系统、最新复审基准、同一系统活动审核任务和其他活动上传会话。
3. 重新检查审核队列容量。
4. 创建 `ReviewTask`，写入正式文件相对路径和实际大小。
5. 将上传会话置为 `review_queued` 并保存任务 ID。

重复请求或客户端重试不能创建两个审核任务。数据库应通过唯一约束或状态条件保证同一上传会话只有一个 `review_task_id`。

## 7. 持久化与清理

新增 `review_uploads` 表，至少保存：

- 上传会话 ID、状态、任务类型、系统 ID、复审基准轮次 ID。
- 原始文件名、临时/正式相对路径、声明大小、已接收字节数、实际大小。
- 负责人请求载荷、审核任务 ID、错误码、错误消息。
- 创建时间、开始时间、最后进度时间、完成时间。

负责人载荷沿用现有脱敏和校验边界；不记录 ZIP 内容。

`init_db()` 自动创建 `review_uploads` 表和索引，不进行会话中断恢复；回填脚本或单独调用 `init_db()` 不会中断正在上传的会话。恢复仅在 `main` lifespan 服务启动阶段调用 `recover_interrupted_uploads`：将服务重启前遗留的 `created`、`uploading`、`validating` 会话标记为 `failed/UPLOAD_INTERRUPTED`，提交状态后删除对应部分临时文件及已原子改名但尚未入队的正式孤立 ZIP。服务启动时另清理超过一天的未完成临时文件。已经 `review_queued` 的上传会话不回退，任务关联保留，但现有审核任务重启逻辑会将遗留的 `queued/running` 任务标记为 `failed/REVIEW_TASK_INTERRUPTED`，需要重新提交，不承诺恢复执行。

## 8. 前端行为

- 用户提交选定文件后先创建上传会话，创建失败直接显示服务端原因。
- 上传按钮显示为“上传中”，禁用重复提交；展示文件名、已上传/总大小、百分比和取消按钮。
- 上传请求使用 `onUploadProgress`；不能使用全局 `apiJson`，因为它没有上传进度回调。
- 用户取消时先 DELETE，服务端确认 `cancelled` 后再 `AbortController`/Axios cancel 并显示已取消；创建 POST 尚未返回时记录意图，等会话 ID 后直接 DELETE。取消期间内容请求出错应等待取消结果，只有确认取消成功才不显示上传失败。
- 取消返回 `409` 时 GET 上传会话，有 `review_task_id` 则 GET 审核任务恢复轮询；不能把已入队误显示成已取消。
- 浏览器进度达到 100% 时提示“正在校验并创建审核任务”；等待内容 PUT 的 `202` 后关闭上传弹窗或进入任务视图，提示“上传完成，审核已排队”。`warning` 不表示上传失败，继续查询任务。
- `failed` 状态显示“上传失败：{error_message}”，优先展示后端业务原因；不把 `429`、`413`、网络断开和服务器错误混成同一文案。
- 页面刷新或上传响应丢失后，如果保存了 `upload_id`，先查询上传状态；`review_queued` 读取关联任务并轮询，`created/uploading/validating` 显示当前状态，重新上传前先取消旧会话；首版不自动续传。任务重启后若失败，显示中断原因并允许重新提交。

## 9. 兼容性与迁移

- 保留 legacy multipart 的 `POST /api/review/full`、`POST /api/systems/{system_id}/review/full` 和 `POST /api/systems/{system_id}/recheck`，旧调用方无需立即修改。仅 legacy recheck 由服务端自动取得最新基准；新上传会话复审必须提交最新 `base_run_id`。
- 新前端切换到四个上传会话接口；审核任务、报告、信息提取和历史接口不变。
- `init_db()` 自动创建 `review_uploads` 表和索引，不覆盖现有数据库或上传目录，也不改变活动上传；中断恢复和对应文件清理仅在 `main` lifespan 服务启动阶段执行。
- 本次实现没有新增依赖；部署时保留生产 `.env`、`data/`、`uploads/` 和 `outputs/`，只更新代码，沿用现有依赖与单 API worker 部署。

## 10. 验收标准

- 40 MiB 以上 ZIP 上传时，前端可持续看到上传百分比，普通系统列表、详情和任务查询仍可响应。
- 上传完成自动创建一个审核任务，且不会创建重复任务。
- 上传错误可通过查询接口看到稳定错误码和可读消息，临时文件被清理。
- 服务端确认取消成功后不会创建审核任务，重复取消幂等；覆盖创建请求未完成、正在上传和正在校验的取消，以及客户端断开失败后的取消；已入队取消返回 `409`，前端恢复任务查询，不显示已取消。
- 超过大小限制、上传接收槽满、系统已有活动任务、审核队列满分别返回正确状态码和错误码。
- 校验拒绝超过 5000 个条目、单条目声明解压大小超过 100 MiB、总声明解压大小超过 500 MiB、越界路径或加密条目的 ZIP；不将元数据校验描述为全量 CRC 校验。
- 入队后管理器不可用或唤醒失败返回 `202` 和 `warning`，保留任务和上传会话关联。
- 单独执行 `init_db()` 或回填脚本不改变活动上传；服务 lifespan 启动时未完成会话失败为 `UPLOAD_INTERRUPTED`，对应部分临时文件和未入队的正式孤立 ZIP 被清理，不将其视为可审核材料。遗留排队/运行任务按现有逻辑失败为 `REVIEW_TASK_INTERRUPTED`，不承诺自动恢复执行。
- 原有三个 multipart 接口和现有任务轮询测试保持通过。
- 文档包含完整请求顺序、状态字段、错误码和前端上传进度示例。

## 11. 当前实现细节

- 上传会话 ID 使用 `uuid.uuid4().hex` 随机字符串作为数据库主键及公开会话标识，后续上传、查询和取消使用该 ID；当前接口沿用现有部署访问控制，没有新增应用登录或鉴权依赖。
- 原始流接口使用 Starlette `request.stream()` 逐块写盘，并沿用现有上传大小和请求准入中间件。
- 状态进度写库按至少 1 MiB 或 500 ms 更新一次，接收结束时再刷新，避免大文件上传产生大量 SQLite 写事务；浏览器实时进度来自 Axios/XHR 上传事件。
- ZIP 基础校验在归档前完成，完整材料解压、文档解析和 AI 审核严格交给现有审核 worker。
- 创建接口接收 JSON 对象并在 service 层校验，SQLite 建表由 `init_db()` 完成；`recover_interrupted_uploads` 仅在 `main` lifespan 启动调用，避免回填脚本影响活动上传。前端可沿用已有 Axios 和投递弹窗，当前页面尚未接入。
