# 任务三实施方案

以平台 `7f1def9` 和独立服务 `aa57d2e` 的 OpenAPI 为基线。任务三交付审核输入、资产文档索引和证据预览的接入及双跑结果。验收以同一材料得到可解释的审核结论、历史报告能回到对应原文为准。[总方案](2026-12-11-document-service-integration.md) · [服务契约](https://github.com/sunset2131/document-processing-service/blob/aa57d2e90b5ca59e0e9fdddeff802fe9744a1154/api/office-service.openapi.yaml)

## 第一轮 · 解析入口、配置和原件边界

### 1. 哪些调用共用解析与配置快照？

**现状。** `parse_file_bundle` 仅在 `parse-review` 或进程内审核中为 TXT 选择远端。`process_worker` 的 `parse` 分支显式关闭文档服务，资产索引走这个分支。复审通过初始目录解析和 `MaterialIndex.expand()` 按需扩展，`orchestrator` 已为 `TextServiceError` 保留失败上抛。证据 Office 转换仍走本机 LibreOffice。[审核入口](../../../backend/pipeline/orchestrator.py) · [文件解析](../../../backend/pipeline/doc_parser.py) · [材料索引](../../../backend/pipeline/material_index.py) · [工作进程](../../../backend/services/process_worker.py)

**决定。** 初审、复审、懒加载、目录回退和资产文件子进程都经 `parse_file_bundle`。`.docx`、`.xlsx`、`.pdf`、`.txt` 对每份待解析文件只取一次 `parse_document` 响应以构造全文和块，沿用默认关闭的 Markdown 和附件展开。ZIP 和正式来源名由平台持有，服务收到一个名为 `material.<ext>` 的文件。审核、索引各在启动时固定任务二的有效快照，索引的 `asset-documents` 和嵌套 `parse` 同样经 `OwnedProcess` 的 stdin 传递。一次预览的所有候选共用请求快照和截止时间。解析上传、排队、接收、退避均计入客户端预算，上限为 135 秒，并受 `REVIEW_FILE_TIMEOUT - 5`、父任务剩余时间约束。任务期间变更配置由下一任务或请求使用。[客户端](../../../backend/services/document_service_client.py) · [进程控制](../../../backend/services/process_control.py)

迁移期仅在 `DOCUMENT_SERVICE_URL` 与 `DOCUMENT_SERVICE_TOKEN` 都为空且无 `_DOCUMENT_SERVICE_CONFIG_INVALID` 时选择原本机链路，覆盖审核 TXT、Office/PDF 解析、资产子进程和 Office 预览。其余配置状态由任务二客户端校验。远端模式的故障走类型化结果，原 PDF 预览、报告和台账读取直接在平台完成。新上传的 `.doc`、`.xls` 沿用预检确认及解包跳过；历史索引在远端模式记覆盖缺口，历史预览提示旧格式。新版后缀伪装的文件由服务识别实际格式，对 `415 UNSUPPORTED_FORMAT` 可复用 `_detect_source_suffix` 的 OLE 流判断补充 `.doc`/`.xls` 提示。加密 OOXML 使用独立材料提示。[上传预检](../../../backend/services/review_upload_service.py) · [格式识别](../../../backend/pipeline/office_converter.py)

### 2. 原 ZIP 成员在哪一层校验和脱敏？

**现状。** 审核已在通用解析前执行 `sanitize_os_account_workbooks`，已识别的工作簿脱敏失败时会从审核工作区移除。证据选中成员与同名候选都调用 `sanitize_os_account_workbook_bytes`。资产索引按路径过滤 `账号|账户|口令|密码`，解析后再过滤敏感表头并清理文本。证据 HTTP 由 `AuthenticationMiddleware` 保护，`_load_run_item` 核验检查项属于该轮，`MATERIAL_PRIVACY_REDACTION_ENABLED` 启用时仅展示脱敏列表。[审核解包与脱敏](../../../backend/pipeline/archive_handler.py) · [证据读取](../../../backend/services/source_evidence.py) · [资产过滤](../../../backend/services/asset_documents.py) · [认证](../../../backend/auth_router.py)

**决定。** 重读原件只使用已授权或已认领轮次的 `ReviewTask.source_file_path`，在 `UPLOAD_DIR` 内解析 ZIP 路径。依既有编码修复和 ZIP/成员限额校验可信 `ZipInfo`，拒绝越界、加密或超限成员。按修复后的成员名调用 `account_filename`。审核复用脱敏工作区，证据每个候选和最终预览都使用既有脱敏器产物，失败给安全提示。资产索引在读取前同时应用现行敏感路径过滤和 `account_filename`，继续过滤敏感表头并清理入库文本。全局隐私开关在证据读取和外发前生效，账号脱敏在允许预览时仍执行。用合成密码检查出站请求、索引、报告与日志，越权调用和脱敏失败场景须验证零外发。[账号文件识别](../../../backend/services/material_workbooks.py)

## 第二轮 · 审核输入与故障判定

### 3. 哪些字段和结构决定审核与证据等价？

**现状。** `_document_record` 给全文构造 `file_name`、`path`、`content`、`file_time`、`file_time_candidates`、`content_time`、`content_time_candidates`、`content_time_ai_review`。`MaterialIndex` 用块的 `file_name`、`path`、`content`、`block_id`、`source_location`、`source_headers`、`source_columns` 与可选 `section` 做分类和检索。列元数据是从 1 开始的 `{column, header, value}`。唯一匹配的证据由 `ai_extractor` 写回 `source`、`source_block_id`、`source_location`。[记录和块](../../../backend/pipeline/doc_parser.py) · [检索](../../../backend/pipeline/material_index.py) · [字段来源](../../../backend/pipeline/ai_extractor.py)

**决定。** 适配器返回现有 `doc`、`blocks` 及类型化错误，使用平台命名、可确定的整包相对路径和原坐标生成稳定 `block_id`。保留现有位置键，校验适配所需坐标和父子块关系，坐标契约错误按响应无效上报。日期候选由 `_document_record` 和正文时间规则计算，文件修改时间优先用 ZIP 条目元数据。资产来源轮次及路径取候选清单的当前成员，复用按内容缓存的解析结果时同样按当前成员绑定。脱敏工作簿列坐标以供审核和预览的脱敏副本为准。

| 格式 | 适配与回归口径 |
| --- | --- |
| XLSX | 逐 `sheet`、`sheet_row`、A1 `cell_address` 重建 `sheet`/`row` 和列对齐，补齐中间空列，保留行号、合并范围、`0`、`False` 和公式缓存，合并区域非首格和无缓存位置留空。复用 `_looks_like_structured_header`、制表符拼接与工作表分隔，表头提示和列元数据用于检索块，正文只计原始行。`_structured_xlsx` 会读隐藏工作表、行和列，服务 `doc.text` 会省略隐藏工作表及行，因此全文与块均从结构树重建，保留隐藏单元格及服务的工作表、行标记。针对可能是日期、时间或时长的单元格，在同一份脱敏文件上做有界类型核对，使用 `data_only=True` 的实际类型及既有 `str(value)` 表示还原，覆盖 1900/1904 日期系统与公式日期，保留字面 ISO 字符串。 |
| DOCX | 还原 `paragraph`、`table`、`row` 和标题 `section`，按物理列及 `row_span`/`column_span` 展开兼容行，合并跨越全删行时按可见行延续，已删除单元格占位留空。保留 `block_index`、`word_part`、`word_table_path`、`word_textbox_path`、`word_xml_path`、`word_paragraph_xml_paths`，兼容序号与物理坐标各取其对应位置。保留插入、移入，排除删除和移出文字及已删除行、单元格，段落标记删除后用服务给出的合并段落及其原路径。页眉、页脚共享部件按首次引用计入，文本框按宿主位置计入。正文与检索块用同一套可见内容及既有的段落/单元格拼接方式，保留表头上下文。 |
| PDF | 用 `pdf_page` 的原页码及 `text` 子块行序重组页级文本，保留页块和页内行序与 `bbox`。另从 `table`/`table_row` 生成有页、表、行、列和表头的检索块，全文只汇总一次页文本。保留局部无文字层和跳过表格的警告。 |
| TXT | 沿用已接入的同响应全文与行校验、`_txt_blocks` 的原行号、制表符和表头重置规则。BM、S 外网备案模板的零字节占位继续按路径特判，其他空白或编码错误给文件提示。 |

标准工作簿模板识别、业务字段/行校验、拓扑图片提取、资产事实和台账投影走平台既有入口。附件仅保留服务返回的标记、坐标和告警，缺锚点时保留警告。[标准工作簿](../../../backend/services/workbook_extraction_service.py) · [工作簿审核](../../../backend/pipeline/workbook_review.py)

### 4. 哪些错误终止任务，哪些允许重试？

沿用客户端已校验的 HTTP 状态与错误码组合。解析子进程以 `{code, status, request_id}` 传递类型化失败，材料错误块另保留 `path`、`parse_error`、`parse_error_status` 和 `parse_error_hint`。审核上层保持初次解析和懒加载一致，任务失败沿用 `error_code`、安全 `error_message`，资产失败记录本次尝试，预览使用下文契约。可信请求 ID 沿现有 32 位小写十六进制校验传递。[错误分类](../../../backend/services/document_service_client.py) · [任务失败入口](../../../backend/services/review_task_runner.py)

| 结果 | 处理和重试 |
| --- | --- |
| 损坏、加密、实际格式不支持、超限或无可提取内容 | 关联文件和可用坐标，审核给材料警告，资产索引记录覆盖缺口，预览给对应输入提示。修正材料后重提。 |
| `504 DOCUMENT_PROCESSING_TIMEOUT` | 文件级处理超时，保留文件路径和请求 ID。单次调用到此结束，调整输入或预算后重提。 |
| `429 CALLER_BUSY`、`503 SERVICE_BUSY` | 只有上游 `retryable=true` 且有余量时，统一客户端退避 0.5–1.5 秒后最多重试一次。仍失败则结束本次任务、重建或预览，可在恢复后重提。 |
| 连接失败、上传/传输超时、服务依赖或引擎异常、服务内部异常 | 立即按服务故障结束该次操作，恢复后用原入口重试。`DOCUMENT_SERVICE_TIMEOUT` 与文件处理超时分别记录。 |
| 配置/鉴权、响应无效、工作进程失败 | 配置/鉴权提示检查地址与 Token，响应无效核对服务版本及请求 ID。退出码异常、缺失或截断的结果归为工作进程失败，父进程超时另报，定位并恢复后重提。 |

## 第三轮 · 文档索引与历史证据

### 5. 怎样发布完整候选并保护已发布索引？

**现状。** `source_archives` 在同系统同域回溯到最近初审，跳过人工确认轮次，`canonical_path` 以规范相对路径覆盖旧成员。`AssetRuntime` 有 `lease_token`、`heartbeat_at` 和认领锁，启动时会重排所有 `building` 行。`publish_documents` 在同一事务删旧块、写新块和词项，随后才根据错误或截断设 `partial`，写入期间也可能触及词项上限。外层通用失败会把 `documents_status` 置为 `failed`，文档补查据此停止读旧块。[候选生成](../../../backend/services/asset_documents.py) · [运行与租约](../../../backend/services/asset_runtime.py) · [现有发布](../../../backend/services/asset_index.py) · [文档补查](../../../backend/services/asset_answer.py)

**决定。** 从初审到目标轮次顺序生成候选清单，每个成员带 `source_run_id`、完整成员身份及规范路径。同路径新材料覆盖旧材料，复审未提交的路径继承旧来源。遇缺档或成员冲突时，只用缺口后已核验的档案生成部分候选。先确定路径归属，再判断解析资格，使新版失败时仍能解释对应缺口。覆盖清单记有块、材料错误、缺档、旧格式跳过、敏感排除和截断。已知敏感排除计入覆盖统计，旧格式及不可读取的成员记为缺口。发布判定前落实资产全量和单文件预算，并按拟发布块计算现有 20 MiB、10,000 块、200,000 词项上限。[索引限制](../../../backend/services/asset_documents.py) · [词项计算](../../../backend/services/asset_index.py)

- 新增或重建沿现有 PostgreSQL 单协调器、`begin_asset_write`、`lock_domain` 和 `lease_token`。认领、心跳、恢复、失败和提交按 `status` 与当前 token 做数据库条件更新。申领时写入心跳，工作进程按现有 5 秒周期续约。确认原协调器退出或心跳越过索引运行预算后才接管，正常停止按自己的 token 释放认领。子进程结果须验证退出码和工作目录中的完整 JSON。Windows 检查 Job 对嵌套解析的归属，Linux 补齐独立进程组的父进程退出联动，两端都演练超时、异常退出及后代进程和临时目录回收。[进程归属](../../../backend/services/process_control.py)
- 在短发布事务里重新核验 token、来源链与轮次存在性，再替换 `asset_document_blocks`、随块关联的 `asset_document_terms` 和 `coverage.documents`，同时写 `documents_status`、收束租约。查询按同一数据库快照读取可见状态与对应的块、词项。已有可用快照时只发布完整候选，失败或覆盖不足的尝试记录 `status=failed`、`error_code` 和独立尝试覆盖，既有 `documents_status` 和发布覆盖继续服务历史查询。过期 token 的结果直接丢弃。首次构建中，有可用块的文件级缺口可以发布 `partial`，无可用块且有缺口时标记失败。标准工作簿事实与台账使用各自的现有状态。
- 服务恢复后沿 `backfill_asset_indexes.py --apply --retry-failed` 按系统或轮次重排失败尝试，保护现有快照和在途认领。验收用两个独立 PostgreSQL 会话和真实子进程验证并发认领、心跳过期后重领、终止在解析中和删除旧块后提交前、DB 写失败及重复重试。外部读取只能看到提交前或提交后的完整版本，且可按原轮次查询。检查缺 ZIP、来源轮次删除、同路径覆盖、旧格式及达到词项上限等情形。[现有重排入口](../../../backend/scripts/backfill_asset_indexes.py)

### 6. 历史证据如何定位，前端如何处理结果？

**现状。** 轮次归属来自 `evidence_run_id`，老报告可沿 `base_run_id` 或 `force_pass_base_run_id` 查匹配项。当前显式轮次仅校验同系统，预览把保存的 `source` 降为文件名，列表状态判断会为同名候选做转换。`_build_item_evidence_preview` 已在转换前释放数据库会话。前端已解析 PDF 匹配头并用 `AbortController` 和版本号隔离切换，Blob 错误目前调用同步 `readError`，会绕过 JSON 错误正文。[历史解析](../../../backend/services/source_evidence.py) · [预览路由](../../../backend/main.py) · [抽屉](../../../frontend/src/components/report/EvidenceDrawer.vue)

**决定。** 列表只读报告、原轮次和档案可用性，`ready` 表示可发起预览。点击后由服务端核验登录、隐私、`run_id`/`item_id`/证据 ID、同系统同归一化域、可追溯的基准链和 ZIP 归属。优先使用已保存且可验证的 `evidence_run_id`，老数据沿实际复审基准链核对检查项、来源和原句，人工确认轮次追到它的基准。后续轮次的同名文件只供其自身证据使用。

具备可信整包相对路径时只选原轮次 ZIP 内唯一精确成员。历史短路径或仅有基本名时，在该 ZIP 中按解码后的基本名收集安全候选，使用保存原句唯一消歧。候选 PDF 正文和生成的 Office PDF 都在平台搜索。同一请求内每个候选最多转换一次，选中时复用 PDF，并用总预算约束候选扫描、转换和高亮。全部候选核验后，零命中或多命中同名候选给 `source_ambiguous`。无法完成候选核验时保留实际故障类别。唯一已确定的成员允许打开未命中的可读 PDF。[成员定位和高亮](../../../backend/services/source_evidence.py)

| 接口 | 前后端交付契约 |
| --- | --- |
| `GET /api/review-runs/{run_id}/items/{item_id}/evidence` | 保留 `run_id`、`item_id`、`item_name`、`evidences[]` 及行内 `id`、`field_name`、`value`、`source_file_name`、`evidence`、`evidence_run_id`、`status`。聚合页继续传检查项自身的 `run_id`，显示证据来源轮次及可预览状态。路径择定和来源权限均在服务端。 |
| `GET /api/review-runs/{run_id}/items/{item_id}/evidence/{evidence_id}/preview.pdf` | 保留 `200 application/pdf`、`X-Evidence-Preview-Status` 与 `X-Evidence-Matches`，后者为逗号分隔的 `page:x:y`，页码从 1 开始。`ready` 可按匹配点定位，`evidence_not_found` 或 `scanned_pdf_unsupported` 返回可读 PDF、空匹配及提示。远端模式的 Office 使用统一 `preview_pdf` 并关闭附件渲染，原 PDF 在平台读取和标注。 |
| 预览错误 | 保留原 `detail.code`/`detail.message` 结构，轮次、检查项或证据不存在用 404，`privacy_redacted`、`archive_missing`、`source_missing`、`source_ambiguous`、`unsupported_format`、`conversion_failed` 等沿用 409，另用 409 `processing_timeout` 提示文件处理超时。文档服务暂不可用用 503 `service_unavailable`，配置或上游鉴权问题用 503 `service_configuration_error`，无效响应或 worker 异常用 502 `service_response_invalid` 或 `preview_worker_failed`，可带安全 `detail.request_id` 供排查。平台 401/403 继续走登录处理，平台 429 `HEAVY_REQUEST_BUSY` 沿 `Retry-After` 提示。 |

`fetchEvidencePreview` 在 Blob 错误上解码 JSON `detail`，复用 `readBlobError` 的行为并取得稳定错误码。`EvidenceDrawer` 保留摘录和报告访问，对 429/暂不可用提供当前证据的手动重试，对配置或响应错误提示联系管理员，对旧格式、原件缺失和歧义显示各自原因。切换行、切换检查项或轮次、关闭、卸载时取消旧请求和释放对象 URL，清空来源标题、匹配点、提示和旧 PDF，仅当前 `(run_id, item_id, evidence_id)` 的响应可以更新状态。验收历史、复审、人工确认、聚合视图及快速切换时的延迟成功和错误响应。原 ZIP 随轮次保留，原文访问使用现有授权证据预览，报告仍能导出。[前端请求](../../../frontend/src/api/index.js) · [错误处理](../../../frontend/src/lib/format.js)

## 第四轮 · 双跑门槛与交接

1. **固定可比较的输入。** 用同一份脱敏 ZIP 清单和内容校验和，在独立 PostgreSQL 和上传目录上从相同基准跑本地空配置与固定服务镜像。固定规则、审核域、轮次起点、时区和模型响应或确定性规则输入，关闭通知。字段与原句命中以两支真实解析产物核对，实时模型另记波动。首审和相同变更包的复审均走实际工作进程，再读取历史证据和资产索引。
2. **逐样本复核。** 两份 Samuel 包全量，补 F058 的 68 行和 2 个附件标记（一个缺锚点告警）、F157 大 DOCX、F042 268 页大 PDF，以及无文本层、真旧格式与伪装后缀、TXT 占位和编码、账号脱敏失败、Excel 隐藏/日期/合并、Word 页眉页脚/文本框/修订/合并行列。用历史对照的 4,508 个 Excel 行坐标、76 行显示差异（38 行日期时间、38 行拼接）、7,906 个 Word 正文段落坐标逐项复核，另核对 Word 表格和附加文本。历史数值为对照起点，本次计数来自实际运行。[历史解析对照](../../../outputs/office-parser-comparison-2026-12-11.md)
3. **测量与判定。** 按匿名包、文件和检查项记录解析成功/警告/失败、关键字段命中及原坐标、标准工作簿校验、分数和规则结论、来源轮次、PDF 高亮和无命中的可打开率。正常、停服、恢复和配置轮换均测端到端与阶段耗时、队列等待、过载/重试次数和容器内存峰值，记录实测并发配比及本轮 40 MiB/300 页配置。停服时历史报告、原 PDF 与已发布索引可读，远端失败有具体状态，恢复后可通过原入口完成。输出脱敏汇总与差异归因，关键字段、分数、规则结论、来源、标准清单的未解释差异以及隐私、历史读取或索引原子性失败都阻断交付。

实施顺序为后端适配/工作进程、索引发布和证据接口、证据界面、独立验收、实测文档。GPT-6.2 Sol Max 负责后端实现及独立验收，结合既有审核、证据和 PostgreSQL 索引回归单独复核双跑及故障矩阵。Pi DeepSeek V4.1 Flash 1017 Max 按 HTTP 契约负责证据界面、切换竞态验证及前端构建。Pi GLM-5.3-Flash Max 依据实测更新接口与运维文档。主代理审查实现、回归和差异清单并判定交付。Linux 容器部署、正式切换、旧本地 Office 参数与依赖清理由任务四负责。[审核回归](../../../backend/tests/test_review_tasks.py) · [证据回归](../../../backend/tests/test_source_evidence.py) · [PostgreSQL 回归](../../../backend/tests/test_asset_qa_postgresql.py)
