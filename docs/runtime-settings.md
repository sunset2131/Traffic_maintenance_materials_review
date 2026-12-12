# 运行设置接口与部署

平台管理员登录后，从侧栏的「系统设置」打开 `/settings`。设置页面包含审核 AI、资产检索、邮件通道、通知策略、通用文档解析服务、审核与任务、部署参数七个分组。首次初始化或重置管理员请参阅[登录认证运维](login-authentication.md)。

## 配置放在哪里

Windows 默认读取项目根目录的 `.env`。Linux Compose 将后端的 `PLATFORM_ENV_FILE` 指向持久卷内的 `/app/settings/.env`，读取、重载、保存和备份均使用这个目录。下文提到的项目根目录配置在容器内均指该文件。Compose 的私有 `--env-file` 用于编排与进程注入，网页不会改写它。进程已注入的字段须修改部署配置并重建对应容器。

先按下面的边界分工，避免在进程环境、`.env` 和网页重复维护同一个值：

| 配置类别 | 配置位置 | 典型项目 | 说明 |
| --- | --- | --- | --- |
| 服务器安全根密钥 | 服务器进程环境或项目根目录 `.env` | `SETTINGS_ENCRYPTION_KEY` | 网页设置凭证加密密钥，设置页不提供编辑入口；生成后长期保留并做好备份。 |
| 只读集成 API 授权 | 服务器进程环境或项目根目录 `.env` | `AUTH_REVIEW_READ_TOKENS`、`AUTH_REVIEW_READ_SYSTEM_IDS`、`AUTH_REVIEW_READ_DOMAINS`、`AUTH_REVIEW_READ_CIDRS` | 外部系统读取审核数据的独立凭证及范围，设置页不提供编辑入口。未配置时接口关闭。 |
| 设置页及代理安全边界 | 服务器进程环境或项目根目录 `.env` | `SETTINGS_ALLOWED_CLIENT_CIDRS`、`SETTINGS_TRUSTED_PROXY_CIDRS`、`SETTINGS_ALLOWED_ORIGINS` | 控制谁能打开/提交设置以及信任哪些代理；部署时根据网络拓扑配置。 |
| 服务器资源授权 | 服务器进程环境或项目根目录 `.env` | `SETTINGS_DIRECTORY_ROOTS`、`SETTINGS_TEST_RECIPIENTS` | 限制业务目录和测试邮件收件地址，不作为普通业务配置开放。 |
| 日常业务设置 | 网页「系统设置」 | 审核 AI、资产检索、SMTP、通知、通用文档解析服务、审核评分与任务参数 | 管理员在网页维护。大多数保存到 PostgreSQL，新任务读取新值；已运行中的任务不变。 |
| 部署参数 | 网页「系统设置」的「部署参数」分组 | 数据库连接、服务端口、目录、连接池、代理超时、上传并发 | 页面提供集中查看/编辑，但会写入项目根目录 `.env`，通常需要重启；数据库、端口、目录变更应由服务器管理员操作。 |
| 前端构建开关 | 网页「系统设置」的「部署参数」分组 | `ENTITY_INFORMATION_ENABLED` | 写入 `.env`，重新构建前端后生效。 |

`SETTINGS_ENCRYPTION_KEY` 必须先由部署提供，才可在网页保存新的加密凭证。网页设置中的 API Key 和 SMTP 密码写入 PostgreSQL 时会加密；密钥丢失或更换会导致已有密文无法解密。不要把密钥放进代码仓库、截图或普通聊天。

**只在网页日常维护**：审核 AI（服务地址、模型、API Key、思考/推理参数及超时）、资产检索、邮件通道、通知策略、通用文档解析服务与审核/任务参数。部署可从环境变量或 `.env` 提供初始/备用值；正常情况下不要再手工改 `.env` 来覆盖网页值。通用文档解析服务的部署凭证与基址成对绑定，进程环境层锁定，文件层按配对校验。

**必须由服务器侧提供**：安全根密钥、只读集成 API 授权参数，以及设置页访问/可信代理等安全边界配置。这些键不属于网页可编辑字段。其他部署项虽可从网页改，但变更影响服务器运行，应由管理员操作。

### 生效优先级

运行时字段优先级：**进程环境变量 → 网页保存值 → `.env` → 默认值**。部署/重启字段和构建字段优先级：**进程环境变量 → `.env` → 默认值**；网页编辑此类字段时更新 `.env`，不是立即运行时覆盖。若同一键已通过服务管理器、系统环境或启动脚本注入进程环境变量，网页值和 `.env` 都不会覆盖它，应修改真正的上游环境变量来源。

