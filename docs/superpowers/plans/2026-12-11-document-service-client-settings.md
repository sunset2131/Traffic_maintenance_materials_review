# 任务二实施方案 · 通用文档解析服务客户端与设置

## 交付与基线

管理员可配置解析服务基址、轮换 Token、测试已保存设置或草稿。任务二交付统一 HTTP 客户端、设置入口和现有审核 TXT 的接入。Office/PDF 审核、资产索引和证据预览的生产调用切换由任务三实施，旧 Office 设置清理由任务四实施。旧格式上传确认、业务工作簿读取和历史资料访问沿用总计划。见[接入执行方案](2026-12-11-document-service-integration.md)。

总方案的任务一联调基线登记 `9db523f75a10f5ddb79a57c8ade11158ad7b4256`，任务二联调基线已更新为下述提交（见总方案「独立服务联调配置」）。任务二固定使用独立服务 `aa57d2e90b5ca59e0e9fdddeff802fe9744a1154` 的 `api/office-service.openapi.yaml`。该提交包含 Word 删除单元格及合并范围的修正。联调镜像用 `document-processing-service:offline-review-aa57d2e90b5c`，实际镜像 ID 和 `org.opencontainers.image.revision` 已在总方案记录。

## 1. 设置与凭证配对

在 `document_tools` 增加即时配置字段 `DOCUMENT_SERVICE_URL`、`DOCUMENT_SERVICE_TOKEN`，组名改为「通用文档解析服务」。目录显式标注 Token 为秘密字段，沿用 `SETTINGS_ENCRYPTION_KEY`、现有设置表、版本检查和仅含字段名的审计。沿用进程环境、网页覆盖、`.env`、默认值的优先级。见[设置目录](../../../backend/services/runtime_settings/catalog.py)、[设置存储](../../../backend/services/runtime_settings/store.py)。

| 场景 | 决策 |
| --- | --- |
| 首次配置或更换地址 | 首次配置或更换主机、实际端口、路径时同时提交基址和新的配套 Token。同一基址可以单独轮换 Token。网页上仅切换 HTTP 与 HTTPS 且目标不变时，省略 Token 可沿用有效的网页凭证。 |
| 网页凭证 | 在同一次设置事务中加密保存 Token，并记录它绑定的规范化基址。只轮换 Token 时保留 URL 的原配置来源。保存、草稿、启动和重载均根据实际生效来源检查配对。 |
| 部署凭证 | 进程环境 Token 绑定同层 URL，`.env` Token 绑定文件中的 URL。两类凭证只有在其绑定基址等于有效基址时才可用。仅锁定 URL 时可在该地址保存网页 Token。进程锁定项由部署维护，网页提交改写锁定项返回字段错误。 |
| 恢复与重载 | 更换基址的「恢复文件配置」一次移除两个字段的网页覆盖，使用匹配的部署配置。仅恢复 Token 时也检查它是否匹配当前基址。热重载换址须同时更新绑定凭证，失败保留上一次有效快照。 |
| 未配置或错配 | 两项均空时，设置探针提示未配置，审核 TXT 沿用本地路径。仅填一项、Token 格式无效或地址与凭证错配时，客户端在发出请求前返回配置错误。错误限于该集成，平台启动后仍可打开设置修正配置并读取历史资料。 |

复用运行设置的候选值校验和快照机制。调用端一次取出同一快照中的 URL 与 Token，子进程通过 `OwnedProcess` 的 stdin 接收快照。设置保存和轮换供新请求及新任务使用，在途审核用原快照。兼容从部署直接启动审核的入口，取部署值时仍运行同一配对校验。见[设置运行时](../../../backend/services/runtime_settings/runtime.py)、[子进程启动](../../../backend/services/process_control.py)、[子进程入口](../../../backend/services/process_worker.py)。

基址允许部署路径前缀和末尾斜杠。例如 `https://docs.internal/document/` 对应请求路径 `/document/v1/office/parse`。规范化时校验协议、主机和显式端口，拒绝 URL 凭证、查询、片段和有歧义的路径。Token 使用非空、无空白的可打印 ASCII。网页可直接配置内网 HTTP 或 HTTPS 基址，包括 `http://document-service:8000` 和本机联调地址，无需部署预授权。切换协议时比较实际端口，HTTP 默认 80，HTTPS 默认 443。复用 `boundary.py` 的地址解析和连接地址固定机制，从现有内网和回环范围选择连接 IP，保留 TLS 主机名及证书校验。探针和正式请求都使用已校验的连接目标，禁用环境代理和重定向。见[设置网络边界](../../../backend/services/runtime_settings/boundary.py)。

## 2. 平台 HTTP 客户端

