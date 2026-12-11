# 资产检索与有据问答：后端及前端接入

2026-11-06：索引投影版本升级为 `6`，将资产表“证书清单”纳入检索；历史索引在后台逐个升级，不重审、不重新解析原文件。证书类型使用 `kind=certificate`，且私钥仅索引文件路径字段，不处理私钥内容。

## 字段语义与自然回答（2026-10-21，当前约定）

- 主流程由 AI 理解整句和字段语义，不再按某一句中文触发固定分类。每问提供有界真实字段目录（field_id、原名、工作表、类别和一个非敏感样例），让模型选择字段编号、条件及多字段 OR；fields 工具可读取更完整目录。字段编号由后端生成和核验，不允许模型编 SQL。原字段名方式兼容。
- 目录默认展示160项，fields最多400项，目录最多扫描10000条登记，超限明确标记截断；模型预览仍有界。字符串 eq/contains/empty 条件由参数化 SQL 在分页截断前执行，减少“匹配行在后面所以查不到”；纯数字 gte/lte 仍在有界候选集合内执行，不猜单位。没有真实字段或无效编号报查询错误，不伪装未命中。
- 厂商检索新增内部 vendor 条件，精确匹配真正的厂商/供应商/维保字段，统一空格和全半角括号，不从备注、联系人电话列推断厂商。投影版本 **5** 自动从保存快照补厂商检索键；版本 **6** 将证书清单纳入检索。历史索引在后台逐个升级，不重审、不删除旧回答。
- 全局交维查询使用审核记录，不要求系统名、IP或已就绪的资产索引；通过表示所选范围内各域最新审核都通过，任一域未通过则系统未通过，不代表完整历史从未通过。一次问通过/未通过可查询两类，空上轮集合不限制显式全局问题；“这些系统”继续沿用集合，用户显式 scope 始终是硬范围。仍限制一次最多50个系统，超出提示缩小范围。
- AI 可直接写带来源引用的自然中文，不必每句拼模板；自行选择是否展示表格及列，表格行和数字仍由程序提供。每段校验结果/记录/字段引用，检查明显无依据的英文实体、数字、命令路径及越出引用的已知系统；失败保留原结果并警告。此校验不是完整事实证明，不能保证自动识别所有中文关系误述；禁止常识补全、厂商/维保角色混淆、从当前未通过推断历史从未通过。
- `result.presentation.values_verified` 表示引用结构及关键取值校验通过，不表示每句话的语义经过形式化证明。原 answer/tables/sources/warnings 和轮询路径兼容，前端不需改调用；旧模板方式继续接受，tables允许为空。
- 关键词仅在 AI 不可用时兜底明确问题，不覆盖正常语义规划。厂商兜底只匹配当前允许台账内已登记的厂商名，不从问句正则截取公司名，避免把“哪些业务的操作系统是”等前缀当作厂商。仍有并发、工具、模型及时间预算；没有为每一句换问法新增规则。服务失败必须保留异常提示，不能说“资料没有”。
- 回归测试见 `backend/tests/test_asset_semantics.py`。实际模型测试使用临时夹具库，需显式执行 `localinstall\runtime\python\python.exe -B -X utf8 backend\tests\asset_semantic_live_check.py --run`，会调用实际配置模型并产生费用，不写业务库；明细默认输出 `outputs/asset-semantic-live-check.json`。
- 验证范围包括公司/维保商反查、全局交维通过及未通过的多种表达、系统介绍、IP中间件、负责人、CPU条件、账号、日志以及不存在的程序。实际模型脚本分别统计取数断言和语义化展示：取数成功不等于每次都生成自然说明，引用不合格时仍会安全回退。自动化另覆盖错误字段、千行后的命中、多字段OR、硬范围、模型故障及无依据命令/系统推断的拦截。

## 语义化说明与按需表格（2026-10-21）