网页提供「恢复文件配置」，可移除运行时网页覆盖。手工编辑 `.env` 后，后台会检查并重载，也可点击「重载 `.env`」。格式错误时保留上一次成功的生效值；进程环境变量覆盖的字段会在页面标记。

### 网页设置分组

| 网页分组 | 主要内容 | 保存/生效方式 |
| --- | --- | --- |
| 审核 AI | 地址、模型、API Key、思考模式、推理强度、超时、请求次数 | 保存到 PostgreSQL；新审核任务生效。 |
| 资产检索 | 后台索引与只读查询、页面入口 | 页面入口即时生效，后台开关需重启。保留原配置键以兼容现有部署。 |
| 邮件通道 | SMTP 地址、端口、账号、密码、发件人、TLS 和超时 | 保存到 PostgreSQL；测试成功后供新通知使用。 |
| 通知策略 | 是否自动发送审核结果邮件 | 保存到 PostgreSQL；新审核任务生效。 |
| 通用文档解析服务 | 服务接口地址、访问 Token | 地址与 Token 成对保存后供后续解析使用，是 DOCX/XLSX/PDF/TXT 解析与 Office 预览的唯一链路。见下文「通用文档解析服务配置」。 |
| 审核与任务 | 上传限制、任务队列、检查项并发、ZIP 文件名编码、材料分类等 | 普通运行项供后续任务使用；标记需重启的项按页面提示处理。 |
| 部署参数 | 数据库、端口、目录、池大小、代理等 | 写入 `.env`；按页面提示重启或重新构建。 |

`.env.example` 是部署模板，不是要求每个变量都由人工重复填写的清单。网页可管理的字段保留在模板中，是为了部署默认值、离线恢复或进程环境覆盖；优先使用网页维护日常值。建议服务器保留一份受限权限的实际 `.env` 备份。

### 通用文档解析服务配置

「通用文档解析服务」分组提供 `DOCUMENT_SERVICE_URL`（服务接口地址）和 `DOCUMENT_SERVICE_TOKEN`（访问 Token，秘密字段），供平台通过 HTTP 调用独立文档解析服务。2026-12-12 切换后，这是 DOCX/XLSX/PDF/TXT 通用解析与 Office 预览的唯一链路：审核与复审材料解析（含解析子进程与懒加载）、Office 证据预览的 PDF 转换和资产文档索引构建都经它完成，解析上传、排队、接收与退避都计入调用方预算。本机 LibreOffice/Antiword/Office 参数已从设置页、加载器和 `.env.example` 移除，`ZIP_FILENAME_ENCODING` 属于「审核与任务」分组，本分组只保留服务两键；「本机文档工具检查」入口已随切换删除。

