# 后端接口清单

更新时间：2026-10-11

本文档面向独立实现前端的调用方。除特别说明外，接口返回 JSON，错误返回 FastAPI 标准 `{"detail": ...}`。审核任务上传文件均为 `.zip`，字段名为 `file`。

## 调用顺序

1. `GET /` 检查服务与任务管理器状态。
2. 新系统调用 `POST /api/review/full`；已有系统调用 `POST /api/systems/{system_id}/review/full`。
3. 保存返回的 `task.id`，轮询 `GET /api/review-tasks/{task_id}`，直到 `succeeded` 或 `failed`。
4. 成功后用任务中的 `system_id`、`review_run_id` 调用审核记录、证据和报告接口。
5. 复审先调用 `POST /api/systems/{system_id}/recheck`，重复第 3、4 步。

任务状态通常为 `queued`、`running`、`succeeded`、`failed`；提交成功 HTTP `202`。

`GET /` 返回服务健康信息：`{"status":"ok","service":"交维材料 AI 审核系统","review_service":"ok","review_task_manager":"ready","review_task_running":0,"review_task_queued":0,"source_preview_converter":"ready"}`。任务管理器或源文件转换器未就绪时对应值为 `unavailable`；该健康接口仍返回 HTTP 200。

## 审核与复审

### `POST /api/review/full`

- 用途：新系统完整审核。
- 请求：`multipart/form-data`；必填 `file`（ZIP）、`contacts_json`（负责人 JSON 数组）。
- 示例（以服务地址 `http://localhost:8000` 为例）：`curl -F 'file=@materials.zip' -F 'contacts_json=[{"name":"运维负责人","email":"ops@example.com","enabled":true}]' http://localhost:8000/api/review/full`。
- 至少一名负责人；每名负责人必须有合法、不重复的 `email`；可选 `name`、`role`、`phone`、`enabled`（默认 true）。
- 成功：`202`，返回 `{"task": Task}`（完整 Task 字段见后文），响应头 `Location: /api/review-tasks/{id}`、`Cache-Control: no-store`。
- 常见错误：`400` 文件类型、空文件或负责人 JSON 无效；`413` 超过上传限制；`503` 任务管理器不可用。

### `POST /api/systems/{system_id}/review/full`

- 用途：已有系统重新完整审核。
- 请求：`multipart/form-data`；必填 `file`。
- 成功：同上，`task_type` 为 `existing_full`。
- 常见错误：`400` 文件无效，`404` 系统不存在，`409` 存在冲突任务，`503` 服务不可用。

### `POST /api/systems/{system_id}/recheck`

- 用途：只复审上一轮未通过检查项；系统已通过时不创建任务。
- 请求：`multipart/form-data`；必填 `file`。
- 已通过：`200 {"status":"passed","message":"该系统最新审核已通过，无需复审","latest_run_id":1}`。
- 成功：`202`，`task_type` 为 `recheck`，服务端固定当前最新审核记录作为复审基准。
- 复审返回报告的 `extracted_information` 会合并历史实体、来源、证据和本轮新实体；属性冲突写入实体的 `conflicts` 和 `field_provenance`，不会静默覆盖。

### `GET /api/review-tasks/{task_id}`

- 返回：`{"task": Task}`，完整示例见后文。
- `failed` 时查看 `task.error_code`、`task.error_message`；不会在任务响应中内嵌报告。
- `404` 任务不存在。

### `GET /api/review-tasks`

- 查询：`active=true|false`、`recent=true|false`、`limit=1..100`；`active=true` 与 `recent=true` 不能同时使用。
- 返回：`{"items":[Task]}`，无额外数量字段。默认列出活动任务；`recent=true` 列出最近任务。当前实现是否仅查活动任务由 `recent` 控制，不能用 `active=false` 获取历史。

## 系统、记录与报告

### `GET /api/systems`

返回 `{"items":[System]}`，每个 System 额外包含 `run_count`；空列表返回 `{"items":[]}`。