统一 `parse_document` 和 `preview_pdf` 的传输，分别返回校验后的解析结构和 PDF 字节，两者均带请求 ID。接回现有 TXT 适配入口，兼容子进程的 `code`、`status`、`request_id` 错误传递。调用方提供已按业务规则脱敏的文件。multipart 仅发送一个 `file`，用 `material.<ext>` 作为上传名。纳管来源路径由平台关联。附件开关和 Markdown 开关由调用方显式选择，缺省关闭。见[现有 TXT 客户端](../../../backend/services/document_text_service.py)、[文件解析入口](../../../backend/pipeline/doc_parser.py)。

| 独立服务接口 | 请求及成功响应 |
| --- | --- |
| `GET /health/ready` | 无 Bearer。`200 {"status":"ok"}`。就绪失败为 `503 SERVICE_UNAVAILABLE`。 |
| `POST /v1/office/parse` | Bearer + DOCX、XLSX、带文字层的 PDF 或 TXT。`includeMarkdown`、`parseAttachments` 为可选布尔参数。`200 application/json`，必须有 `request_id`、`doc`、`blocks`、`attachments`、`warnings`。 |
| `POST /v1/office/preview.pdf` | Bearer + DOCX 或 XLSX。`renderAttachments`、`download` 为可选布尔参数。`200 application/pdf`，用现有 PDF 库确认至少一页可读，检查媒体类型、文件标记和截断。 |

- 校验 `doc.file_name`、`doc.format` 是否与上传一致，并校验 `doc.text`、递归块、附件和警告的类型。保留 `origin: original` 和按格式提供的 Word、Excel、PDF、TXT 坐标，原始位置编号为从 1 开始的整数。允许包含有效证据块的空全文和契约允许的空位置。TXT 继续核对全文与非空行块逐行一致，保留制表符、空行参与计数及禁用字符检查。
- 请求使用 `Accept-Encoding: identity`，响应采用原始字节流。先用已知长度拒绝超限，再按流计数。上限为解析 JSON 32 MiB、PDF 64 MiB、健康、错误和合成文件探针响应 64 KiB。纳管服务部署限额为每文件 40 MiB、300 页，平台 ZIP 整包和解包限制分别校验。
- 文件请求共用可取消的总时限，覆盖解析地址、上传、排队、服务处理、响应读取及退避。默认预算 135 秒，覆盖固定服务默认的 30 秒上传、5 秒等待、60 秒处理及 30 秒发送，并受 `REVIEW_FILE_TIMEOUT - 5` 秒和调用方剩余预算约束。探针两步共用 10 秒。客户端、响应流和上传文件在成功、失败或截止时均关闭。
- 仅已验证的 `429 CALLER_BUSY`、`503 SERVICE_BUSY` 且 `retryable: true` 时，在剩余预算内随机退避 0.5–1.5 秒并重试最多一次。先释放响应，重试时从头打开文件。独立服务以调用方计一个未完成请求，审核、索引、预览和探针共享这套重试规则。

| 上游结果 | 平台处理 |
| --- | --- |
| `413 INPUT_LIMIT_EXCEEDED`、`415 UNSUPPORTED_FORMAT` | 分类为材料问题，提示超限或格式不支持。 |
| `422` 搭配 `DOCUMENT_CORRUPT`、`DOCUMENT_ENCRYPTED`、`DOCUMENT_NO_USABLE_CONTENT`、`PDF_NO_TEXT_LAYER`、`DOCUMENT_CONVERSION_FAILED`、`RESULT_LIMIT_EXCEEDED`、`DOCUMENT_TEXT_ENCODING_UNSUPPORTED` | 分类为材料问题。TXT 编码不支持时提示另存为 UTF-8。 |
| `504 DOCUMENT_PROCESSING_TIMEOUT` | 分类为单文件处理超时，保留来源与请求 ID。 |
| `401 UNAUTHORIZED`、`408 UPLOAD_TIMEOUT`、连通或传输超时、繁忙、`503 SERVICE_UNAVAILABLE`、`503 CONVERSION_ENGINE_FAILED`、`500 INTERNAL_ERROR` | 分类为配置或服务故障。现有审核 TXT 路径继续结束受影响任务。任务三依据同一分类接入审核、索引和预览，保留已有结果。 |
| 错配的状态码与错误码、重定向、非预期的媒体类型、超限或不完整的成功响应 | 归为 `DOCUMENT_SERVICE_RESPONSE_INVALID`。 |

固定服务的文件错误体包含 `request_id`、`code`、`message`、`retryable`。用状态码和已知错误码共同判定类别。沿用 32 位小写十六进制请求 ID 校验，JSON 中的 ID 与响应头同时存在时须一致。向调用方提供平台错误摘要、状态和可信请求 ID。调用日志限操作、格式、字节数、耗时、结果码和可信请求 ID。