- AI 在现有最后一次 finish 响应中选择简短段落、是否输出表格、展示哪些原字段。解释/介绍问题优先回答含义；列表、比较类问题按需带表格。不再必须用“找到多少条登记”作为正文；内部分类汇总转换为中文。
- 模型可返回自然段落和引用，也兼容段落模板及取值绑定；不接受模型生成的表格行。非法来源、未选中的结果、未知/敏感字段或错误格式回退到原查询结果并带 `ASSET_PRESENTATION_INVALID`。这校验引用和值，不代表程序能自动证明所有自然语言关系正确；厂商解释仍要求模型核对同一条登记的厂商与产品字段。
- 新增内部只读 overview 工具，限定一个系统，读取资产表“系统信息”的基本信息片段及各类别资产登记。尊重 scope、历史轮次及材料域，条数是登记数，不是去重后的设备数量。没有基本信息时带 `SYSTEM_DESCRIPTION_UNAVAILABLE`，只概括资产部署情况，不按系统名猜业务用途。
- 台账投影升级到 **4**，后台逐个从已保存工作簿快照重建，无需重新审核、重新上传或新增 schema revision；保留旧回答，索引变化通过 source_state 提示。系统信息来自已有 summary_input，不重新使用 AI 生成的资产概述作为事实；未保留原行号的历史片段 row_number=null。
- 问题 GET 路径、轮询及 result.answer/tables/sources 不变。可选 `result.presentation={"mode":"text|text_and_tables","values_verified":true}` 表示采用了可核验取值的呈现方案，不是新增任务状态。`tables=[]` 是正常的纯文字回答，不应当提示“查询无结果”；来源和 warnings 仍独立展示。现有前端已支持，无需改调用。
- 此次无额外固定模型调用，仍共享原来的总调用/工具/时间预算。模型不可用、预算用尽或返回旧格式时保留确定性结果；不保证每次都能生成语义化说明。新提问使用新逻辑，已经保存的回答不会自动重新生成。
- 确定性检索 GET `/api/asset-search` 的可选 kind 增加 `system`（系统基本信息），其他值保持兼容。

## 共享会话与长期保存（2026-10-20，当前约定）

对话、问题、回答快照和查询过程均保存在 PostgreSQL，所有内网使用者可以查看、续聊、停止和删除。没有按用户隔离，也没有会话过期或定期删除；旧库中仍存在的会话全部保留并转为共享，已经清理的数据不能恢复。队列及执行超时仍生效，不等于删除历史。

| 方法与路径 | 请求及返回 |
| --- | --- |
| GET `/api/asset-qa/conversations?offset=0&limit=20` | 共享列表，按 updated_at、conversation_id 倒序；limit 最大 100；返回 items/total/offset/limit，每项包含 conversation_id/title/created_at/updated_at/question_count/active_question_id，不携带完整回答 |
| POST `/api/asset-qa/conversations` | 原 scope 请求不变；返回 conversation_id/title/created_at/updated_at/scope，兼容字段 access_token、expires_at 均为 null |
| GET `/api/asset-qa/conversations/{id}?offset=0&limit=20&metadata_only=true` | 返回会话元数据、scope、questions/total/offset/limit。问题倒序分页；metadata_only 省略回答与过程内容（result、progress 为 null），需要时用问题 GET 加载详情 |
| DELETE `/api/asset-qa/conversations/{id}` | 整段删除会话及问题、回答、过程，成功 204，无响应体；重复删除也为 204。不删除材料、系统、审核报告或索引 |

- 所有会话/问题接口均不要求令牌；旧 `X-Asset-Conversation-Token` 请求头继续接受但忽略。这不是身份认证，必须限制可信内网访问；公网或跨租户部署前应另加认证授权。
- title 来自首个脱敏问题的前 40 字，空会话为“新对话”；updated_at 在提问、完成或取消时更新。创建空对话不自动提交问题。
- 删除前必须二次确认，提醒所有人都会失去该对话。有 queued/retrieving/generating 问题时返回 409 ASSET_CONVERSATION_BUSY 和 question_id，先停止问题再删除。删除与提交由同一数据库锁串行化，不允许删除后迟到的后台结果重新创建会话。
- 同一会话只能处理一个问题；他人正在提问时提交返回 409，前端加载该活动问题并跟踪，不自动重复发问。不同会话仍受独立问答并发/队列限制。
- 前端列表来自数据库，浏览器仅保存选中会话 ID，不存完整历史或令牌。当前页可见时列表每 15 秒刷新、空闲会话元数据每 5 秒刷新；活动问题按 poll_after_ms 轮询。会话被他人删除后 GET 为 404，清空当前视图并刷新列表。
- `GET /api/asset-qa/questions/{id}` 的历史 result 新增 source_state：available（来源可核验）、changed（材料/索引变化）、deleted（来源系统/轮次已删除）、unknown（旧记录缺少完整来源版本）。后三种同时返回 warnings，但保留当时 answer/tables/sources；表格、候选、引用分页仍读取该快照，不重新调用 AI。引用详情也返回 source_state。
- 继续确认旧候选仍校验当前来源，失效返回 409 ASSET_CANDIDATE_EXPIRED，不能把历史快照当作最新资产。来源状态读取时计算，不改写原回答。
- 共享会话表由历史迁移 `20261020_02` 引入。部署当前版本请按下文步骤升级至发布包的迁移头。旧 TTL 和保留天数配置不再控制共享会话。

