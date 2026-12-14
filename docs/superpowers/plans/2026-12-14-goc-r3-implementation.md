# 纳管材料预审平台 GOC 分支 R3 实施计划

2026-12-14 · 待评审 · 配套[设计计划](../specs/2026-12-14-goc-r3-design.md)与[知识库](https://app.notion.com/p/436b61af4289810b9feaddf0d23ce8a6)。以下复选框均为待执行项。命令以 Linux、平台仓库根目录为起点，未创建的文件、脚本和选项在各阶段注明。本轮只编写方案。

## 0. 执行约定

基线为平台 `GOC@2733217`、独立鉴权服务 `main@7431f58`，文档服务沿用 R2 验证过的镜像。第五阶段只改平台，第六至七阶段在拟建的相邻仓库 `../11-aios-adapter` 内完成，第八至九阶段回到平台集成。已交付的 R2 不覆盖，不将任何中间阶段作为符合 AIOS 要求的正式版本。

| 阶段 | 主要交付 | 进入下一阶段前必须拿到的证据 |
| --- | --- | --- |
| 5 | GOC 自动建档和登录 | 真 PostgreSQL 上的并发、冲突、升级、回滚报告 |
| 6 | 独立适配器与内部协议 | 契约测试、异常矩阵、隔离镜像检查 |
| 7 | 模拟 AIOS 与故障演练 | 真实 HTTP 流测试、隔离和日志脱敏记录 |
| 8 | 平台移除所有直连 | 七类调用验证、失败不误判、设置与旧配置回归 |
| 9 | 五镜像包与现场手册 | 解压包断网装载、升级回退、现场分项签收 |

**每阶段均按以下顺序执行。**

1. 主负责人核对当前提交、未提交改动、依赖版本和本阶段方案。调用独立子代理对失败场景自问自答，记录采纳及舍弃依据。方案变化先同步两份计划。
2. 先加会失败的用例，记录实际失败原因，再最小化实现并跑局部、关联和全量回归。仅用临时数据库、合成材料和随机测试密钥。不得从现网复制票据、材料、数据库或密钥。
3. 后端、集成和最终决策由主负责人负责，前端由 deepseek-v4.1-flash 实施，文档由 glm-5.3-flash Max 维护。每阶段交由 deepseek-v4.1-flash Max 和主负责人分别审查同一提交及测试证据。模型不可用时记录未完成项，禁止代签。
4. 阻断项修复后重新执行受影响用例并复核，确认无未解决的放行问题再进入下一阶段。记录仓库、提交、镜像摘要、命令、通过与跳过数、脱敏证据、未测项、两份审查意见及主负责人的决定。真实环境待测单列，不能写作本地通过。
5. 每个仓库独立提交，按文件路径暂存，禁止附带无关删除、配置和压缩包。独立仓库发布、对外推送、真实环境变更另行执行。

## 1. 第五阶段 · 先把 GOC 身份落到本地

**目标**为每个经验证的登录名建立稳定、无密码的档案，保留现有会话 API 和权限。无需等待 AIOS 或现场地址。

- [ ] **5.1 先验证旧库。** 核对 `backend/db/auth_models.py`、`backend/migrations/versions/20261213_01_goc_sessions.py`、`backend/auth_router.py` 和 `backend/services/authentication.py`。在仅供测试的 PostgreSQL 中构造 R2 会话、历史管理员、已有成功审核及机器凭据。记录迁移前行数、有效旧 Cookie 和历史结果摘要。
- [ ] **5.2 编写失败用例。** 新增 `backend/tests/test_goc_users.py`，扩展 `test_authentication.py`、`test_postgresql.py`。按设计冲突表参数化。真实并发使用不同连接与起跑屏障，覆盖同名同 ID、同名不同 ID、异名同 ID、空 ID 首次补绑及补绑竞争。不得用进程内锁或 SQLite 代替。
- [ ] **5.3 迁移。** 在当前单一迁移头之后新增 `backend/migrations/versions/20261214_01_goc_users.py`（若编号已占用则顺延）。创建用户表、唯一约束和会话外键，迁移事务内失效全部旧会话。升级前停写、备份，验证空库和 R2 升级两条路径。更新测试中的版本断言，旧密码表和历史业务行保持不变。
- [ ] **5.4 实现事务。** 新增 `backend/services/goc_users.py`，由 `authentication.issue` 将同一个数据库事务传入建档函数。先尝试插入，再按名锁行、核对或绑定 ID、更新资料并写会话。唯一冲突按约束名处理，其他数据库异常不得伪装成身份冲突。失败注入点选在更新用户后、写入会话前。保持 `auth_router` 先撤销旧会话再验票的顺序，提交后才设置 Cookie。
- [ ] **5.5 界面兼容。** 在 `frontend/src/auth/authSession.js` 和 `components/auth/AuthGate.vue` 处理 409、服务异常及旧会话失效。提示重新进入或联系现场核实账号，禁止自动重试冲突。更新 `frontend/tests/goc-auth-session.test.mjs`，覆盖浏览器前进后退、换人失败、跨标签页和退出。登录接口不增加角色或本地主键字段。
- [ ] **5.6 回归。** 模拟门户按用户甲 → 用户乙 → 用户甲进入，验证两条用户记录、三次独立签发、旧 Cookie 不再有效。验票失败零新增，同名并发仅一人，补绑撤销未绑定会话，冲突时其他用户会话不受影响。历史管理员无额外权限。迁移后旧会话全部失效，历史结果摘要不变。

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

- [ ] **6.1 建立独立项目。** 评审通过后确认相邻目录未占用，再初始化 `11-aios-adapter`。建议文件为 `app/config.py`、`app/main.py`、`app/sdk.py`、`app/sse.py`、`app/errors.py`、`tests/`、锁定依赖、`Dockerfile`、`.dockerignore` 与 `README.md`。记录参考版本 `217b5be` 中的 `backend/services/aios_client.py`，只按已核实的协议实现，禁止搬入参考项目环境文件、原始事件日志和默认权限。
- [ ] **6.2 先写契约测试。** 新增 `tests/test_contract.py`、`test_sdk.py`、`test_sse.py`。以模拟传输捕获请求，断言路径、头、请求字段及调用次数。验证参数缺失、重复认证头、错误密钥、额外字段、越权指定 URL、超限、超时、无代理、重定向、Cookie 隔离、日志脱敏。无效入站不得触发 SDK 请求。
- [ ] **6.3 实现服务入口。** 按设计第 4 节完成固定路由、配置校验、请求限制、常量时间密钥比对、统一异常和响应。测试用平台实际的 `ChatCompletion` 类型读取合成成功样本。验证 401、429、502、503、504 含义互不混淆。探针调用前后上游计数不变。
- [ ] **6.4 实现 SDK 生命周期。** 换票、并发刷新、创建会话、发送 chat 分开测试。用可控时钟验证过期前刷新、过短 TTL、缓存失效竞争和换票失败恢复。两个并发请求只能共享有效票据，不能共享会话。模拟迟到的旧 401，确认不会清掉新票据。明确拒绝和不确定完成分别计数。
- [ ] **6.5 实现 SSE 和取消。** 校验内容类型、流大小、单事件上限和结束原因，拆分中文字符及换行测试。覆盖先输出完整 JSON 再 error、缺 done、纯推理、工具请求、不同 session、持续心跳至总超时、客户端断开。失败只返回稳定错误码，确保释放并发名额和连接。
- [ ] **6.6 构建生产镜像。** 非 root、只读代码、默认拒绝构建上下文，镜像只含运行依赖与服务源码。不包含测试、示例凭据、Mock 和构建缓存。检查镜像内无真实配置，断网且只读运行单测。镜像标签暂拟 `aios-adapter:1.0.0`，首发后禁止覆盖同名标签。

拟新增服务以标准库 unittest 组织测试，以下命令在建库后使用。

```bash
(
  set -eu
  cd ../11-aios-adapter
  python3 -m unittest discover -s tests -v
  docker build --platform linux/amd64 -t aios-adapter:1.0.0 .
  docker run --rm --network none --read-only -v "$PWD/tests:/tests:ro" aios-adapter:1.0.0 python -m unittest discover -s /tests -v
)
```

**放行依据**为成功返回可解析的单条最终文本，无效请求零出站，SDK 密钥只出现在换票请求，任何日志不包含认证头、请求正文或完整上游响应。失败时隔离此镜像，不修改平台运行路径。

## 3. 第七阶段 · 无真实网络的 AIOS 模拟联调

- [ ] **7.1 建立独立测试栈。** 在适配器仓库新增 `mock_aios/`、`compose.mock.yaml`、`tests/run_mock.py` 与 `tests/mock_checks.py`。仅内部网络，无宿主发布端口。生成临时 CA、与服务名匹配的 TLS 证书、随机密钥和项目名。使用测试专用信任链，生产代码不得关闭 TLS 校验。故障场景由独立测试容器控制，不能通过正式业务请求指定。
- [ ] **7.2 实现三条 HTTP 接口。** 模拟换票、建会话、聊天，校验请求字段、凭据种类、助手绑定和会话归属。按 SSE 真实分块写回，不用一次性 JSON 代替流。测试侧只保留合成标记、计数和断言，无原始票据日志。
- [ ] **7.3 运行下表。** 每例使用全新状态或基线计数差，验证必要调用确实发生，再检查无多余调用。并发测试临时将上限设为 2，单独验证上限为 1 时的拒绝和恢复。适配器或上游重启后重新建立会话。
- [ ] **7.4 清理与复验。** 通过 `finally` 删除本次临时项目、证书和测试卷，保留首个失败原因。重复运行两遍，无依赖上轮票据和缓存。核对适配器生产镜像摘要及内容未被模拟栈改变。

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

### 4.1 先建立能发现遗漏的测试

- [ ] 新增 `backend/tests/test_aios_routing.py` 和 `test_aios_failure_policy.py`。用本地记录桩模拟旧目标并计数，先以可控测试请求证明记录桩能发现访问，再清零。分别在旧环境变量、持久化设置密文、热更新草稿、子进程中放置合成配置。执行启动、刷新、重启、试调和业务任务，断言旧目标访问始终为零。测试网络不允许到真实供应商。
- [ ] 将七类业务用途分别关联到预期的适配请求和会话数。检查“未设置旧密钥、AIOS 正常”仍会产生预期请求，防止移除直连时导致全部调用静默跳过。覆盖 AIOS 不可用、旧参数仍在、旧目标可达三者同时成立的情况。
- [ ] 逐项登记当前调用位置，补查动态地址拼接和后台任务。改造后保留的匹配项须能解释用途，例如拒绝旧字段、测试样例或只解析返回类型。静态搜索不能代替网络计数。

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

- [ ] **分类。** 在 `pipeline/material_index.py` 和 `pipeline/orchestrator.py` 测试显式关、空块、纯介绍块、正常分批、延迟扩展、恰好达上限及上限加一。显式关时记录规则来源，启用后超限报 `AI_CLASSIFICATION_LIMIT`。批次结果 ID 缺失、重复、越界或类别非法均不得采用。避免异常被目录回退分支吞掉。
- [ ] **提取与评分。** 修改 `pipeline/ai_extractor.py`、`pipeline/ai_decision.py`。区分成功返回合法空值、无输入可评、网络失败、非法 JSON、越界分数和来源不符。只有完整但不合规的业务输出可在原预算内重试。移除服务失败后伪造缺项或按规则给通过分数的路径。
- [ ] **任务持久化。** 从并行检查项、扩展检索、整批审核及复审一直追到 `services/review_task_runner.py`。必要错误先于宽泛异常捕获，转换为可追踪的失败码。断言任务 `failed`、无新成功报告、旧基准未被替换、台账和通知无成功副作用。人工重新提交可成功。进程终止后锁与在途资源释放，沿用现有任务恢复机制。
- [ ] **两类摘要。** 修改 `services/workbook_extraction_service.py`、`services/milestone_summary_service.py`，删除依赖旧密钥判断是否可用的逻辑。校验来源标识和材料版本。失败可见，不能将旧摘要当成本轮生成，允许单独重试。交接预填失败保留手填字段。
- [ ] **并发和中断。** 默认总并发 1 时并行触发审核和摘要，验证有序完成或明确超时，禁止自发引起一批 429。将上限升至 2 后测隔离，模拟排队耗尽、子进程卡住、取消连接与后端关闭。任何不确定结果均不重放 chat。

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

## 5. 第九阶段 · Linux 离线交付和现场联调

### 5.1 修改编排和导出工具

- [ ] **配置与网络。** 改 `deploy/compose.yaml`、`.env.example`、`init_env.py`、`test_init_env.py`。新增独立内部网络和仅供适配器的受控出站网络。仅前端发布回环端口。`AIOS_CLIENT_KEY` 由初始化脚本随机生成，重复执行不改已有密钥。`AIOS_MAX_CONCURRENCY` 同步注入后端与适配器，`AIOS_HANDOVER_ENABLED` 只给后端，上游地址、助手、服务身份及 SDK 密钥仅给适配器。保留数据库、设置、GOC 和文档服务旧密钥。禁止将整份环境文件导入每个容器。
- [ ] **就绪语义。** 生产安装前检查必填参数与格式。适配器缺项启动不就绪，运行期故障时后端不依赖其健康状态才能启动。`/health/ready` 不访问真实模型。适配器故障不会导致鉴权和只读功能一起停用。
- [ ] **五镜像。** 扩展 `deploy/package_goc.py`、`test_package_goc.py`。平台新标签拟为 `regulatory-review-frontend:goc-r3` 和 `regulatory-review-backend:goc-r3`，新增 `aios-adapter:1.0.0`。未变更的 `goc-auth-service:1.0.0`、`document-processing-service:offline-review-aa57d2e90b5c` 仅在摘要与已验版本一致时复用。更新模板有效行白名单、构建块剥离、镜像变量覆盖检查、镜像架构和归档校验。
- [ ] **文件清单。** 沿用一个 `review-images.tar` 容纳五镜像，另有 tar 校验文件、手册、拓扑、五个部署文件及 `manifest.json`，合计 10 个 ZIP 成员。清单的 `sha256` 覆盖除自身外 9 项，外层同名 `.zip.sha256` 覆盖整包。`images` 和 `config_ids` 各含五个完整标签。测试 classic、OCI-only、混合归档、坏摘要、缺镜像、多镜像、错误架构、模板含密钥、输出重名和 Mock 混入。
- [ ] **真实解压件。** 扩展 `deploy/check_goc_stack.py`，拟新增 `--package-dir`、`--aios-source` 选项。前者读取解压根目录下 `deploy/`，禁止退回源码编排或重新构建交付镜像。适配参数、探针和日志检查同步五服务。模拟 GOC、模拟 AIOS、临时 PostgreSQL、测试 Nginx 及证书独立准备，均不进生产包。
- [ ] **交接更新。** 同步 `README.md`、`deploy/README.md`、`operations.md`、`GOC-HANDOFF.md`、`goc-topology.svg`、`docs/login-authentication.md` 和新增 R3 验收记录。明确五镜像与外部依赖、初始化参数归属、Nginx 终止 HTTPS、备份和失败处置。手册不含人名、真实配置、个人目录或历史测试凭据。

### 5.2 构建机和隔离验收机

构建机准备上述五个镜像、足够暂存空间和新的输出路径。每次复测使用新文件名，禁止覆盖 R2。以下命令依赖本阶段改造。

```bash
set -eu
python3 -m unittest discover -s deploy -v
python3 deploy/package_goc.py outputs/GOC-Linux-amd64-r3.zip
(cd outputs && sha256sum -c GOC-Linux-amd64-r3.zip.sha256)
```

隔离验收机使用全新的 Docker 数据目录或独立虚拟机，事先准备测试工具与模拟依赖，确认没有五个交付标签。断开外网，保留回环和隔离容器网。使用可信渠道核对外层摘要，再解压到新目录。演练示例如下，`R3_DIR` 指向新建的空目录。

```bash
set -eu
test -d "${R3_DIR:?}"
(cd outputs && sha256sum -c GOC-Linux-amd64-r3.zip.sha256)
unzip -n outputs/GOC-Linux-amd64-r3.zip -d "$R3_DIR"
(cd "$R3_DIR" && sha256sum -c review-images.tar.sha256)
```

- [ ] 先按包内手册逐个校验九个成员摘要，再执行 `docker load -i "$R3_DIR/review-images.tar"`。核对五个标签、平台及镜像 ID 或配置摘要。跨存储出现 ID 不一致时重新核验内容来源，无法解释则停止。
- [ ] 用 `python3 deploy/check_goc_stack.py --package-dir "$R3_DIR" --auth-source ../10-goc-auth-service --aios-source ../11-aios-adapter` 运行验收。脚本从包内模板生成临时配置，校验 `config --images` 只有指定标签，交付服务启动固定 `--no-build --pull never`，不记渲染后的密钥。检查实际端口、卷和出站限制。测试栈退出时只回收自己的资源。
- [ ] 验证 `nginx -t`、HTTPS 菜单、Cookie、无旧会话恢复、自动建档与换人、上传合成材料、模拟分类提取评分、摘要、报告和试调。使用两组环境参数切换重建容器，两组使用同一镜像摘要，旧票据不可复用。拔掉适配器、模拟 GOC 或模拟 AIOS 分别复测，确认故障边界和恢复。验证日志既有预期状态又无敏感标记。
- [ ] 单独进行浏览器操作验收，检查 URL 净化、刷新、跨标签、退出、设置页与报告展示。命令行冒烟不能替代浏览器记录。通过后仅标记“离线包可交现场联调”。

### 5.3 现场人员要做什么

1. 备齐 PostgreSQL 连接、同机 Nginx 域名与证书、GOC 菜单和验票地址、AIOS 服务地址、API Key、助手 ID、外部服务身份、信任链、出站白名单和配额。在现场受控配置中填写，不回传密钥。
2. 按手册初始化或升级。确认 `PUBLIC_ORIGIN` 与外部 HTTPS 地址一致，`TLS_ENABLED=false`、`FRONTEND_BEHIND_PROXY=true`，可信网段与实际来源一致，后端不单独对外开放。验证外部 `/smc_api/health` 与匿名页面后，再用真实 GOC 进入。
3. 用两名测试人员验证同名复用、首次自动建档、权限一致、切换和退出。核实用户名大小写和上游 ID 稳定性。使用合成数据验证 AIOS 换票、会话隔离、结束事件、禁用工具、JSON、长输入、并发与超时，再完成一轮获准的代表性审核。
4. 返回脱敏记录。包括环境、包摘要、阶段、时间、现象、请求 ID、错误码、预期和实测、是否恢复。不得附原始 URL 查询串、Cookie、SDK 票据、密钥、材料正文或 SSE 原文。测试环境与生产分别签收，缺少真实链路证据时仅保留本地验收结论。

### 5.4 升级与失败回退

- [ ] **升级前。** 用旧编排和旧配置停写，等待或安全结束在途任务。记录项目名、卷名、镜像 ID 和迁移版本，同批备份 PostgreSQL、五个数据卷、配置与密钥，保留旧镜像。先演练恢复，再升级。不得用新模板重置已有加密密钥。
- [ ] **升级中。** 校验新包、导入镜像、补齐参数、核对渲染标签，以原项目名执行数据库升级并检查迁移头，启动后重新从 GOC 登录。先封闭写入完成冒烟。开放写入后若需回滚，先停写、保全新增数据并确认差异处理，禁止直接覆盖。
- [ ] **任一阻断条件出现。** 若身份错配、数据串用、旧地址命中、AI 故障仍出正式通过结论、校验失败或数据损坏，立即暂停新增审核及对外写入。保留脱敏证据，确认迁移是否执行。
- [ ] **恢复。** 未改数据可恢复原镜像和配置。已迁移须恢复同批数据库、卷、旧密钥及编排，失效旧会话。R2 仍有模型直连能力，先封禁旧出口并停用审核、摘要、预填和试调。不能证明隔离有效时保持停服。恢复 R2 仅用于受控恢复数据和诊断，不作为 AIOS 合规运行版本。
- [ ] **最终签收。** 分别记录本地双模拟、离线包冷启动、升级回退、现场 GOC、现场 AIOS 和生产批准六项状态。只有满足生产条件并经放行后才能对外开放。未交付的能力、跳过用例和未核实协议须保留在最终报告中。