**同机自动接入**　使用 [容器初始化命令](../deploy/README.md) 安装时，后端读取 `DOCUMENT_SERVICE_DEFAULT_TOKEN` 并为 `http://document-service:8000` 提供文件层默认值。首次使用只需测试「已保存设置」。网页可覆盖或成对恢复。显式配置地址或 Token 的进程环境和后端配置文件禁用自动配对，缺少的一项不会从默认凭证补齐。详见[接入与换密](../deploy/operations.md#自动接入与换密)。

**配置与回退边界**：平台不再内置本机解析回退。没有生效的服务配置时材料解析不可用（新任务因缺配置结束并提示完成配置，登录修复、历史报告、原 PDF 与原件下载不受影响）；服务故障按错误分类上报（见下文「错误分类」），审核结束受影响任务、索引保留已发布快照、预览提示临时不可用，同一材料不因停服改用另一套解析结果，恢复后重新提交。新上传的 `.doc`、`.xls` 沿用预检确认及解包跳过；新版后缀伪装的旧格式由服务按实际格式返回 `415`，平台补充「实际为旧版 .doc/.xls，请另存为 .docx/.xlsx」提示；加密 OOXML 使用独立材料提示。历史资产索引把旧格式跳过记为覆盖缺口；历史证据预览遇旧格式返回 `409 unsupported_format`。平台逐文件发往服务。审核和证据预览先对识别出的账号清单执行既有脱敏规则，资产索引在读取前排除账号文件，并对其余入库文本过滤敏感表头。

- **服务地址**可直接在网页填写内网 HTTP 或 HTTPS 基址，无需预先在 `.env` 中配置。Windows 后端连接 WSL 的本机映射端口可填 `http://127.0.0.1:18000`，同一 Compose 网络可填 `http://document-service:8000`。HTTP 明文传输 Token 和文档，仅建议用于本机或可信内网。平台不会自动切换协议。
- 基址允许路径前缀和末尾斜杠，例如 `https://docs.internal/document/` 对应请求路径 `/document/v1/office/parse`。平台校验协议、主机和显式端口，拒绝 URL 凭证、查询、片段和有歧义的路径。请求仅连接经校验的内网或回环地址，禁用环境代理和重定向。
- 平台通过 `UPLOAD_DIR/.document-service-locks` 协调访问同一规范化服务基址的审核、索引、预览和连接测试，锁文件按规范化基址哈希分桶，同基址共用一把锁。各工作进程须能读写同一目录。锁按单次 HTTP 请求持有，等待计入原有超时预算。排查时看日志中的 `queued`（是否等待）、`queue_ms`（本地等待毫秒数）和 `upstream_retries`（已发出的上游重试次数）。探针返回 `unavailable` 且错误码为 `DOCUMENT_SERVICE_ADMISSION_UNAVAILABLE` 时，先检查上传卷是否可写、锁目录是否可用。
- **Token 配对**。在网页上仅切换 HTTP 和 HTTPS，如果规范化后的主机、实际端口和路径不变，Token 留空即可沿用有效的网页凭证。草稿测试不改动现有配置，保存时会将凭证与新基址一起加密绑定。切换协议时若省略端口，须注意 HTTPS 默认 443、HTTP 默认 80，实际端口改变需要新 Token。更换主机或路径同样需要新 Token。同一基址可以单独轮换 Token。
- **成对恢复**：对基址「恢复文件配置」会同时移除两个字段的网页覆盖，改用配套的部署配置；仅恢复 Token 时也校验其绑定基址等于当前基址。热重载换址时若绑定凭证未同时更新，保留上一次有效快照。
- **部署与文件层**：进程环境提供的地址与 Token 同层成对绑定，页面标记为部署配置且只读，网页提交改写锁定字段返回 `422`；仅锁定地址时可在该地址保存网页 Token。`.env` 提供的地址与 Token 按文件层成对绑定，网页可覆盖但仅在其绑定基址等于生效基址时可用；修改部署凭证应在部署配置中进行。
- **配对存储**：网页 Token 加密保存（依赖 `SETTINGS_ENCRYPTION_KEY`），并记录它绑定的规范化基址；页面只显示凭证配置状态和来源。数据库、设置响应、历史和日志都不含 Token 明文。
- **测试连接**：先查服务 `GET /health/ready`，再用合成 DOCX 验证 Token 与解析契约；测试来源可选「已保存设置」（默认）或「当前草稿」。草稿测试带同样的三个版本字段并只提交服务地址与 Token，后端在同一快照上校验版本并模拟保存，拒绝过期草稿；测试不保存修改，也不发送真实材料。结果状态为 `ok`、`not_configured`、`invalid_config`、`unreachable`、`timeout`、`auth_failed`、`unavailable`、`busy`、`protocol_error`；上游 `401` 为 `auth_failed`，平台管理员会话失效仍是平台自身的 `401`。该接口只接受 `probe=document_service`，省略或使用其他取值返回 `422`（旧本机工具探针已随切换删除）。
- **错误分类**：材料问题（超限、格式不支持、损坏、加密、无可提取文字、PDF 无文字层、结果超限、TXT 编码不支持——提示另存为 UTF-8）、单文件处理超时（保留来源与请求 ID）、配置或服务故障（无法连通、传输超时、鉴权错误、繁忙、依赖不可用、引擎异常、内部错误）及响应不符合约定（含服务有正文却无任何可定位证据块、坐标契约不符合）。各业务的失败语义：审核在配置或服务故障时结束受影响任务并保留已保存结论，材料级问题以文件旁提示和材料警告记录；资产文档索引在服务故障或工作进程失败时本次重建记 `failed`，已发布的可读快照（`ready`/`partial`）继续服务查询；证据预览映射为 `503 service_unavailable`/`503 service_configuration_error`、`502 service_response_invalid`/`502 preview_worker_failed` 和 `409 processing_timeout`。排查时同时记录平台请求标识（响应头 `x-request-id`）与文档服务请求标识（错误详情 `detail.request_id`）。
- **索引迁移与回填**：服务停摆或迁移后，资产文档索引用 `localinstall\runtime\python\python.exe backend\scripts\backfill_asset_indexes.py` 先预检；确认后加 `--apply` 创建索引任务，可附 `--system-id`、`--run-id`，失败重排加 `--retry-failed --apply`。重排只把 `failed` 状态重新排队（清除错误与租约），不覆盖已就绪或部分可用的索引，也不触碰在途认领；新协调器取得独占协调锁时回收旧认领。日常轮询只回收心跳超过该任务租约时限的认领（`ASSET_INDEX_TIMEOUT_SECONDS`，默认 1800 秒），工作进程完成时按自身租约释放。`WORD_PART_UNAVAILABLE`、`WORD_BLOCK_SKIPPED`、`PDF_TABLE_SKIPPED` 告警与缺档、旧格式跳过一样计入覆盖缺口并记入覆盖记录，已有可读快照不因覆盖不足被替换。详见 [资产检索 API 与接入说明](asset-search-api-guide.md)。
- **限额与部署**：平台客户端单文件上传 40 MiB，响应上限为解析 JSON 32 MiB、PDF 64 MiB，文件调用总时限 135 秒并受 `REVIEW_FILE_TIMEOUT - 5` 秒及调用方剩余预算约束。独立服务实例部署限额为单文件 40 MiB、300 页；服务通过 `DOCUMENT_CLIENT_TOKENS` 按应用配置独立凭证，平台 Token 应使用自己的令牌，与其他应用分开。仅对可重试的繁忙（`429 CALLER_BUSY`、`503 SERVICE_BUSY` 且 `retryable: true`）在剩余预算内随机退避 0.5–1.5 秒重试一次；部署轮换 Token 前先排空使用旧快照的任务，或在过渡期保留旧凭证。

联调与验收使用独立服务提交 `aa57d2e90b5ca59e0e9fdddeff802fe9744a1154`，本地 Linux 镜像 `document-processing-service:offline-review-aa57d2e90b5c`；镜像 `org.opencontainers.image.revision` 与该提交一致。该配置已通过真实平台设置 API 到镜像的端到端验收（结果记录见接入执行方案任务二）。接口契约、错误码与切换边界见[接入执行方案](superpowers/plans/2026-12-11-document-service-integration.md)。

## 服务器升级

1. 停服并备份 PostgreSQL、项目根目录 `.env` 及现有前端构建。发布文件包含最新迁移（当前为 `20261212_02`：`20261212_01` 为资产索引租约新增 `asset_indexes.lease_timeout_seconds` 列；`20261212_02` 将网页 ZIP 编码覆盖从 `document_tools` 移入 `review`，并清除已废弃的本机转换字段）。便携 Python 需要 `cryptography`，可用 `.\localinstall\runtime\python\python.exe -c "import cryptography"` 验证。Linux 容器部署的升级与首次初始化命令见 [deploy/README.md](../deploy/README.md)。
2. 覆盖应用文件和完整前端构建。在服务器项目根目录 `.env` 中设置安全随机生成的 32 字节 URL-safe Base64 `SETTINGS_ENCRYPTION_KEY`；也可以配置为后端进程环境变量，进程环境变量优先。该密钥在程序启动时读取，修改后必须重启后端。妥善备份并长期保留，变更密钥会导致 PostgreSQL 中已有的加密凭证无法解密。缺少密钥时页面不能保存新的 PostgreSQL 凭证覆盖。
3. 在项目根目录执行 `.\localinstall\runtime\python\python.exe -X utf8 .\backend\scripts\manage_database.py upgrade` 和 `check`，成功后执行 `.\project.bat --start`。
4. 打开 `/settings`，测试现有 AI 和 SMTP。测试邮件须显式填写允许的测试收件地址。设置页面可通过内网 HTTP 或 HTTPS 访问；凭证操作仍要求管理员登录、请求来自允许的内网网段并通过同源校验。

| 部署键 | 用途 |
| --- | --- |
| `SETTINGS_ALLOWED_CLIENT_CIDRS` | 可访问设置的网段，逗号分隔。未提供时允许回环和内网私有网段。 |
| `SETTINGS_TRUSTED_PROXY_CIDRS` | 可信代理网段，逗号分隔，默认回环。普通客户端的转发头不用于确认来源。 |
| `SETTINGS_ALLOWED_ORIGINS` | 允许提交设置的页面地址，空格分隔，写明方案、域名、端口。使用内网域名或 HTTPS 代理时按实际入口配置。 |
| `SETTINGS_TEST_RECIPIENTS` | 精确允许的测试收件地址，空格或逗号分隔。未配置时可测试 SMTP 登录。 |
| `SETTINGS_DIRECTORY_ROOTS` | 服务器允许的业务目录根路径，Windows 用分号分隔。 |

设置接口仅允许已登录的管理员从内网访问，提交请求需通过同源校验。设置页面允许使用内网 HTTP，不强制 HTTPS。AI、SMTP、数据库和代理的目标地址无需预登记，旧 `SETTINGS_ALLOWED_TARGETS` 已不再读取。服务仍校验地址格式和 DNS 解析。新增 AI 目标须使用 HTTPS（这是平台访问 AI 服务的外发连接要求，与浏览器访问设置页面的协议无关），更换地址时应同时填写匹配的凭证。

启动项保存成功后，页面显示待生效值。若端口或数据库配置导致启动失败，先停止服务，再由服务器运维人员用 `.env.settings-backup` 或上线前备份恢复 `.env`，核验数据库结构和端口后启动。切换数据库或目录前，需要预先迁移业务数据。`.env.settings-backup` 可能包含凭证，应与实际 `.env` 同等保护。

## API

设置写入、重载和测试使用 `application/json` 与页面同源的 `Origin`。通过生产前端调用时，代理按可信来源转发。设置响应不缓存。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/settings` | 返回七个分组、字段、来源、有效版本、文件版本、生效模式和重载状态。凭证仅标记是否已配置。 |
| `PATCH /api/settings/groups/{group}` | 按组保存。请求携带 `group_version`、`effective_version`、`file_version` 和 `changes`。每个字段使用 `{"action":"set","value":...}`，或 `{"action":"restore_file"}`。运行时值与部署值分开保存。 |
| `POST /api/settings/reload-env` | 传 `{}` 重载配置。无效文件使用上次成功值，并返回可展示的原因。 |
| `POST /api/settings/groups/{group}/test` | 指定 `mode` 为 `saved` 或 `draft`，草稿测试可带 `changes`。`recipient` 仅用于显式测试邮件。`document_tools` 组仅接受 `probe:"document_service"` 的文档服务探针，见上文「通用文档解析服务配置」。 |
| `GET /api/settings/history` | 支持 `group`、`offset`、`limit` 查询，返回 `items` 和 `total`。历史不包含凭证明文。 |

原 `asset_qa` 组只保留 `ASSET_QA_ENABLED` 和 `ASSET_QA_PAGE_ENABLED`。内置问答模型配置、密钥、并发参数与连接测试均已退出使用。

主要分组键为 `review_ai`、`asset_qa`、`mail`、`notifications`、`document_tools`、`review` 和 `deployment`。配置错误为 `422`，版本冲突为 `409`，来源不允许为 `403`。涉及凭证的测试只发送固定测试内容，不发送任何审核材料。

使用 OpenCode Go 时，服务地址填写 `https://opencode.ai/inference/go/openai/v1`。平台在连接测试及审核调用中自动添加 `x-opencode-session` 和标识平台的 `User-Agent`。`glm-5.3-flash` 可用 `enabled` 和 `low` 作为初始配置。地址 `https://opencode.ai/inference/openai/v1` 对应独立的按量计费接口，需要账户余额。

## 材料阅读与下载

平台已移除材料展示脱敏开关。升级后旧环境变量和已保存的 `MATERIAL_PRIVACY_REDACTION_ENABLED` 覆盖值均被忽略，无需改库或清理设置历史。新报告保存原值，报告导出、检查项、证据摘录、源文件预览和拓扑图不再受旧开关限制。已经写入历史报告的掩码无法还原。历史档案仍在且来源明确时，可从证据重新读取对应文件。

`EVIDENCE_MARKDOWN_ENABLED` 是后端部署参数，默认 `true`，修改后需重启进程或重建后端容器。设置为 `false` 后证据列表省略 `markdown_status` 与 `can_compare`，全部材料列表返回 `markdown_status=disabled` 和 `can_compare=false`，正文和复审材料对比接口返回 404，不影响 PDF、审核与索引。平台不持久化 Markdown。正文传给浏览器后即可保存。

只有完成改密的管理员会话可以读取。账号清单的密码处理、模型出站的凭据清理、工作簿概述的出站脱敏仍保留。路径规则只能识别部分敏感文件，普通材料中的明文也会随正文交付。请限制登录账号和档案备份的访问范围。