## 实时查询过程与滚动展示（2026-10-20）

保持原会话、提交和问题 GET 轮询接口，不增加 SSE/WebSocket。`GET /api/asset-qa/questions/{id}`、会话历史各问题及取消响应新增顶层 `progress`，与最终 `result.progress`（交维进度数据）不同，不能混用：

```json
{"progress":{"stage":"retrieving","elapsed_ms":3820,"events":[{"seq":1,"stage":"started","message":"开始处理，正在读取允许查询的材料范围。","elapsed_ms":0},{"seq":2,"stage":"planning","message":"正在理解问题并选择查询工具。","elapsed_ms":15},{"seq":3,"stage":"tool_started","message":"正在检索资产台账。","elapsed_ms":3000}]}}
```

- 过程在后台执行时逐步保存，前端按 `poll_after_ms`（通常 1000ms）轮询即可读取，不必等最终回答。每次返回当前完整事件列表，按 seq 替换/去重，不能重复追加全量列表。
- events 最多 64 个执行事件及 1 个终态事件；seq 单调递增但不要求连续。stage 可为 started/planning/reviewing/replay/tool_started/tool_finished/details/assembling/fallback/tool_error 及任务终态。processing_events 同时保存在结果快照中，前端优先使用顶层 progress。
- elapsed_ms 是真实经过时间，不是预计剩余时间或完成百分比。阶段文本来自真实执行节点的固定说明，工具完成数量来自实际结果，不包含模型内部思考、SQL、凭据、原文或自由生成的推理。
- 取消后的迟到事件不再写入；失败、中断、取消保留已有记录并显示终态。旧记录没有事件时 events=[]，不补造执行历史。
- 前端在回答上方增加较矮的“查询过程”区域，处理中展开并自动滚动；用户上滚时暂停跟随。结束后默认折叠，可以展开查看记录，仍保留停止按钮。
- 最终正文在后端回答完成后通过轮询一次返回，页面逐步展开文字仅为展示动画，**不是供应商 token 流式输出**。历史回答直接展示，支持“显示完整回答”和减少动态效果的系统设置。表格、来源无需等文字动画结束。
- 无 schema 变更、额外依赖或额外 AI 调用；同步后重启后端，前端需重新构建及同步静态文件。

## 查询工具版变更（2026-10-20）

问答不再主要使用“关键词→固定类别”路由。实际流程是：审核保存工作簿快照→后台生成 PostgreSQL 台账投影及关联键→AI 调用只读工具→后端筛选/关联/统计→AI 根据结果选择后续查询和最终展示字段→后端回填事实值及来源。原审核、信息提取与报告接口不变。

