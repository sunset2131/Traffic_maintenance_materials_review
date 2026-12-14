# 纳管材料预审平台 GOC 分支 R3 实施计划

2026-12-14 · 同模型复审修订稿 · 待评审 · 配套[设计计划](../specs/2026-12-14-goc-r3-design.md)与[知识库](https://app.notion.com/p/436b61af4289810b9feaddf0d23ce8a6)。第五阶段复选框（5.1～5.6）已在证据与两份独立复核意见齐备后标记完成（主负责人决定本地代码验收放行、现场未放行，不构成正式交付，见第五阶段记录文档第七节）；第六阶段复选框（6.1～6.6）已在适配器证据、阻断修复与独立复核齐备后标记完成（主负责人决定本地验收放行，真实 AIOS 与上线未放行，不构成正式交付，见第六阶段小节）；第七阶段复选框（7.1～7.4）已在模拟栈两轮回归、独立审查意见与主负责人实跑复核齐备后标记完成（主负责人决定本地放行，真实 AIOS 与现场未放行，不构成正式交付，见[第七阶段记录文档](2026-12-14-goc-phase7.md)）；第八阶段复选框（4.1、4.3）已在主负责人自行复核 `296d707..4cd71bf` 并决定本地放行后标记完成（2026-12-14；现场未验，不构成正式交付；`296d707` 及此前区间的历史独立复核结论保留，其后增量无独立复核、未宣称独审通过，按最新决定最终复核由主负责人自行完成、此后不要求额外外部复核，详见[第八阶段执行与验收方案](2026-12-14-goc-phase8.md)第十节）；第九阶段及以后复选框均为待执行项，第八阶段方案见[第八阶段执行与验收方案](2026-12-14-goc-phase8.md)。命令以 Linux、平台仓库根目录为起点，未创建的文件、脚本和选项在各阶段注明。

## 0. 执行约定

基线为平台 `GOC@2733217`、独立鉴权服务 `main@7431f58`，文档服务沿用 R2 验证过的镜像。第五阶段只改平台，第六至七阶段在拟建的相邻仓库 `../11-aios-adapter` 内完成，第八至九阶段回到平台集成。已交付的 R2 不覆盖，不将任何中间阶段作为符合 AIOS 要求的正式版本。

| 阶段 | 主要交付 | 进入下一阶段前必须拿到的证据 |
| --- | --- | --- |
| 5 | GOC 自动建档和登录 | 真 PostgreSQL 上的并发、冲突、升级、回滚报告 |
| 6 | 独立适配器与内部协议 | 契约测试、异常矩阵、隔离镜像检查 |
| 7 | 模拟 AIOS 与故障演练 | 真实 HTTP 流测试、隔离和日志脱敏记录 |
| 8 | 平台移除所有直连 | 七类调用验证、失败不误判、设置与旧配置回归 |
| 9 | 单文件配置、一键安装、五镜像包与现场手册 | 解压包断网装载、升级回退、现场分项签收 |

**每阶段均按以下顺序执行。**

1. 主负责人核对当前提交、未提交改动、依赖版本和本阶段方案。方案质询使用与主负责人相同模型的独立子代理，要求先构造失败反例，再提出修订与验证办法。主负责人核对代码并记录采纳及舍弃依据。方案变化先同步两份计划。
2. 先加会失败的用例，记录实际失败原因，再最小化实现并跑局部、关联和全量回归。仅用临时数据库、合成材料和随机测试密钥。不得从现网复制票据、材料、数据库或密钥。
3. 后端、集成和最终决策由主负责人负责，前端由 deepseek-v4.1-flash 实施，文档由 glm-5.3-flash Max 维护。每阶段交由 deepseek-v4.1-flash Max 和主负责人分别审查同一提交及测试证据。模型不可用时记录未完成项，禁止代签。
4. 阻断项修复后重新执行受影响用例并复核，确认无未解决的放行问题再进入下一阶段。记录仓库、提交、镜像摘要、命令、通过与跳过数、脱敏证据、未测项、两份审查意见及主负责人的决定。真实环境待测单列，不能写作本地通过。
5. 每个仓库独立提交，按文件路径暂存，禁止附带无关删除、配置和压缩包。独立仓库发布、对外推送、真实环境变更另行执行。

## 1. 第五阶段 · 先把 GOC 身份落到本地

**目标**为每个经验证的登录名建立稳定、无密码的档案，保留现有会话 API 和权限。无需等待 AIOS 或现场地址。执行顺序、命令与实际测试记录见[第五阶段执行与验收方案](2026-12-14-goc-phase5.md)；本节勾选框已在证据记录齐全并取得两份独立代码复核意见后标记完成（2026-12-14 主负责人决定：本地代码验收放行，现场未放行，不构成正式交付）。

- [x] **5.1 先验证旧库。** 核对 `backend/db/auth_models.py`、`backend/migrations/versions/20261213_01_goc_sessions.py`、`backend/auth_router.py` 和 `backend/services/authentication.py`。在仅供测试的 PostgreSQL 中构造 R2 会话、历史管理员、已有成功审核及机器凭据。记录迁移前行数、有效旧 Cookie 和历史结果摘要。
- [x] **5.2 编写失败用例。** 新增 `backend/tests/test_goc_users.py`，扩展 `test_authentication.py`、`test_postgresql.py`。按设计冲突表参数化。真实并发使用不同连接与起跑屏障，覆盖同名同 ID、同名不同 ID、异名同 ID、空 ID 首次补绑及补绑竞争。不得用进程内锁或 SQLite 代替。
- [x] **5.3 迁移。** 在当前单一迁移头之后新增 `backend/migrations/versions/20261214_01_goc_users.py`（若编号已占用则顺延）。创建用户表、唯一约束、会话外键与随机上传恢复标识。另加部署环境绑定记录，用于第九阶段核对身份域及库归属。迁移事务内失效全部旧会话。升级前停写、备份，验证空库和 R2 升级两条路径。更新测试中的版本断言，旧密码表和历史业务行保持不变。
- [x] **5.4 实现事务。** 新增 `backend/services/goc_users.py`，由 `authentication.issue` 将同一个数据库事务传入建档函数。首次插入采用 `ON CONFLICT (username) DO NOTHING RETURNING id`，无返回值时另发语句按名锁行、核对或绑定 ID、更新资料并写会话。上游 ID 唯一冲突先回滚再按约束名处理，其他数据库异常不得伪装成身份冲突。失败注入点选在更新用户后、写入会话前。保持 `auth_router` 先撤销旧会话再验票的顺序，提交后才设置 Cookie。
- [x] **5.5 界面兼容。** 在 `frontend/src/auth/authSession.js` 和 `components/auth/AuthGate.vue` 处理 409、服务异常及旧会话失效。提示重新进入或联系现场核实账号，禁止自动重试冲突。更新 `frontend/tests/goc-auth-session.test.mjs`，覆盖浏览器前进后退、换人失败、跨标签页和退出。登录接口不增加角色或本地主键字段。成功换登与会话查询返回 `X-Upload-Session-Tag`，核验 `backend/frontend_server.py` 代理透传。修改 `frontend/src/lib/uploadSession.js`、`frontend/src/App.vue`，先核对会话标识再恢复。用真实双标签模拟错过广播、换登 409 和升级遗留记录，断言不会查询、确认或取消原会话的上传，同一会话刷新仍可恢复。
  - 可选前置条件（服务端已按平台 `GOC@7afbc56` 实现：`backend/auth_router.py` 核对、`backend/frontend_server.py` 转发、用例见 `backend/tests/test_authentication.py`）：`X-Expected-Upload-Session` 是非认证头、不是凭证；认证通过后服务端把头内全部值与当前会话标识核对，重复、空值或不同值一律拒绝 `409 UPLOAD_SESSION_CHANGED`，覆盖发起、内容流式上传、补查、确认、取消及流式上传前的准入请求；不带该头维持原行为，旧客户端无头兼容；未认证仍返回 401。该 409 有别于登录冲突 `409 GOC_IDENTITY_CONFLICT`，不撤销现有登录。
  - 前端已实现发起、重试（内容流重发前先补查）、补查（上传状态查询）、确认（待确认面板继续或重新上传）、取消（传输中取消）与换人后本地终止（只停本地并清旧记录，不查询、不确认、不取消原上传），每次请求携带记录或 attempt 创建时冻结的标签；标签缺失时阻止挂载，成功换登失去标记时广播唤醒旧标签页。改动已在平台 `07d11b3`、`818e45f` 提交，`npm test` 13/13、`npm run build` 与真实 Chrome 拦截模拟（`deploy/check_goc_browser.cjs` 全脚本）本地通过，并在 `39ebb21` 后补测缺标记/坏标记 × 会话查询/换登四组合通过；结论以第五阶段记录文档为准，两份独立复核意见已取得，第五阶段本地代码验收经主负责人决定放行，现场未放行、不构成正式交付。
- [x] **5.6 回归。** 模拟门户按用户甲 → 用户乙 → 用户甲进入，验证两条用户记录、三次独立签发、旧 Cookie 不再有效。验票失败零新增，同名并发仅一人，补绑撤销未绑定会话，补绑后写会话失败则恢复原 ID 和其他浏览器先前有效的未绑定会话，冲突时其他用户会话不受影响。历史管理员无额外权限。迁移后旧会话全部失效，历史结果摘要不变。

执行前使用隔离 PostgreSQL 管理连接配置 `POSTGRES_TEST_ADMIN_URL`，只指向可销毁测试实例。数据库用例因缺环境跳过时，本阶段不得放行。

```bash
(
  set -eu
  test -n "${POSTGRES_TEST_ADMIN_URL:-}"
  cd backend
  python3 -m pytest -q -rs tests/test_goc_users.py tests/test_authentication.py tests/test_postgresql.py tests/test_frontend_server.py
)
(cd frontend && npm test && npm run build)
```

**回退演练**在临时环境恢复迁移前的数据库、卷、配置与程序，验证历史数据及旧版本启动，恢复前使旧会话失效。不得通过恢复本地密码入口排障。

## 2. 第六阶段 · 固定 AIOS 协议与服务边界

适配器仓库 `../11-aios-adapter` 已建立并独立提交至 `b43d6f9`，不含平台代码、生产凭据与环境文件。DeepSeek Max 首审发现的两个阻断（建会话会话 ID 缺值回退、流内助手 ID null 一致性）已修复并补嵌套一致性校验（新增 `tests/test_identifiers.py` 先对旧实现复现失败，随 `b43d6f9` 修复后全部通过）；随后独立复核 24 项用例 24/24 无阻断，主负责人决定本地验收放行（2026-12-14）；真实 AIOS 与上线未放行，不构成正式交付。执行与证据细节见[第六阶段执行与验收方案](2026-12-14-goc-phase6.md)。

- [x] **6.1 建立独立项目。** 评审通过后确认相邻目录未占用，再初始化 `11-aios-adapter`。建议文件为 `app/config.py`、`app/main.py`、`app/sdk.py`、`app/sse.py`、`app/errors.py`、`tests/`、锁定依赖、`Dockerfile`、`.dockerignore` 与 `README.md`。记录参考版本 `217b5be` 中的 `backend/services/aios_client.py`，只按已核实的协议实现，禁止搬入参考项目环境文件、原始事件日志和默认权限。已建立：`app/{config,main,sdk,sse,errors}.py`、`tests/`、`requirements.txt` 全量哈希锁定与 `wheels/` 离线缓存、`Dockerfile`、`.dockerignore`、`README.md`；参考客户端 `217b5be` 仅按已核实协议逐项对照，未搬入其环境文件、原始事件日志与默认权限。
- [x] **6.2 先写契约测试。** 新增 `tests/test_contract.py`、`test_sdk.py`、`test_sse.py`。以模拟传输捕获请求，断言路径、头、请求字段及调用次数。验证参数缺失、重复认证头、错误密钥、额外字段、越权指定 URL、超限、超时、无代理、重定向、Cookie 隔离、日志脱敏。无效入站不得触发 SDK 请求。已先行编写并全部通过：`tests/test_contract.py`、`test_sdk.py`、`test_sse.py`，另加 `test_identifiers.py`、`test_limits.py`、`test_cancellation.py` 与 `support.py`，共 24 项；首次运行时实现尚未补齐、实际失败已记录（当时 `app/` 未创建），实现补齐后通过。
- [x] **6.3 实现服务入口。** 按设计第 4 节完成固定路由、配置校验、请求限制、常量时间密钥比对、统一异常和响应。测试用平台实际的 `ChatCompletion` 类型读取合成成功样本。验证 401、429、502、503、504 含义互不混淆。探针调用前后上游计数不变。已实现：固定路由、配置校验、请求限制、常量时间比对与统一错误信封均落地；平台 `ChatCompletion.model_validate` 对适配器合成响应兼容校验通过（`tests/check_platform.py` 管道，平台测试镜像非交付物）；401/429/502/503/504 语义、探针零出站有用例覆盖。
- [x] **6.4 实现 SDK 生命周期。** 换票、并发刷新、创建会话、发送 chat 分开测试。用可控时钟验证过期前刷新、过短 TTL、缓存失效竞争和换票失败恢复。两个并发请求只能共享有效票据，不能共享会话。模拟迟到的旧 401，确认不会清掉新票据。明确拒绝和不确定完成分别计数。模拟建会话 HTTP 200 却返回 `success=false` 和有效 ID、指定助手与返回助手冲突，断言后续 chat 为零次。固定 chat 的 `Accept: text/event-stream`，流中出现不符的助手 ID 即使结果合法也须返回 502，不可进入评分。已实现：单飞换票、建会话 HTTP 401 一次重试、迟到旧 401 防误清、可控时钟提前刷新与过短 TTL、会话一对一不共享、建会话业务拒绝即零 chat 均有用例；流内助手或会话冲突（含嵌套对象与列表）关流返回 502、不出文本。首审两个阻断已修复：会话 ID 取 `data.id`/`data.session_id` 时缺失、null、空串视为未提供，全缺才失败；`assistant_id` 缺失、null、空串允许，非空必须一致（空值绑定有效性留现场验证）。
- [x] **6.5 实现 SSE 和取消。** 校验内容类型、流大小、单事件上限和结束原因，拆分中文字符及换行测试。覆盖先输出完整 JSON 再 error、缺 done、纯推理、工具请求、不同 session、持续心跳至总超时、客户端断开。失败只返回稳定错误码，确保释放并发名额和连接。已实现：单事件 256 KiB、累计响应 4 MiB、换票/建会话响应体 256 KiB 上限，终点为空行终结的 `done` 且 `reason=completed`；中文跨块、CR/LF/CRLF、多行 data、心跳、纯推理不产出文本、不同会话、持续心跳至总超时 504、客户端断开 499、并发名额与连接释放均有用例。
- [x] **6.6 构建生产镜像。** 非 root、只读代码、默认拒绝构建上下文，镜像只含运行依赖与服务源码。不包含测试、示例凭据、Mock 和构建缓存。检查镜像内无真实配置，断网且只读运行单测。镜像标签暂拟 `aios-adapter:1.0.0`，首发后禁止覆盖同名标签。已构建并验收：`docker build --network none` 以离线 wheels 构建，非 root UID 10001、应用代码镜像内置只读、不含测试、mock、openai 与构建缓存，镜像内容核对通过；本机与 Linux 断网只读容器 24/24 通过。已本地贴标 `aios-adapter:1.0.0`（ID `sha256:f1fbbb42b70312ab537c0f79a7fe8a21ccaecc0b4c192159d13b7a77950f031d`）。

从平台仓库根目录复验，先按适配器 README 准备离线 wheels 和基础镜像。下列命令仅构建测试标签，保留已验收的 `1.0.0`。

```bash
(
  set -eu
  cd ../11-aios-adapter
  docker build --network none --platform linux/amd64 -t aios-adapter:phase6 .
  docker run --rm --network none --read-only -v "$PWD/tests:/tests:ro" aios-adapter:phase6 python -m unittest discover -s /tests -v
)
```

**放行依据**为成功返回可解析的单条最终文本，无效请求零出站，SDK 密钥只出现在换票请求，任何日志不包含认证头、请求正文或完整上游响应。失败时隔离此镜像，不修改平台运行路径。

**本轮实测状态（适配器 `b43d6f9`）**：上述依据逐项满足——本机与 Linux 断网只读容器 24/24、平台 `ChatCompletion` 解析、七用途与 21 个请求号日志脱敏冒烟通过；主负责人决定本地验收放行，真实 AIOS 与上线未放行，不构成正式交付。第七阶段模拟栈、现场真实联调与正式交付未开始。

## 3. 第七阶段 · 无真实网络的 AIOS 模拟联调

> 状态：已完成并经主负责人决定本地放行（2026-12-14；真实 AIOS 与现场未放行，不构成正式交付）。`0107894` 与 `e225eac` 均获独立 DeepSeek Max 审查且无代码阻断，审查当时缺第二轮证据；主负责人实跑 `e225eac` 与按非阻断建议补强的 `115cfc5` 各两轮，每轮 57 条业务请求和 14 条探针共 71 项全部通过；`115cfc5` 仅经主负责人本人复核，未宣称独立审查覆盖。执行顺序、契约与证据见[第七阶段记录文档](2026-12-14-goc-phase7.md)。

- [x] **7.1 建立独立测试栈。** 在适配器仓库新增 `mock_aios/`、`compose.mock.yaml`、`tests/run_mock.py` 与 `tests/mock_checks.py`。仅内部网络，无宿主发布端口。生成临时 CA、与服务名匹配的 TLS 证书、随机密钥和项目名。使用测试专用信任链，生产代码不得关闭 TLS 校验。故障场景由独立测试容器控制，不能通过正式业务请求指定。
- [x] **7.2 实现三条 HTTP 接口。** 模拟换票、建会话、聊天，校验请求字段、凭据种类、助手绑定和会话归属。按 SSE 真实分块写回，不用一次性 JSON 代替流。测试侧只保留合成标记、计数和断言，无原始票据日志。
- [x] **7.3 运行下表。** 每例使用全新状态或基线计数差，验证必要调用确实发生，再检查无多余调用。并发测试临时将上限设为 2，单独验证上限为 1 时的拒绝和恢复。适配器或上游重启后重新建立会话。
- [x] **7.4 清理与复验。** 通过 `finally` 删除本次临时项目、证书和测试卷，保留首个失败原因。重复运行两遍，无依赖上轮票据和缓存。核对适配器生产镜像摘要及内容未被模拟栈改变。

| 注入场景 | 可复验的预期 |
| --- | --- |
| 两份合成材料同时请求 | 一次有效换票，两份独立会话，两次 chat，最终文本不交叉 |
| 建会话首次 401 后恢复 | 最多额外换票一次，chat 仅一次 |
| chat 收到 401、超时或断流 | 本次 chat 恰好一次，失败无文本，下一次独立请求可恢复 |
| 429、证书错误、DNS 失败、拒绝连接、5xx | 对应限流或服务错误，无重定向、无直连 |
| 多行事件、中文跨块、心跳、推理、结束事件 | 只返回预期最终文本，错误或半截流不得成功 |
| 错密钥、篡改目标、超大请求、探针 | 上游请求增量为零，日志中有预期状态且无敏感标记 |

拟新增回归入口为 `(cd ../11-aios-adapter && python3 tests/run_mock.py)`。保留脱敏场景名、预期与实际调用次数、状态和清理结果。真实协议仍需现场复验。

## 4. 第八阶段 · 平台强制使用 AIOS

> 状态：已完成并经主负责人决定本地放行（2026-12-14；现场未验，不构成正式交付）。主负责人已复核 `296d707..4cd71bf` 并决定本地放行；`296d707` 及此前区间的历史独立复核结论保留，其后增量无独立复核，按最新决定最终复核由主负责人自行完成、此后不要求额外外部复核，未宣称独审通过。执行顺序、验收记录与复核边界见[第八阶段执行与验收方案](2026-12-14-goc-phase8.md)第十节。第九阶段未验，复选框保持未勾选。

### 4.1 先建立能发现遗漏的测试

- [x] 新增 `backend/tests/test_aios_routing.py` 和 `test_aios_failure_policy.py`。用本地记录桩模拟旧目标并计数，先以可控测试请求证明记录桩能发现访问，再清零。分别在旧环境变量、持久化设置密文、热更新草稿、子进程中放置合成配置。执行启动、刷新、重启、试调和业务任务，断言旧目标访问始终为零。测试网络不允许到真实供应商。
- [x] 将七类业务用途分别关联到预期的适配请求和会话数。检查“未设置旧密钥、AIOS 正常”仍会产生预期请求，防止移除直连时导致全部调用静默跳过。覆盖 AIOS 不可用、旧参数仍在、旧目标可达三者同时成立的情况。
- [x] 逐项登记当前调用位置，补查动态地址拼接和后台任务。改造后保留的匹配项须能解释用途，例如拒绝旧字段、测试样例或只解析返回类型。静态搜索不能代替网络计数。

```bash
rg -n 'AI_API_KEY|AI_BASE_URL|AI_MODEL|HANDOVER_PROFILE_AI_|OpenAI\(|chat/completions|create_chat_completion|build_openai_client' backend frontend/src -g '*.py' -g '*.js' -g '*.vue'
```

### 4.2 收口配置和调用

| 工作项 | 目标位置 | 实施与验收 |
| --- | --- | --- |
| 8A 部署配置 | `backend/config.py`、`services/runtime_settings/{catalog,runtime,boundary,deployment,env_file,store}.py` | 停止读取旧模型地址、密钥、模型名和交接直连配置，拒绝旧字段提交，过滤旧密文后再解密有效设置。保留其他设置热更新及加密密钥。固定内部服务地址，禁止从设置覆盖 |
| 8B 进程边界 | `services/process_control.py`、`services/process_worker.py` | 从环境、设置快照、启动目标中剔除旧凭据。上游 API Key 只能在适配器内。内部调用密钥只交给确实需要发起或派生 AI 调用的进程，不进命令行、临时 JSON、日志和无关子进程 |
| 8C 请求入口 | `pipeline/ai_client.py`、`services/ai_execution.py`、拟新增 `services/aios_client.py` | 移除生产直连、客户端类型旁路和能力探测重发。统一在受控子进程发固定内网 HTTP 请求，解析成功信封和错误码。禁环境代理、重定向和隐式重试。`extract:检查项` 归一为 `extract` |
| 8D 预算与并发 | `services/ai_execution.py`、各调用方重试循环 | 每个逻辑请求只建立一次截止时间，等槽后不重新计时。保留用途槽，增加所有用途共用的跨进程 `InstanceLock` 槽，上限来自与适配器一致的部署参数。未拿齐就释放后再等，避免占锁互等。余量不足不得启动新尝试 |
| 8E 试调与预填 | `services/runtime_settings/probes.py`、`services/handover_config.py`、`services/handover_profile.py` | 禁止按草稿 URL 试调。改用固定合成题，校验 JSON 实际值。保留设置来源限制。移除旧预填连接器，默认不开 AI 预填，只有批准的数据范围可通过统一入口，禁止发送原始凭据 |
| 8F 设置界面 | `frontend/src/components/views/SettingsView.vue`、`frontend/src/composables/useSettings.js`、`frontend/src/api/index.js` | 移除旧地址、模型、密钥输入及旧就绪判断。使用后端提供的配置状态、最近一次试调时间与脱敏结果。区分未测、失败、成功和超时。轮询和打开页面均不触发推理 |

以上后端相对路径均以 `backend/` 为根。拟新增仅后端读取的部署开关 `AIOS_HANDOVER_ENABLED=false`，同时核对 `services/handover_draft.py` 与 `services/handover_template.py`。旧 `HANDOVER_AI_DIRECT_PREFILL_ENABLED` 只影响候选值填入，不得授权向 AIOS 发送数据。默认关闭时预填出站为零，显式开启后使用合成脱敏字段验证正向调用。

试调结果建议只保存在当前单实例后端内存，重启标记为未测，不新增持久化密钥或提示词。增加前端测试 `frontend/tests/aios-settings.test.mjs` 核验无旧字段提交，适配器认证失败不会清空平台登录。

### 4.3 逐条落实业务失败行为

- [x] **分类。** 在 `pipeline/material_index.py` 和 `pipeline/orchestrator.py` 测试显式关、空块、纯介绍块、正常分批、延迟扩展、恰好达上限及上限加一。显式关时记录规则来源，启用后超限报 `AI_CLASSIFICATION_LIMIT`。批次结果 ID 缺失、重复、越界或类别非法均不得采用。避免异常被目录回退分支吞掉。
- [x] **提取与评分。** 修改 `pipeline/ai_extractor.py`、`pipeline/ai_decision.py`。区分成功返回合法空值、无输入可评、网络失败、非法 JSON、越界分数和来源不符。只有完整但不合规的业务输出可在原预算内重试。移除服务失败后伪造缺项或按规则给通过分数的路径。
- [x] **任务持久化。** 从并行检查项、扩展检索、整批审核及复审一直追到 `services/review_task_runner.py`。必要错误先于宽泛异常捕获，转换为可追踪的失败码。断言任务 `failed`、无新成功报告、旧基准未被替换、台账和通知无成功副作用。人工重新提交可成功。进程终止后锁与在途资源释放，沿用现有任务恢复机制。
- [x] **两类摘要。** 修改 `services/workbook_extraction_service.py`、`services/milestone_summary_service.py`，删除依赖旧密钥判断是否可用的逻辑。校验来源标识和材料版本。失败可见，不能将旧摘要当成本轮生成，允许单独重试。交接预填失败保留手填字段。
- [x] **防止后台重复调用。** 核对 `services/workbook_summary_manager.py`、`services/milestone_summary_manager.py`、`services/summary_lease.py` 及两类摘要服务的认领、过期回收、失败退避、历史补算。已认领的任务在超时、断流、进程丢失或租约过期时结束为失败。上游接收 chat 后断流或终止消费者，推进到超过退避和租约并重启，断言每类摘要各只有一次 chat。只有显式重试才可新增一次并换用新会话。旧尝试迟到不得覆盖新结果。
- [x] **升级受限模式。** 在 `backend/main.py` 初始化后台服务前识别安装器控制的受限模式，拒绝常规写入，暂停任务恢复、过期清理、台账、摘要、补发通知和历史回填。用含历史待处理记录、已过期租约和待通知的测试库启动，跨越至少一个维护周期，断言无主动外发、无消费、无旧结果清空。激活前盘点旧待办，未放行记录须隔离，不能由普通设置页面解除。正式业务回归在独立副本完成。
- [x] **并发和中断。** 默认总并发 1 时并行触发审核和摘要，验证有序完成或明确超时，禁止自发引起一批 429。将上限升至 2 后测隔离，模拟排队耗尽、子进程卡住、取消连接与后端关闭。任何不确定结果均不重放 chat。

建议使用以下命令。新增测试包含隔离记录桩。双模拟完整栈在第九阶段复验。

```bash
(
  set -eu
  test -n "${POSTGRES_TEST_ADMIN_URL:-}"
  cd backend
  python3 -m pytest -q -rs tests/test_aios_routing.py tests/test_aios_failure_policy.py tests/test_ai_client.py tests/test_runtime_settings_ai.py tests/test_runtime_settings_probes.py tests/test_handover_prefill.py
  python3 -m pytest -q -rs tests/test_material_index.py tests/test_review_tasks.py tests/test_review_integration.py tests/test_review_pipeline_concurrency.py tests/test_workbook_extraction.py tests/test_milestone_summaries.py
  python3 -m pytest -q -rs tests
)
(cd frontend && npm test && npm run build)
```

**放行依据**包括七类用途的正向调用记录，全部旧目标零命中，模拟错误没有产生正式通过结论，登录、上传、证据、历史报告、设置、台账和只读集成无权限回归。适配器停机时仍可登录、读历史、查看故障。此阶段完成后才允许准备 R3 包。

<a id="phase9"></a>

## 5. 第九阶段 · 单文件配置、一键安装与现场验收

### 5.1 用户操作流程

R3 拟在解压目录提供 `install.py` 和 `site.ini.example`。宿主机需要 Linux amd64、Python 3、Docker Engine 与 Compose V2，现场预备可用的外部 PostgreSQL 数据库和已配置 HTTPS 的同机 Nginx。安装器仅用标准库和本机 Docker，不在线安装软件，不接管宿主机其他站点。

| 顺序 | 现场操作 | 预期结果 |
| --- | --- | --- |
| 1 | 先通过可信渠道核验 ZIP 与旁车摘要，再解压，首次执行 `python3 install.py --init` | 输出包外私有文件路径，不动镜像、数据库或现有配置 |
| 2 | 只填写 `~/.config/regulatory-review/site.ini` | 按[设计计划第 7.1 节](../specs/2026-12-14-goc-r3-design.md#site-config)填写 9 项必填值，按需调整可选项 |
| 3 | 在解压目录运行 `python3 install.py` | 一次完成新装校验、导入、迁移、启动及自检，不另问密钥、不要求再编辑文件 |
| 4 | 查看结果 | 分别显示应用、Nginx 外部入口、现场联调三种状态。可安全重跑，查看下一步或失败定位 |

自定义输入统一使用同一个脚本的 `--config 路径`。已有私有文件可跳过第 1 步中的模板生成。`--check` 用于只读预检。`--upgrade`、`--reconfigure` 与 `--activate` 分别用于旧版升级、显式改参和升级完成后开放业务。新装默认路径无需使用这些运维选项。

### 5.2 实施与验收安装器

- [ ] **先写测试。** 新增 `deploy/test_install.py`、`deploy/test_site_config.py`。从 `deploy/init_env.py` 提取或复用无交互校验函数。新建 `deploy/install.py`、`deploy/site.ini.example`，打包时置于 ZIP 根。安装路径不得直接调用会重新生成密钥的旧 `render`，不得让用户再次填写 `.env.example`。
- [ ] **统一配置定义。** 按设计样例建立分组、必填条件、默认值、类型与敏感字段清单。样例、校验器、手册逐键比对。严格解析 UTF-8 INI，关闭插值、行内注释和多行值，不执行 shell，不继承宿主机同名业务变量。拒绝重复键、未知键、占位值、冲突和不完整的只读范围。验证包含 `%40`、`$`、`#`、空格及引号的合法值从输入到容器保持一致，任何错误只显示字段名与修正方法。
- [ ] **只读预检。** 核验清单、不可变文件与镜像 tar 的摘要、平台、软件版本、剩余空间、端口与网络冲突、证书可读性、项目和卷归属。新装目标必须是可初始化的专用库。明确区分端口由同一实例占用和被其他服务占用。未满足条件不停止旧服务。已存在相同镜像标签但内容不符时拒绝覆盖。
- [ ] **保护状态。** 对项目加互斥锁，私有目录 0700，输入、派生配置、安装记录 0600，拒绝符号链接。原子保存已完成步骤、环境标识、镜像摘要、迁移版本与恢复所需引用。敏感值只保存在私有配置，不落入报告、终端、命令行或包内。中断后根据真实数据库版本、镜像和容器状态恢复，禁止仅凭进度记录跳过检查。
- [ ] **导入和配置。** 自动执行镜像导入并核对五个标签、架构和清单摘要。固定项目名和包内编排，生成私有 `review.env`。新装一次生成四把密钥，升级沿用原始值，只为新增组件补齐。核对生产编排无 build、镜像集合准确、只发布前端回环端口。执行 Compose 时只显式传入私有配置和受控环境，禁止把渲染后的配置打印到日志。
- [ ] **数据库与启动。** 用包内后端镜像执行只读连接和库归属检查，再运行 `scripts/manage_database.py upgrade`、`check`。先核对实际版本和事务结果，禁止重复执行会清会话的迁移。全部 `compose run` 禁拉取，`up` 固定 `--no-build --pull never`。按依赖启动并验证五项健康状态、代理链、匿名会话及外部入口。不得把探针成功写成已验证 GOC 或 AIOS。输出脱敏步骤、错误码、已完成项与重跑命令。
- [ ] **恢复测试。** 逐项模拟缺字段、错误数据库、错误证书、端口冲突、损坏镜像、导入中断、迁移失败、迁移完成后断电、容器未就绪、入口未配置和并发执行。确认错误有非零退出码及清晰阶段，已安装但入口待配时能单独识别。成功后再运行两次，密钥、卷、用户、有效 Cookie 和镜像保持不变。改动配置时列出变更的键名，禁止输出值或自动切换身份域。

### 5.3 编排与导出

- [ ] **配置与网络。** 改 `deploy/compose.yaml`、`.env.example`、`init_env.py`、`test_init_env.py`。新增独立内部网络和仅供适配器的受控出站网络。仅前端发布回环端口。`AIOS_MAX_CONCURRENCY` 同步注入后端与适配器，`AIOS_HANDOVER_ENABLED` 只给后端，上游地址、助手、服务身份及 SDK 密钥仅给适配器。私有 CA 只读挂载，禁止将整份环境文件导入每个容器。缺参数在安装阶段拒绝，运行时适配器故障不阻止登录和读历史。
- [ ] **五镜像。** 扩展 `deploy/package_goc.py`、`test_package_goc.py`。平台新标签拟为 `regulatory-review-frontend:goc-r3` 和 `regulatory-review-backend:goc-r3`，新增 `aios-adapter:1.0.0`。未变更的 `goc-auth-service:1.0.0`、`document-processing-service:offline-review-aa57d2e90b5c` 仅在摘要与已验版本一致时复用。更新模板白名单、构建块剥离、镜像变量覆盖检查、镜像架构和归档校验。
- [ ] **交付清单。** ZIP 根包含 `install.py`、`site.ini.example`、`review-images.tar`、`review-images.tar.sha256`、`GOC-HANDOFF.md`、`goc-topology.svg` 与 `manifest.json`。`deploy/` 含 `compose.yaml`、`listeners.yaml`、`nginx-goc.conf`、`init_env.py`（仅作内部辅助模块）。共 11 个成员。清单的 `sha256` 覆盖除自身外 10 项，外层 `.zip.sha256` 覆盖整包。`images` 和 `config_ids` 各含五个完整标签。禁止打入 `site.ini`、`review.env`、旧 `.env.example`、证书、材料及模拟服务。测试 classic、OCI-only、混合归档、错误摘要、镜像增减、架构错误、模板含密钥及重名输出。
- [ ] **交接。** 同步 `README.md`、`deploy/README.md`、`operations.md`、`GOC-HANDOFF.md`、`goc-topology.svg`、`docs/login-authentication.md` 和 R3 验收记录。首页只列单文件填写和安装入口，底层 Docker 命令放在排障附录。写明同机 Nginx 片段、证书归属、菜单登记、数据库权限和升级顺序。手册不含人名、个人路径及真实配置。

### 5.4 构建机和隔离验收机

构建机准备五个镜像、足够暂存空间和新的输出路径。每次复测使用新文件名，禁止覆盖 R2。以下命令依赖本阶段改造。

```bash
set -eu
python3 -m unittest discover -s deploy -v
python3 deploy/package_goc.py outputs/GOC-Linux-amd64-r3.zip
(cd outputs && sha256sum -c GOC-Linux-amd64-r3.zip.sha256)
```

- [ ] 扩展 `deploy/check_goc_stack.py`，新增 `--package-dir` 和 `--fixtures-dir`。在构建机另备仅测试使用的验收工具、固定摘要的模拟 GOC、模拟 AIOS、PostgreSQL 与 Nginx 镜像、临时 CA 和合成样本。与生产 ZIP 分发隔离。隔离机无源码树、无现存交付标签，断开外网，保留回环和隔离容器网。测试依赖预装后核对摘要，不在现场构建。
- [ ] 验收工具只负责启动独立测试依赖、填入临时 `site.ini` 和断言结果。必须实际调用解压件中的 `python3 install.py`，不得用源码 `init_env`、宿主环境覆盖镜像或测试版编排绕过安装。先核生产五镜像，再独立核测试依赖。包括临时服务在内，禁止拉取和构建。测试完成只回收自身项目和临时凭据。
- [ ] 用真实宿主回环端口从 HTTPS Nginx 访问平台，验证 `nginx -t`、Host、错误可信网段拒绝、回调、Cookie、换人和退出。禁止只靠测试 Nginx 共享前端网络命名空间完成验收。限制后端出站，证明后端能访问数据库与适配器、不能直接访问模拟 AIOS，而适配器可访问模拟 AIOS。
- [ ] 在隔离环境完成上传合成材料、分类提取评分、摘要、报告与试调。停止适配器、模拟 GOC 或模拟 AIOS 后分别复测故障边界与恢复。检查日志既有预期状态又无敏感标记。另做浏览器 URL 净化、双标签、刷新、退出及结果展示验收。通过后仅标记“离线包可交现场联调”。
- [ ] 两套环境各用独立库、卷、项目和凭据，顺序使用同一包和相同镜像摘要。同名不同 GOC ID 在各自环境独立建档。旧 Cookie 在另一环境只得到匿名会话，访问受保护业务接口返回 401。故意让第二套环境指向原库，必须在迁移和消费前中止。

### 5.5 现场人员要做什么

1. 备齐 PostgreSQL 连接、同机 Nginx 域名与证书、GOC 菜单和验票地址、AIOS 服务地址、API Key、助手 ID、外部服务身份、信任链、出站白名单和配额。在现场受控配置中填写，不回传密钥。
2. 新装填妥 `site.ini` 后执行 `python3 install.py`，升级先按第 5.6 节执行。确认 `PUBLIC_ORIGIN` 与外部 HTTPS 地址一致，`TLS_ENABLED=false`、`FRONTEND_BEHIND_PROXY=true`，可信网段与实际来源一致，后端不单独对外开放。验证外部 `/smc_api/health` 与匿名页面后，再用真实 GOC 进入。
3. 用两名测试人员验证同名复用、首次自动建档、权限一致、切换和退出。核实用户名大小写和上游 ID 稳定性。使用合成数据验证 AIOS 换票、会话隔离、结束事件、禁用工具、JSON、长输入、并发与超时，再完成一轮获准的代表性审核。
4. 返回脱敏记录。包括环境、包摘要、阶段、时间、现象、请求 ID、错误码、预期和实测、是否恢复。不得附原始 URL 查询串、Cookie、SDK 票据、密钥、材料正文或 SSE 原文。测试环境与生产分别签收，缺少真实链路证据时仅保留本地验收结论。

### 5.6 升级与失败回退

- [ ] **升级前。** 用旧编排和旧配置停写，等待或安全结束在途任务。记录项目名、卷名、镜像 ID 和迁移版本，同批备份 PostgreSQL、五个数据卷、配置与密钥，保留旧镜像。先演练恢复，再升级。不得用新模板重置已有加密密钥。
- [ ] **升级中。** 填妥升级分组后执行 `python3 install.py --upgrade`，沿用原项目和旧密钥、核对原库和卷、迁移并以受限模式启动。先完成受限检查，再用隔离副本执行写入演练。通过后执行 `python3 install.py --activate`，重新从 GOC 登录。开放写入后若需回滚，先停写、保全新增数据并确认差异处理，禁止直接覆盖。
- [ ] **任一阻断条件出现。** 若身份错配、数据串用、旧地址命中、AI 故障仍出正式通过结论、校验失败或数据损坏，立即暂停新增审核及对外写入。保留脱敏证据，确认迁移是否执行。
- [ ] **恢复。** 未改数据可恢复原镜像和配置。已迁移须恢复同批数据库、卷、旧密钥及编排，失效旧会话。R2 仍有模型直连能力，在启动前封禁旧出口并停用审核、摘要、预填、通知和试调。仅关闭前端不能阻止后台消费。不能证明隔离有效时保持停服。恢复 R2 仅用于受控恢复数据和诊断，不作为 AIOS 合规运行版本。
- [ ] **最终签收。** 分别记录本地双模拟、离线包冷启动、升级回退、现场 GOC、现场 AIOS 和生产批准六项状态。只有满足生产条件并经放行后才能对外开放。未交付的能力、跳过用例和未核实协议须保留在最终报告中。