### `PUT /api/systems/{system_id}/alias`

- 请求 JSON：`{"alias":"展示名称"}`；清空可传空字符串。
- 成功返回更新后的系统对象；`400` 缺少或非法别名，`404` 系统不存在。

### `GET /api/systems/{system_id}/runs`

返回 `{"system":System,"runs":[Run]}`，最近记录在前；`404` 系统不存在。Run 的完整字段见后文。

### `GET /api/review-runs/{run_id}`

返回 `{"run":Run,"report":Report,"items":[ReviewItem]}`；`404` 审核记录不存在。`report.check_results[].review_item_id` 与 `items[].id` 是证据接口的 `item_id`，不是数组下标。

`extracted_information` 兼容旧字段 `hosts`、`interfaces`、`accounts`，新增 `programs`。程序记录包括 `name`、`version`、`install_path`、`config_path`、`ports`、`service_name`、`runtime`、`host`、`system`、`environment`、`sources`、`source_evidence`。

### `GET /api/review-runs/{run_id}/raw`

返回 `{"run_id":1,"review_type":"recheck","raw_report":Report,"merged_report":Report}`；`404` 记录不存在。复审 raw_report 仅本轮，merged_report 合并历史；仍遵守服务端敏感信息清理。

### `GET /api/review-runs/{run_id}/items/{item_id}/evidence`

返回 `{"run_id":1,"item_id":10,"item_name":"资产配置管理","evidences":[{"id":"服务端生成的证据标识","field_name":"主机信息","value":"app01","source_file_name":"资产清单.xlsx","evidence":"主机名 app01","evidence_run_id":1,"status":"ready"}]}`。证据标识必须原样传递；状态也可能是 `privacy_redacted`、`unsupported_format` 等，不应假定可预览。`404` 轮次或检查项不存在，错误体为 `{"detail":{"code":"item_missing","message":"检查项不存在。"}}`（记录不存在时 code 为 `run_missing`）。

### `GET /api/review-runs/{run_id}/items/{item_id}/evidence/{evidence_id}/preview.pdf`

返回 `application/pdf`，`Content-Disposition:inline`；`X-Evidence-Preview-Status` 提供预览状态，`X-Evidence-Matches` 为逗号分隔的 `page:x:y` 匹配位置。`404` 证据/记录不存在；其他预览错误通常为 `409`，响应 `{"detail":{"code":"unsupported_format","message":"说明"}}`；常见 code 为 `privacy_redacted`、`archive_missing`、`converter_unavailable`、`unsupported_format`。匹配不到原文时可能仍返回未高亮 PDF，不应仅凭 200 假定高亮成功。

### `GET /api/review-runs/{run_id}/report.pdf` / `GET /api/review-runs/{run_id}/report.xlsx`