- 工具支持查看字段、筛选登记、查询关联、分组统计、读取来源、查询审核进度。负责人姓名可反查系统，程序名称可反查系统/主机，结果集合可以继续查进度。无需先选系统或 IP。
- 工具使用 JSON 参数及参数化 SQL，不执行模型生成的 SQL/Shell。原字段筛选支持 eq/contains/empty/gte/lte；数值比较仅适用于纯数字，`8核`、`16GB` 等不猜单位，原文可等值筛选。
- 每个问题最多 8 次工具执行，每批最多 4 个；每次登记结果最多 1000 行。字符串字段条件在数据库筛选后截断，数字比较在有界候选中校验；候选超限提示截断，不能将部分集合统计称为全部系统统计。关联最多检查 200 条来源行，进度最多 50 个系统。模型预览每个结果最多 30 行，不让模型自行对预览计数。
- 默认模型总调用预算仍为 3 次，可用 `ASSET_QA_MAX_MODEL_CALLS` 调整至 1—6，工具规划、最终字段选择、手册补查共享预算；默认整问 120 秒。达到预算返回已完成部分和警告，不无限循环。上游限额仍与审核账号共享。
- `previous` 代表上次结果集合，优先重放最多 4 个依赖完整的查询条件以读取新材料；较长链只保留系统集合。材料更新可能改变重放后的集合，返回的轮次/来源以本次实际结果为准。空集合不解释成全部系统。会话/请求中的 scope 是硬范围，模型的 all 不解除它。
- `result.query_steps` 为可选新增字段，记录已执行工具的 id/tool/rows/systems/truncated/warnings；工具参数错误可能缺少计数字段。这是完成后的查询记录，不是流式进度或百分比。执行中的可读进度使用顶层 `progress`，见文首。现有 `tables/sources/progress/warnings` 兼容，分页和引用照旧使用。
- `progress` 的各域条目增加 system_id/system_name，前端展示多系统进度时带上名称，列表 key 使用系统+域+轮次。不得只按域分组而混淆系统。
- 查询投影版本升级为 3，增加来源负责人字段的精确检索键。现有索引在后台重建台账，不重审、不重新解析已完成文档；尚未建索引的历史轮次仍需原 backfill 脚本。无额外 schema revision、新依赖或中间件。
- 前端修复轮询更新非响应式原始对象的问题，轮询现在更新 Vue 列表中的响应式对象；任务完成后无需重进页面。前端仍使用下文的会话/提交/轮询 API，不需要自己规划工具或查询数据库。

### 两个反向查询示例

`陈志远是什么系统的负责人？` → 工具按 person=陈志远 查询实际负责人/主管/联系人字段的精确键 → 返回对应系统、层级及台账来源。不能按姓名子串匹配，也不能从备注碰巧出现的姓名推断负责人。

`有哪些系统存在Nginx？` → 工具筛选 kind=middleware,name=Nginx → 按系统分组 → 返回系统列表及登记数量；继续问 `这些系统哪些没通过？` → 查询这一结果集合的各域最新审核结论，不转查其他系统。

## 最新聊天版变更（2026-10-20）

- AI 理解问题并生成最多 8 个白名单查询，支持同时询问归属、中间件、账号、主管、数据库、磁盘、接口及交维进度；程序取数和校验来源，不执行模型 SQL/Shell。摘要允许模型选择台账字段，但实际值由程序从来源回填。模型故障使用明确可识别问题降级，未知问题需要澄清，不用主机配置代答。
- “这个系统有哪些主机/用户”解除上轮 IP 限制；“这台主机”继续限定 IP。多系统同 IP 的多主题分别查全，不因第一个子查询结果而错误缩小后续范围。
- 用户规划与已剔除密码的 OS 账号表加入 user 分类；密码、密钥仍不能查询。主管只来自系统级登记时必须标注适用范围。
- 台账投影按代码中的 `INDEX_VERSION` 更新。重建台账投影时保留审核和已发布文档，旧回答可继续查询，来源变化会显示警告。未建索引的历史轮次需显式回填。
- 会话 GET 包含 total，questions 各项包含脱敏 question；按时间倒序分页，支持继续加载更早历史。共享会话不校验令牌。
- 新建对话不删除旧会话、不取消旧任务；切换与刷新从服务端取状态，迟到响应不得写入其他会话。全局历史来自数据库，长期保留至人工删除。
- 前端移除精准检索页与整块筛选区域，只有历史列表、新建对话和聊天窗口。表格使用返回 title，分页使用实际 id；不要假定 id 恒等于 assets。原精准检索接口仍兼容，kind 新增 user。
- ASSET_PLAN_UNAVAILABLE 表示规划不可用后的明确问题降级；ASSET_PRESENTATION_UNAVAILABLE 表示摘要不可用但事实表格已保留。上游共用额度仍可能限流。

本功能提供单窗口资产助手，带新建对话与所有使用者共享的历史对话；页面移除精准查询入口，其接口为既有调用方保留。原审核、清单、进度接口保持兼容；返回的是材料登记信息，不是实时 CMDB 探测结果，不执行命令。