## 3. 设置 API 与页面

复用现有管理员会话、内网来源、同源 JSON 提交、`Cache-Control: no-store` 及探针限流。见[设置路由](../../../backend/settings_router.py)、[设置 API 客户端](../../../frontend/src/api/index.js)。

| 平台接口 | 约定 |
| --- | --- |
| `GET /api/settings` | `document_tools` 返回两字段及来源。Token 仅用 `secret_configured` 等现有元数据表示，地址显示经过校验的基址。 |
| `PATCH /api/settings/groups/document_tools` | 沿用 `group_version`、`effective_version`、`file_version` 和 `changes`。字段操作为 `{ "action": "set", "value": ... }` 或 `{ "action": "restore_file" }`。错配与锁定返回 `422` 和具体字段，过期提交返回 `409`。保存只校验配置，连通验证由测试按钮触发。 |
| `POST /api/settings/groups/document_tools/test` | 文档服务使用 `probe: "document_service"`。`mode: "saved"` 读取当前有效配置。`mode: "draft"` 带同样的三个版本字段和非空 `changes`，只提交服务基址和 Token 的字段操作。在同一快照上校验版本并模拟保存，拒绝过期草稿。省略 `probe` 时执行原本机工具检查。探针仅在内存使用候选值。 |

测试顺序为就绪探针、带草稿或已保存 Bearer 的最小合成 DOCX 解析，再核对固定段落标记及原始位置。就绪通过表示转换依赖可启动，实际生成 PDF 由独立冒烟验收。探针结果以 HTTP `200` 返回 `{status, message, code?, request_id?}`。状态使用 `ok`、`not_configured`、`invalid_config`、`unreachable`、`timeout`、`auth_failed`、`unavailable`、`busy`、`protocol_error`。其中上游 `401` 返回 `auth_failed`，平台 `401` 继续表示管理员会话失效。草稿字段错误、版本冲突和平台探针限流沿用 `422`、`409`、`429`。

在现有设置页提供「服务接口地址」「访问 Token」「测试连接」「保存」。用密码控件、配置来源和凭证状态提示当前值，标记部署锁定。仅切换协议且目标不变时可沿用已保存的网页 Token，更换目标时提示重填或成对恢复。用户可选择测试当前草稿或已保存配置，改变服务字段、恢复或载入新版本时清除旧测试结果。保留本机工具检查、ZIP 编码设置和窄屏布局。见[设置页](../../../frontend/src/components/views/SettingsView.vue)、[草稿和保存逻辑](../../../frontend/src/composables/useSettings.js)。

## 验收

1. **设置与配对。** 用隔离 PostgreSQL 验证同址轮换、带新 Token 换址、同目标仅换协议沿用网页 Token、跨目标复用拒绝、进程锁定、成对恢复、`.env` 成对重载及无效重载保留快照、重启后仍校验绑定。用两个不同目标确认候选 Token 只到指定目标。覆盖未登录和非同源请求。验证陈旧保存和草稿均返回 `409`，草稿测试前后设置值、版本和历史一致，数据库、GET、测试响应、设置历史和日志均无 Token 明文。
2. **接口和故障。** 覆盖前缀基址、DNS 校验、重定向、错误鉴权、依赖未就绪、持续分块响应到达总时限时断开、响应超限、截断 PDF、错误 JSON 和忙时仅一次重试。对照真实错误体补齐 TXT 测试桩，`415` 搭配 `DOCUMENT_TEXT_ENCODING_UNSUPPORTED` 应为协议故障，合法 `422` 才触发 UTF-8 提示。保留 TXT 行号、禁用字符、BM/S 零字节占位和资产子进程本地 TXT 回归。用真实审核子进程验证运行时 URL 和 Token 轮换能随新快照生效。
3. **Linux 联调。** 记录镜像标识，用一次性凭证从平台 API 测草稿、保存配置及错误 Token，暂停服务后验证状态及历史读取。用合成 DOCX/XLSX/PDF/TXT 验证四种解析结果，对 DOCX 和 XLSX 取得真实可读 PDF。用含删除单元格和纵向合并的 DOCX 确认 `aa57d2e` 的解析语义及原列坐标。联调写入隔离数据。
4. **前端与交付。** 运行现有设置、探针、TXT 回归及前端构建。用管理员核对宽窄屏、锁定提示、切换测试模式、保存、失败后重试和旧工具入口。实现完成后同步 `.env.example`、运行设置和前后端接口文档及总方案的版本与实际验收结果。独立服务的 `DOCUMENT_CLIENT_TOKENS` 在启动时读取，部署轮换需先排空使用旧快照的任务，或在过渡期保留旧凭证。