返回脱敏后的 PDF (`application/pdf`) 或 XLSX (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`)，`Content-Disposition:attachment`、`Cache-Control:no-store`。建议使用服务端文件名。`404` 记录不存在、`501` 缺少导出依赖、`500` 导出超限或其他导出失败，错误 detail 为字符串。现有导出聚焦审核与整改，不导出实体列表；本次没有修改该行为。

### `POST /api/systems/{system_id}/force-pass`

无需请求体。成功 `200 {"system":System,"run":{"id":2,"system_id":1,"run_no":2,"review_type":"force_pass","status":"passed","result_message":"人工确认通过"},"report":Report,"message":"已人工确认通过。"}`。`400` 当前状态不允许、`404` 系统不存在、`409` 存在活动审核任务、`500` 持久化错误。后台发送审核通知，但响应没有邮件成功状态。

## 负责人接口

- `GET /api/systems/{system_id}/contacts`：`200 {"items":[Contact]}`，`404` 系统不存在。
- `PUT /api/systems/{system_id}/contacts`：JSON `{"contacts":[{"name":"运维负责人","email":"ops@example.com","role":"运维","phone":"","enabled":true}]}`；整批替换，至少一名负责人，邮箱必填且不重复。`200 {"items":[Contact]}`，`400` 校验失败、`404` 系统不存在、`500` 保存失败。
- Contact 完整示例：`{"id":1,"name":"运维负责人","email":"ops@example.com","role":"运维","phone":"","enabled":true}`。这些信息是用户录入的通知负责人，不是材料中抽取的账号实体。

## 已移除的接口

当前 `main.app` 未注册 `handover_router`。交维邮件草稿、发送、确认交维、系统信息档案及通知记录路径不属于可调用接口，返回 404。后台审核通知发送保留；前端不应展示是否发送成功。本次不恢复或新增邮件接口。

## 内部实现说明

材料分类索引是单次任务内存数据，不提供分类查询 API，也不要求前端依赖它。它只用于章节/表格块排序、实体提取范围和审核证据检索回退。分类失败时保留规则扫描并回退全文/关键词检索，不改变审核评分和通过规则。

实体来源为 `source_evidence[].source_file`、`source_evidence[].location`（含 `block_id`）。审核字段可增加 `source_block_id`、`source_location`。普通 `www.xxx.com` 或接口 URL 的域名默认不会成为主机；只有明确主机语义才会提取为主机。

`ENTITY_INFORMATION_ENABLED=true` 才会提供材料实体分支；默认配置为 false，不提供该分支。`ENTITY_EXTRACTION_ENABLED` 控制实体深度 AI 和分类 AI，关闭后仍可规则分类与提取。`MATERIAL_PRIVACY_REDACTION_ENABLED` 控制材料敏感值脱敏。凭据清理不依赖展示脱敏开关。

## 调试接口

`POST /api/review`、`POST /api/test/pipeline` 需要 `DEBUG_REVIEW_ENDPOINTS_ENABLED=true`，关闭时返回 404；均使用 multipart `file`。`POST /api/test/raw` 当前不受该开关保护，仅用于开发，不持久化结果，生产前端不要调用。`/api/review` 返回 Report；`/api/test/raw` 返回未经过展示脱敏的原始 Report；`/api/test/pipeline` 返回 `{"test":"pipeline","summary":"已实现: 5, 待实现: 0, 错误: 0","steps":{"1_extract":{},"2_domain":{},"3_rules":{},"4_parse":{},"5_pipeline":{}}}`，步骤对象包含 `status` 和解析结果或错误 `detail`。三个接口都有 400（非 ZIP / 空文件）；其他管道错误可为 500。

## 公共响应结构

以下示例采用虚构系统与文件。时间字段允许 null；不要依赖示例 ID 或固定文件名。

### Task（完整）

```json
{"id":1,"task_type":"new_full","status":"queued","system_id":null,"base_run_id":null,"review_run_id":null,"run_no":null,"average_score":null,"review_status":null,"source_file_name":"materials.zip","source_file_size":12345,"error_code":null,"error_message":null,"created_at":"2026-10-11T00:00:00+08:00","started_at":null,"finished_at":null}
```

成功后 `status=succeeded`，`system_id`、`review_run_id`、`finished_at` 有值；失败时 `status=failed`，`error_code` / `error_message` 说明原因。不包含百分比进度。任务成功不代表审核通过，要读 Run.status。关联审核记录时额外返回 `run_no`（轮次）、`average_score`（该轮均分）、`review_status`（该轮通过状态），未完成或未关联时三者均为 null。

### System（完整）

```json
{"id":1,"system_key":"订单系统_BM","system_name":"订单系统","system_alias":null,"display_name":"订单系统","normalized_name":"订单系统","domain":"BM","latest_run_id":1,"latest_status":"failed","latest_score":72.0,"latest_review_at":"2026-10-11T00:00:00+08:00","created_at":"2026-10-11T00:00:00+08:00","updated_at":"2026-10-11T00:00:00+08:00"}
```

系统列表额外有 `run_count:int`；别名接口返回此结构，不含 run_count。

### Run（完整）

```json
{"id":1,"system_id":1,"run_no":1,"review_type":"full","source_file_name":"materials.zip","source_file_size":12345,"status":"failed","result_message":"交维材料审核未通过，请复审","domain":"BM","system_name":"订单系统","total":1,"passed":0,"failed":1,"pass_rate":0.0,"average_score":72.0,"min_score":72.0,"max_score":72.0,"coverage_rate":0.5,"target_item_names":null,"created_at":"2026-10-11T00:00:00+08:00"}
```

`review_type`: full / recheck / force_pass。`status`: passed / failed。score、coverage_rate 等字段允许 null；`pass_rate`、`coverage_rate` 是 0..1，不是百分数。人工确认接口的 run 是精简结构，见该接口定义。

### ReviewItem（完整）

```json
{"id":10,"run_id":1,"system_id":1,"item_name":"资产配置管理","score":72.0,"pass_threshold":80.0,"passed":false,"pass":false,"score_level":"warning","reason":"缺少部分材料","missing_fields":["账号权限"],"suggestions":["补充账号清单"],"deductions":[],"fields":{"主机信息":{"found":true,"value":"app01","source":"资产清单.xlsx","evidence":"主机名 app01","confidence":"high","time":{"value":null,"source":null,"kind":"unknown","confidence":"low","evidence":null}}},"raw_item":{},"created_at":"2026-10-11T00:00:00+08:00"}
```

`raw_item` 是该检查项的完整报告条目（随检查项结果变化，不是固定空对象）。`time` 统一包含 `value`、`source`、`kind`、`confidence`、`evidence`；未知时间通常为 `value:null`、`kind:"unknown"`、`confidence:"low"`。字段值是字符串或 null，实体属性在冲突时可为数组。

### Report 与新增实体结构

Report 顶层：`system_name:str`、`domain:str`、`check_results:CheckResult[]`、`rectification_items:RectificationItem[]`、`coverage:dict[str,bool]`、`summary:Summary`。

Summary 全部字段：`total`、`passed`、`failed`、`unknown`、`pass_rate`、`average_score`、`min_score`、`max_score`、`threshold`、`score_distribution`、`coverage_total`、`coverage_found`、`coverage_missing`、`coverage_rate`。

`score_distribution` 为 `{"excellent":0,"pass":0,"warning":0,"fail":0,"unknown":0}`；各值是检查项数量。

CheckResult 包含检查项 `item_name`、`pass`、`score`、`pass_threshold`、`score_level`、`score_detail`、`reason`、`deductions`、`missing_fields`、`suggestions`、`fields`，以及实际可获取的时间元数据。保存后可能有 `evidence_run_id`、`review_item_id`。RectificationItem 包含 `item_name`、`priority`、`score`、`missing_fields`、`suggestions`、`deductions`、`reason`。

附加字段：`review_scope=full|partial|merged`、`target_item_names:string[]`；复审另有 `recheck_scope=partial`、`raw_review_scope`、可选 `missing_target_items`。人工确认报告额外有 `force_pass`、`force_pass_base_run_id`、`force_pass_base_run_no`。历史报告允许缺少这些字段。

启用实体分支后，示例：

```json
{
  "status":"complete",
  "source_scope":"current_upload",
  "ai_called":false,
  "hosts":[],
  "interfaces":[],
  "accounts":[],
  "programs":[{
    "id":"program:示例标识","name":"Nginx","version":"1.24.0","install_path":"/usr/sbin/nginx","config_path":"/etc/nginx/nginx.conf","ports":[8080],"service_name":"nginx.service","runtime":"","host":"","system":"","environment":"","attributes":{},"sources":["部署.txt"],"evidence":["程序名称：Nginx 版本：1.24.0 监听端口：8080"],"source_evidence":[{"source_file":"部署.txt","location":{"line":1,"block_id":"line-1"},"evidence":"程序名称：Nginx 版本：1.24.0 监听端口：8080","extraction_method":"rule","confidence":"high"}],"conflicts":[],"field_provenance":{},"confidence":"high"
  }],
  "warnings":[]
}
```

公共实体属性：`id`、`sources`、`evidence`、`source_evidence`、`confidence=high|medium|low`、`conflicts`、可选 `field_provenance`。位置只包含解析器实际提供的页码、工作表、行、列、段落、表格、块 ID，不伪造 Word 页码。

- Host：`ips:string[]`、`hostnames:string[]`、`system`、`ports:int[]`、`os`、`environment`、`services:string[]`、`extraction_methods:string[]`。
- Interface：`url`、`method`、`name`、`parameters:string[]`、`purpose`、`provider`、`consumer`；有明确关联时另有 `host_id`、`association_method`；复审缺少方法时可标 `identity_uncertain=true`。
- Account：`username`、`system`、`host`、`role`、`permissions:string[]`、`purpose`；有明确关联时另有 `host_id`、`association_method`。
- Program：见示例，`attributes` 保存其他明确记载且有原文证据的属性，不保存密码、令牌等凭据。

冲突：`{"field":"os","values":["Linux","Windows"],"sources":["old.txt","new.txt"],"alternatives":[{"value":"Linux","sources":["old.txt"],"source_evidence":[]},{"value":"Windows","sources":["new.txt"],"source_evidence":[]}]}`。相关实体字段也保留多值数组。前端需兼容 string / string[]。复审 `source_scope=merged`，历史未出现实体不删除，原始历史记录不修改。

## 通用错误与下载规则

- 参数类型、缺少 multipart 字段：`422 {"detail":[{"loc":["body","file"],"msg":"Field required","type":"missing"}]}`（校验项可能有 input 等附加属性）。
- 一般业务错误：`400/404/500 {"detail":"说明"}`；查询参数、ID 类型错误 422。
- 任务业务错误：`{"detail":{"code":"REVIEW_TASK_ALREADY_ACTIVE","message":"说明","context":{"task_id":1}}}`，实际 code 由服务端返回。
- `409` 同系统已存在排队/运行任务；`429` 队列满（`REVIEW_QUEUE_FULL`，`Retry-After: 30`）；`413` 上传大小超限（默认 200 MiB，受 `REVIEW_MAX_UPLOAD_BYTES` 配置影响）；`503` 管理器不可用。
- 任务在后台失败仍通过任务查询 HTTP 200 返回，检查 `status`，不要只检查 HTTP 状态。
- 下载用二进制响应（fetch 后 blob）；先判断 HTTP 状态，错误 JSON 不能作为 PDF 保存。所有路径参数 ID 原样使用服务端返回值。
- `/docs`、`/redoc`、`/openapi.json` 是 FastAPI 自带接口说明与参数定义入口；本项目多数返回值为动态 dict，上述业务结构比自动生成的空响应 schema 更完整。

## 请求示例

以下为 Bash 风格的 curl 示例；PowerShell 可使用 `curl.exe` 并按当前终端调整 JSON 引号。替换 ID 与文件路径后使用；未声明请求体的 GET、force-pass 不需要 body。负责人 PUT 和别名 PUT 使用 `application/json`，ZIP 提交使用 multipart，不手工指定 multipart boundary。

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
curl -X POST http://localhost:8000/api/systems/1/force-pass
curl http://localhost:8000/api/systems/1/contacts
```

前端创建审核任务后先保存 `task.id`，轮询成功后读取 `task.review_run_id`，通过审核详情中的 `report.extracted_information.programs` 获取程序列表；不需要额外程序接口。复审报告实体有冲突时，应同时展示 `conflicts[].values` 与 `conflicts[].alternatives` 中的来源，不能只显示数组第一项。纯介绍文本仍可能成为审核证据，但不默认进入实体深度提取。