## 1. 部署与开启

要求 PostgreSQL 15 与当前便携运行时；没有新增第三方 Python 依赖，无需 Redis、向量库或 PostgreSQL 扩展。

1. 停止 project 服务，先按组织流程使用 `pg_dump` 备份 PostgreSQL。不要用复制 SQLite 文件代替 PostgreSQL 备份。
2. 同步 backend（包含全部 Alembic revision 及对应的 `.sql` 文件）及文档；前端重新构建并同步静态文件。
3. 执行 `localinstall\runtime\python\python.exe backend\scripts\manage_database.py upgrade`，升级至发布包的迁移头（本版为 `20261212_01`，含资产索引租约时限列）。确认命令输出 `PostgreSQL schema: OK` 后启动后端。
4. 实际 `.env` 增加 `ASSET_QA_ENABLED=true`。复杂问法/手册补查需另配 `ASSET_QA_AI_BASE_URL`、`ASSET_QA_AI_API_KEY`、`ASSET_QA_AI_MODEL`；不自动使用审核密钥。未配置模型时，确定性查询、台账追问及进度查询仍可用，手册补查会提示不可用。
5. 历史数据先预检：`localinstall\runtime\python\python.exe backend\scripts\backfill_asset_indexes.py`。确认后加 `--apply` 创建索引任务，可附 `--system-id 9` 或 `--run-id 35`。失败索引可加 `--retry-failed --apply` 重排：仅把 `failed` 状态重新排队（清除错误与租约），不覆盖已就绪或部分可用的索引，也不触碰在途认领。脚本本身不调用 AI、不重审、不发邮件。
   查看所有历史轮次（包含尚未创建索引记录的轮次）可运行 `localinstall\runtime\python\python.exe backend\scripts\list_asset_indexes.py`；支持 `--system-id 9`、`--domain B|M|S|S-OS` 和 `--json`。该脚本只读，不会创建或重排索引。
6. 用原 `project.bat` 启动。仍只运行一个 API 协调器，不能通过增加 Uvicorn workers 提高问答并发。历史索引只有显式 apply 才创建；启用后的新审核和人工确认通过会自动排队索引。

默认：8 个问答执行槽（可调 1—32）、32 个排队问题、排队 30 秒、执行总预算 120 秒、单模型调用 60 秒、单问题默认最多 3 次模型调用（可调 1—6）。正常问答由 AI 生成工具调用并根据查询结果继续处理；补查文档和最终字段选择共享剩余调用预算，不无限重试。并发独立于审核的 3 个模型槽及说明生成槽；上游同账号配额、网络和同机硬件仍共享。服务器数据库还需为检索独立连接池预留 2 条连接。

资产问答思考参数独立配置：`ASSET_QA_AI_THINKING_TYPE=enabled`、`ASSET_QA_AI_REASONING_EFFORT=low`，默认开启轻度思考，不继承审核的 `AI_THINKING_TYPE/AI_REASONING_EFFORT`。当前 GLM 可按需改为 high/max，提高强度可能增加延迟且仍受问答超时约束。供应商不支持某项时将该项留空，对应参数不发送；两项都留空使用服务端默认。变更后需重启后端，不改变前端接口，不展示模型内部思考。

文档索引独立单消费者，文件解析在受控子进程执行；配置文档解析服务后同样经子进程走服务。整体索引默认 1800 秒，单文件遵循 `REVIEW_FILE_TIMEOUT`。不会在 HTTP 事件循环解析压缩包。索引失败保留已发布的台账结果，文档状态失败不阻塞台账问答。文档块、词项和覆盖记录在同一事务内替换，读取方按同一快照看到替换前或替换后的完整版本。服务故障或覆盖不足（缺档、旧格式跳过及 `WORD_PART_UNAVAILABLE`、`WORD_BLOCK_SKIPPED`、`PDF_TABLE_SKIPPED` 告警）时本次尝试记 `failed` 并保留既有可读快照（`ready`/`partial`）；首次构建中存在可用块时允许发布 `partial`。服务解析任务在启动时固定当时的设置快照，期间改配置不影响在途索引。

## 2. 确定性检索，不用 AI

`GET /api/asset-search?query=10.252.10.11&kind=middleware&offset=0&limit=50`

参数：

| 字段 | 说明 |
| --- | --- |
| query | IP 精确匹配；也支持登记名称、系统原名/展示名精确查询；最长 255 字符 |
| system_id | 可选，限定系统；系统详情中建议传入 |
| review_domain | all（默认）/B/M/S/S-OS，S-OS 表示 S 域 OS纳管 |
| run_id | 可选历史轮次，必须同时指定 system_id，不能与 review_domain 冲突 |
| kind | host/middleware/database/disk/interface/container/certificate/asset/owner/user/system，可不传；certificate 是证书清单登记，owner 是系统级运维层级登记，user 是非敏感账号登记，system 是系统基本信息 |
| offset/limit | 默认 0/50，limit 最大 200 |

返回 `items,total,offset,limit,index_state`，IP 查询另返回 `warnings,truncated`。每项包括 `id,kind,name,system_id,system_name,review_domain,review_run_id,index_id,values,source`。values 保留资产表原字段名称和单位，不让模型改写。IP 可以通过同系统唯一主机名关联中间件“服务器”列。

`GET /api/systems/{id}/asset-index` 返回各域 `review_run_id,assets_status,documents_status,coverage,error_code`。轮次尚未创建索引时显示 pending，不把旧轮次当当前；assets/documents 的 ready/partial/pending/failed 分开展示。coverage 中 workbooks 可说明 inherited/stale 是否可用，documents 中包含失败/截断信息。

## 3. 会话与问题提交

### 创建会话

`POST /api/asset-qa/conversations`

```json
{"system_id":9,"review_domain":"all"}
```

全局查询传 `{}`；历史查询可传 `{"system_id":9,"run_ids":[35]}`。每个域最多一个历史轮次。返回 201：

```json
{"conversation_id":"…","title":"新对话","created_at":"2026-10-20T12:00:00Z","updated_at":"2026-10-20T12:00:00Z","access_token":null,"expires_at":null,"scope":{"system_id":9,"review_domain":"all"}}
```

后续接口无需令牌；旧请求头接受但忽略。所有人可查看和续聊，公网/跨租户部署须先补认证授权。

前端优先使用当前同源 `/api` 代理。新增接口没有自动放开跨域；外部站点直连时，需要由部署方配置可信 Origin 的 CORS，不要配置任意来源免鉴权访问。

### 提交问题

`POST /api/asset-qa/conversations/{conversation_id}/questions`

```json
{"client_request_id":"前端生成的UUID","question":"请问10.252.10.11有什么中间件？"}
```

返回 202：`question_id,conversation_id,status,created_at,started_at,finished_at,poll_after_ms,error_code,result`。立即取得 question_id 后开始轮询，不能把 202 当作已生成答案。

- question 最长 2000 字符；client_request_id 长 1—128。
- 相同会话中相同请求 ID 与内容重试返回原问题；内容不同返回 409。
- 同会话 queued/retrieving/generating 时新提问返回 409 `ASSET_CONVERSATION_BUSY` 和活动 question_id；不同会话并发。
- 可在问题中传 scope 显式改变范围，结构同创建会话；这会清除原会话对象上下文。
- 显式 scope 同时成为该会话后续问题的默认范围；回到全局范围请传 `scope:{"review_domain":"all"}`，历史查询结束后也需显式清除原范围。
- 用户自然语言明确切换 IP/系统时重新确认关联，不得由前端把旧主机的程序选择直接复用到新主机。

### 查询状态

`GET /api/asset-qa/questions/{question_id}`

状态为 queued/retrieving/generating/succeeded/needs_clarification/failed/cancelled。当前首版主要报告 queued 和 retrieving，不保证一定经过 generating；轮询按 poll_after_ms 建议，避免高频刷新。生成中不返回假百分比。

终态 result 的公共字段：

| 字段 | 用法 |
| --- | --- |
| answer / answer_status | 简短回答及是否可用，不从文字中解析业务数据 |
| tables | id、title、columns（key/label）、rows、total、has_more；默认只内联前 50 行；多查询有多个表格，id 为不透明值 |
| sources | 引用 ID、系统、材料域、目标轮次、来源轮次、文件、sheet/row_number 或 location；台账引用含原始登记 values |
| missing_fields | 明确未填写的台账字段，不代表手册全文一定没有 |
| ambiguities | 系统/主机/程序候选，内联最多 20 个 |
| conflicts | 不同域台账同字段差异，不自动选上传较晚者 |
| warnings | 解析不足、手册补查失败、结果截断等 |
| scope / index_state | 实际查询范围、固定来源版本和数据就绪情况 |
| supplements | 仅手册补查时返回，field/value/source_id/applicability（host 或 system_unconfirmed） |
| progress | 进度查询的分域状态、统计、未通过项、整改及预警 |
| source_state | available/changed/deleted/unknown，描述历史回答来源是否仍可核验；来源失效不隐藏回答快照 |
| presentation | 可选，mode=text/text_and_tables，values_verified=true；按语义组织说明和表格，tables 允许为空 |

表格示例：

```json
{"id":"assets","columns":[{"key":"system_name","label":"系统"},{"key":"review_domain","label":"材料域"},{"key":"name","label":"名称"},{"key":"端口","label":"端口"}],"rows":[{"system_name":"甲系统","review_domain":"B","name":"Nginx","端口":80,"fact_id":"123"}],"total":1,"has_more":false}
```

前端自行按 system_id/域分组和设计样式。端口可为数字或字符串，空字段为 null，不强制转数值。命令按原文展示和复制，绝不执行；Markdown/文本需安全渲染，不信任 HTML。

## 4. 连续追问与澄清

同一会话继续提交：`{"client_request_id":"新的UUID","question":"Nginx启动命令是什么？日志在哪里？"}`。

后端优先查中间件同一行的启动命令、停止命令、日志路径等。空字段才在相同系统/域的有效文档中补查。手册与有效台账冲突时台账优先；未绑定主机的手册说明必须标记 system_unconfirmed。查不到不套用 `systemctl` 或默认日志路径。

例如“10.252.10.11 有什么中间件”：AI 生成计划 → 选择各域最新有效索引 → 精确匹配 IP 或同系统无歧义主机名 → 返回名称、端口、来源及说明。不每次解压 ZIP。后续问启动命令/日志时先读相同登记行，空字段才检索文档。

一个 IP 命中多个系统，第一问正常 succeeded、表格按系统/域带标识，同时可带 ambiguities；**有候选不等于必须立刻让用户选择**。后续单数追问无法定位才返回 needs_clarification。

确认候选仍调用提交问题接口，但使用新 client_request_id：

```json
{"client_request_id":"新的UUID","reply_to_question_id":"原问题ID","candidate_id":"原问题返回的候选ID"}
```

不必重复 question。后端新建后续问题并承接原意图；原问题保留 needs_clarification、不占执行槽。禁止自造候选，材料更新后旧候选返回 409，请重新查询。没有候选的 needs_clarification（如未说明系统）用新问题补充系统/IP。

## 5. 分页、引用、恢复与取消

- `GET /api/asset-qa/questions/{id}/tables/{table_id}/rows?offset=50&limit=50`，limit 最大 200。
- `GET /api/asset-qa/questions/{id}/candidates?offset=20&limit=20`，limit 最大 100。
- `GET /api/asset-qa/questions/{id}/sources/{source_id}`，返回登记字段或已脱敏证据片段，不接受服务器文件路径。
- `GET /api/asset-qa/conversations/{id}?offset=0&limit=20`，恢复问题列表；具体回答按问题 GET，limit 最大 100。
- `DELETE /api/asset-qa/questions/{id}` 幂等取消，仅取消本问题。成功后迟到模型结果不得覆盖取消状态。

上述接口无需令牌。翻页读取固定结果，不重新调 AI、不切到最新轮次。每次工具查询最多返回 1000 条登记，最多 8 次工具；超过时 warnings 提示缩小范围。确定性 IP 检索上限 10000，truncated 提示需要限定系统/域。文档候选最多 12 块/24000 字符，不能把检索未命中说成全文不存在。

刷新或断连不自动取消后台问题。前端保存选中的 conversation_id，从共享列表及会话元数据恢复活动问题；不保存也可从共享列表重新进入。会话和问题长期保存至人工删除，后台任务仍会完成或超时。

## 6. 数据时效与前端必须区分的情况

- 默认各域最新已保存审核轮次，不要求审核通过。显示“材料登记”，不能显示“实时发现”。
- 部分复审未重交表格可沿用，必须保留真实 source_run_id；完整审核缺表或新表解析失败不自动用旧值回答。要看旧值，创建指定 run_ids 的历史会话或问题范围。
- 新轮次台账索引尚未完成提示 pending；不能显示旧值却标“最新”。文档 pending 不妨碍已就绪台账字段及交维进度。
- 进度来自已保存审核结论，默认简短、按域显示未通过及主要整改；warning 单列计为通过，不要求生成说明的 AI 先完成。
- 明确空字段：“资产表未提供”；候选文档未命中：“未检索到明确记录”；解析失败或未就绪单独提示，三者不能都显示成“没有资料”。
- 不同系统相同 IP 不合并；不同域冲突不覆盖；同名实例不自动认作同一个。首版同一 IP 程序可能保留多个来源行，而非强制去重。
- 资产表“系统信息”中已持久保存的运维层级片段可作为 owner 返回，注明系统级适用范围；旧提取片段未保留原 Excel 行号时 row_number=null，不编造行号，不将该层主管当作主机专属负责人。

## 7. 常见错误

| HTTP / code | 前端处理 |
| --- | --- |
| 503 ASSET_QA_DISABLED / ASSET_QA_POSTGRESQL_REQUIRED | 功能未启用或仍使用 SQLite，显示不可用，不无限重试 |
| 503 ASSET_STORAGE_BUSY | 检索连接池耗尽、数据库连接异常或语句超时，按 Retry-After 暂停重试；不能高频无限轮询 |
| 404 会话/问题/引用不存在 | 会话可能被他人删除，刷新共享列表并清理当前视图 |
| 409 ASSET_CONVERSATION_BUSY | 使用返回 question_id 继续轮询，或先显式取消 |
| 409 ASSET_REQUEST_ID_REUSED | 新操作必须换请求 UUID，相同重试使用原 ID 与原内容 |
| 409 ASSET_CANDIDATE_EXPIRED | 旧候选来源已失效，保留历史展示，重新提问获取新候选 |
| 422 参数/范围不合法 | 显示 detail，不继续相同请求重试 |
| 429 ASSET_QA_QUEUE_FULL | 按 Retry-After 提示繁忙，不能另建很多会话绕过队列 |
| 200 + status=failed | 后台失败不是 HTTP 500，读取 error_code，如 ASSET_QA_TIMEOUT/ASSET_QA_QUEUE_TIMEOUT/ASSET_QA_INTERRUPTED |

AI 失败时尽量保留已查得表格和来源，warnings 标记规划、摘要或手册补查失败；问题意图无法确定时返回 needs_clarification，请用户补充说明，而不是用无关类别代答。执行超时或基础设施异常仍可能 failed。独立密钥不保证供应商额度独立，建议使用独立项目或模型端点。

## 8. 已知边界

首版不提供 OCR、向量检索、模糊跨系统资产合并、任意 SQL、Shell 执行、账号密码查询、手工 CMDB 编辑、导入资产或公网权限体系。历史扫描遇源 ZIP 丢失、旧文件解析失败均显式标记；完整索引可达 20MiB/10000 内容块，超限标记 truncated。新增字段有原始台账值会返回，不保证自然语言对任意未定义字段都能理解。

单轮台账索引最多 10000 条登记，文档词项最多 200000 个，超限明确标记 partial/truncated。历史问答需要通过 scope.run_ids 选择具体轮次；只说“上一轮”会要求确认范围，不直接猜测跨域上一轮。问答由 AI 规划多查询；可选摘要只允许模型选择合法登记字段，实际值由程序回填，不让模型编造命令和路径。

新建索引目前复用现有解析器及同内容文件的单任务解析缓存，后台与审核之间尚未持久复用全文解析产物，因此新轮次文档可能额外解析一次；后台独立运行，不将其并入审核关键路径。Office 转换仍受宿主机安装及文件质量影响。上线前应在实际服务器按数据量压测，8 路模型容量不是供应商响应时间保证。
