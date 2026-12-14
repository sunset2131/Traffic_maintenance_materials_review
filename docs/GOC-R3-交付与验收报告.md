# 纳管材料预审平台 · GOC R3 交付与验收报告（第五至第九阶段）

- 日期：2026-12-14
- 对象：纳管材料预审平台 GOC 分支 R3 交付线（Linux amd64），覆盖第五至第九阶段：GOC 身份落库与自动建档、独立 AIOS 适配器、无真实网络模拟联调、平台强制使用 AIOS、单文件配置与一键离线安装。
- R2 的 GOC 分支对照点为 `2733217`。独立鉴权服务 `7431f58` 沿用已核验的镜像。平台第五至八阶段记录在 `b990b48..4cd71bf`，第九阶段安装器在 `c2531f2`，随包手册和拓扑图在 `dbd183c`。本轮没有推送 R3 源码或覆盖 R2 离线包。
- 本报告供平台开发与验收人员使用。现场操作请看解压目录根部的 `GOC-HANDOFF.md`，对应源码仓库的[现场手册](../deploy/GOC-HANDOFF.md)。
- 记录口径：只记已执行项；未执行与跳过项如实单列；各次运行独立记录、不相加，每项通过只证明其自身范围；数据库用例因缺环境跳过时对应阶段不得视为放行。全程使用临时数据库、合成材料与随机测试密钥，未访问真实 GOC、AIOS 或其他外部服务。本报告不含人名、凭据、委派过程与机器内部路径。

**第九阶段已在本地通过，可交现场联调。** 最终 ZIP 冷安装、重复执行与恢复副本升级均已完成，详见[最终包核验记录](GOC-R3-最终包核验.md)。真实 GOC、AIOS 和现场生产环境仍待核验。

## 一、验收结论与阶段状态

| 阶段 | 交付内容 | 本地状态（2026-12-14） | 现场状态 |
| --- | --- | --- | --- |
| 五 | GOC 身份落库、自动建档、上传会话标签、部署环境绑定 | 主负责人决定本地代码验收放行 | 未放行 |
| 六 | 独立 AIOS 适配器（五镜像之一，首发标签 `aios-adapter:1.0.0` 已贴标） | 主负责人决定本地放行 | 未放行 |
| 七 | 无真实网络的 AIOS 模拟联调栈（仅供测试，不入交付包） | 主负责人决定本地放行 | 不适用（测试栈不交付） |
| 八 | 平台移除全部旧直连、强制 AIOS、受限升级 | 主负责人自行终审复核 `296d707..4cd71bf` 后决定本地放行；历史独立复核结论照旧保留 | 未放行 |
| 九 | 单文件配置、一键安装、五镜像离线包与现场手册 | 通过，已核验最终包 | 待现场签收 |

- 主负责人重新核对了前端登录与换人、上传标记、AIOS 试调、评分引文、摘要隔离与中断恢复。回归中未发现需要撤回的改动。旧客户端不传上传标记时仍保留兼容行为，现场请配套部署同一包内的前后端。
- 按最新决定，第八阶段之后的最终复核由主负责人自行完成，不再要求额外外部复核；`296d707` 及更早区间的历史独立复核结论保留。
- 现场请用 `GOC-Linux-amd64-R3-doc1.zip` 和同名 `.zip.sha256` 文件。修订版更新了手册中的回退说明及清单，五镜像归档与安装文件沿用通过冷安装验证的原版。

## 二、相对 R2 的总变化与原因

| 主题 | R2 | R3 | 为什么改 |
| --- | --- | --- | --- |
| 身份 | 仅 `goc_sessions` 会话快照（Cookie 摘要＋身份＋8 小时到期） | 新增 `goc_users` 长期档案（bigint 主键、登录名精确唯一、上游 ID 可空唯一），会话挂档案 | R2 会话过期后无稳定身份锚；同名复用、审计与 AIOS 服务身份都需要平台内部主键，浏览器 Cookie 不再是唯一身份凭据 |
| AI 调用 | 平台内多个直连入口，部分失败仍按规则继续评分 | 唯一出口 `aios-adapter`，七类用途统一路由；必需 AI 失败即任务失败 | AIOS 强制接管；规则兜底会把服务故障伪装成业务结论 |
| 密钥边界 | 上游模型密钥进入平台进程与设置 | `AIOS_SDK_API_KEY` 仅适配器容器；内部调用密钥仅后端内存与受控子进程 | 凭据不落盘、不进日志、命令行、临时文件或无关子进程 |
| 多标签上传 | 换人后旧标签页可能恢复在途上传 | 会话随机上传标签＋可选前置条件头，`409 UPLOAD_SESSION_CHANGED` | 防止跨会话误操作他人上传；标签非认证凭据、不派生自 Cookie |
| 环境隔离 | 无部署身份绑定 | `deployment_identity` 绑定环境标识、项目名与 GOC 源指纹；误指旧库在迁移前拒绝 | 防止两套环境串库、串身份（第九阶段双环境演练验证该保护） |
| 部署 | 四镜像＋手填 `.env` 流程 | 五镜像＋`install.py` 一键安装＋包外私有 `site.ini` | 现场只编辑一份配置；安装原子化、可中断恢复；防夹带、防误覆盖 |
| 升级/回退 | 手工停写与恢复 | 受限升级（503 关业务）→ 待办盘点 → 显式 `--activate`；同批备份成对恢复 | 避免升级窗口内旧任务自动外发；待办 `blocking>0` 拒绝激活 |
| 历史数据 | 无隔离标记 | 迁移 `20261214_02` 增加 `ai_quarantined`：旧轮隔离，不消费、不通知、不补算 | 旧直连时代生成的数据不得被 R3 后台续用或外发 |

## 三、逐阶段详述

以下每阶段给出：相对 R2 的修改与原因、关键代码索引、配置要点、测试记录与阶段边界。各阶段详细方案与完整证据见阶段记录文档（`docs/superpowers/plans/2026-12-14-goc-phase5.md` 至 `2026-12-14-goc-phase9.md`，配套设计 `docs/superpowers/specs/2026-12-14-goc-r3-design.md` 与实施计划 `2026-12-14-goc-r3-implementation.md`）；本节为汇总，与阶段文档冲突时以阶段文档为准。

### 3.1 第五阶段 · GOC 身份落库与自动建档

**相对 R2 的修改与原因**

1. 新表 `platform_auth.goc_users`（bigint identity 主键、`username` 去空白后精确唯一、`goc_user_id` 可空且非空值唯一、显示名与带时区时间戳，无密码/角色/票据列）；`goc_sessions` 增加非空外键 `local_user_id`（禁止级联删档案）与随机上传恢复标签列。原因：R2 只有会话快照，无长期档案；上游 ID 仅作校验，不填本地主键。
2. 签发事务次序固化：换登先独立提交旧会话撤销 → 限速 → GOC 验票（验票不持库锁）→ 验票成功才开短事务建档/复用（`INSERT … ON CONFLICT (username) DO NOTHING RETURNING id`，无返回行时 `SELECT … FOR UPDATE` 重读核对，首次补绑同事务撤销该账号未绑定会话）→ 提交成功才下发 Cookie。上游 ID 唯一冲突先整体回滚再映射 `409 GOC_IDENTITY_CONFLICT`，其他数据库异常不伪装成身份冲突。原因：并发首登、同名异 ID、异名同 ID 需要确定判定，防止错误合并身份（判定表见阶段文档第三节）。
3. 会话随机标签 `X-Upload-Session-Tag`（换登与会话查询返回，非认证、不派生自 Cookie）与可选前置条件 `X-Expected-Upload-Session`（覆盖发起、流式内容上传、补查、确认、取消及准入请求；重复、空值、不一致一律 `409 UPLOAD_SESSION_CHANGED`，不带该头兼容旧行为）。原因：换人后旧标签页不得恢复、确认或取消他人上传；该 409 不撤销现有登录，区别于登录冲突。
4. 部署环境绑定：独立表 `platform_auth.deployment_identity` 登记环境标识、项目名与 GOC 校验地址 SHA-256 指纹；Compose 部署强制绑定，启动与升级先核对，任一项不符即拒绝；迁移事务内先清空全部旧会话再加约束。原因：防止误指旧库与跨环境串身份；指纹不落端点与凭证。
5. 旧表 `platform_auth.accounts`/`sessions` 与历史数据原样保留，仅禁用登录路径；同名 `admin` 经 GOC 验票后只获得普通平台权限。

**关键代码索引**

| 位置 | 作用 |
| --- | --- |
| `backend/services/goc_users.py` | 档案建档与首次补绑（`provision`），由签发事务调用 |
| `backend/services/authentication.py` | 换登/签发事务与验票错误映射（`401 GOC_TOKEN_INVALID`、`502 GOC_UNAVAILABLE`、`502 GOC_BAD_RESPONSE`、`503 AUTH_UNAVAILABLE`） |
| `backend/auth_router.py` | 换登入口（先独立撤销旧会话）、`X-Upload-Session-Tag` 响应头、`X-Expected-Upload-Session` 前置条件核对 |
| `backend/frontend_server.py` | 同源代理链路（`/smc_api/`→`/api/`）与头透传 |
| `backend/migrations/versions/20261214_01_goc_users.py` | 用户表、会话外键与标签列、部署绑定记录、迁移事务清空旧会话 |
| `backend/db/auth_models.py`、`backend/db/schema.py` | 表与约束定义、环境绑定校验 |
| `backend/tests/test_goc_users.py`、`test_authentication.py`、`test_postgresql.py`、`test_frontend_server.py` | 冲突矩阵、真实并发起跑屏障、补绑竞争、失败注入、前置条件用例 |
| `frontend/src/auth/authSession.js`、`src/lib/uploadSession.js`、`src/App.vue` | 冻结上传标签、换登广播失效、换人后本地终止 |
| `frontend/tests/goc-auth-session.test.mjs` | 双标签浏览器级用例（错过广播、换登 409、升级遗留、前进后退、退出） |
| `deploy/check_goc_stack.py --verify-profiles`、`deploy/check_goc_browser.cjs` | HTTP 层档案/标签核验与真实 Chrome 拦截模拟 |

**配置**：本阶段不新增现场必填项；`REVIEW_ENVIRONMENT_ID`、`REVIEW_PROJECT_NAME`、`REVIEW_GOC_SOURCE_SHA256` 三项由第九阶段安装器注入，仅非 Compose 隔离测试库可不绑定。

**测试记录**（2026-12-14，详见阶段文档第七节）

- 部署级核验（临时 PostgreSQL 15.9＋模拟 GOC）：`check_goc_stack.py --verify-profiles` 通过——TLS、绑定行、四类错配拒绝、旧标签新 Cookie 拒绝、两档案三次签发标签互异、退出后会话清零、日志检查；Linux 部署单元 13/13（阶段验证镜像 `goc-phase5-818e45f`，非交付镜像）。
- 真 PostgreSQL 用例：身份四专项共 62 通过＋10 子测（含补绑冲突与前置条件用例）；后端全量回归（Linux，`07d11b3`）779 通过、313 子测、11 跳过、2 项 Windows 专用排除。
- 前端：当时基线 `npm test` 13/13、构建通过（有 chunk 体积提示）；真实 Chrome 拦截模拟全脚本通过，缺/坏标记×会话查询/换登四组合补测通过（`39ebb21`）。
- 回退演练：R2 库 `pg_dump`＋五数据卷副本回退成功；升级后旧 Cookie 恢复匿名、受保护接口 401。
- 复核：两份独立代码复核意见取得；F1–F6 处置完毕（广播与同会话 429 重发、日志断言已修并复验；文档混用纠正；独立 dist 复验；F3 上传 409 唤醒随 `296d707` 收尾）。
- 放行：主负责人决定本地代码验收放行；现场未放行，不构成正式交付。

**阶段边界（未验证）**：真实 GOC 菜单结构、`userId` 稳定性与变更规则、登录名大小写、token 中 `+` 的 `%2B` 编码、真实业务码与回调行为，均留现场验收；本地证据不因等待现场失效，现场结论也不能替代本地证据。

### 3.2 第六阶段 · 独立 AIOS 适配器

**相对 R2 的修改与原因**

1. 新增独立容器 `aios-adapter`（Python 3.12、FastAPI、HTTPX；单实例单工作进程；无数据库、无平台用户、无会话历史）。原因：平台不持有上游密钥（合规边界）；登录服务不与推理共享密钥与容量；协议变化不牵动业务发布；票据缓存与并发上限按进程集中管理。选址对比与取舍见设计计划第二节（在平台内接入会让平台持上游密钥、多个短命子进程重复换票；并入 GOC 鉴权服务会让推理故障波及登录）。
2. 平台→适配器固定协议：`POST /v1/chat/completions`，单一 Bearer 服务密钥（常量时间比对）、`X-AI-Purpose` 限七枚举（classification/extract/scoring/asset_summary/milestone_summary/handover_prefill/probe）、`X-Timeout-Ms` 剩余毫秒；只收 `model="aios"`、非空纯文本 `messages`、`stream=false`；其余字段（地址、SDK 参数、工具、会话 ID、用户 ID）一律拒绝；返回单个非流式 `chat.completion`，不伪造用量、不透传上游正文。
3. 适配器→AIOS 纪律：换票（`X-API-Key`，参数全部取自配置）→ 建会话（`X-Sdk-Token`，绑定字段 `assistant`，禁止自动选第一个助手；`success=false`、会话 ID 全缺或矛盾即失败且 chat 为零次）→ chat（`Accept: text/event-stream`，省略 `permission_mode`，不启用上游工具）。SSE 仅拼接 `type=text` 文本，成功终点为独立 `done` 事件且 `reason=completed`；metadata 中非空会话/助手 ID 必须与本次一致（含嵌套对象与列表）。
4. 票据：内存缓存＋单飞（并发只产生一次换票出站）；按有效 `expires_in` 与配置 TTL 较小值计时，提前 60 秒刷新；缺有效期仅本次使用不缓存；迟到旧 401 不得作废新票据（按票据对象身份判断）；chat 已发出后不重放，401 使后续调用重新换票。
5. 出站纪律：始终 HTTPS 并校验证书（`AIOS_CA_FILE` 只读挂载）；禁环境代理、禁跟随重定向、请求间不传 Cookie、仅接受未压缩响应；换票、建会话、chat 互不共用连接池。字节保护：请求体 2 MiB、单流事件 256 KiB、累计响应 4 MiB，超限终止不截断当成功。
6. 对参考客户端（`217b5be` 的 `aios_client.py`）逐项修正：省略 `permission_mode="yolo"`、chat 已发出不重放、日志只记请求 ID/状态码/错误码、探针禁止自动选助手、缺 `expires_in` 不缓存、`trust_env=False` 等，理由见阶段文档第六节对照表。

**关键代码索引**（相邻独立仓库 `11-aios-adapter`）

| 位置 | 作用 |
| --- | --- |
| `app/config.py` | 配置校验（HTTPS 源、限额、CA 可读性，配置未就绪探针零出站） |
| `app/main.py` | 固定路由、`health/live`、`health/ready`、统一错误信封与请求 ID |
| `app/sdk.py` | 换票/建会话/chat、票据单飞与对象身份缓存、预算控制 |
| `app/sse.py` | SSE 解析（中文跨块、多行 data、心跳、done 终点、大小上限） |
| `app/errors.py` | 统一错误码（401/400/413/429/500/502/503/504 语义互不混淆） |
| `tests/test_contract.py`、`test_sdk.py`、`test_sse.py`、`test_identifiers.py`、`test_limits.py`、`test_cancellation.py`、`support.py` | 契约、SDK 生命周期、SSE、会话标识归一、限额、取消与名额释放 |
| `tests/check_platform.py` | 平台 `ChatCompletion.model_validate` 兼容管道校验 |
| `Dockerfile`、`.dockerignore` | 非 root（UID 10001）、应用代码镜像内只读、默认拒绝构建上下文、离线 wheels |

**配置**（现场值经第九阶段 `site.ini` 注入适配器）：`AIOS_HOST`（仅可信 HTTPS 源地址）、`AIOS_SDK_API_KEY`、`AIOS_ASSISTANT_ID`、`AIOS_EXTERNAL_USER_ID` 仅适配器持有；`AIOS_CLIENT_KEY` 平台与适配器共享；`AIOS_TOKEN_TTL_SECONDS=3600`、`AIOS_TIMEOUT_SECONDS=120`、`AIOS_MAX_CONCURRENCY=1`（平台与适配器同一部署参数）、`AIOS_CA_FILE` 可选。全部阈值均为拟定值，现场实测后调整。

**测试记录**（详见阶段文档第八、九节）

- 全仓 24 项用例：本机与 Linux 断网只读容器均 24/24 通过（`b43d6f9`）。
- 离线构建：`docker build --network none --platform linux/amd64` 成功；镜像内容核对通过（非 root、代码只读、不含测试/Mock/openai/真实配置）；首发标签 `aios-adapter:1.0.0` 贴至已验证镜像（`sha256:f1fbbb42…`），首发后禁止覆盖。
- 断网回环冒烟：live/ready、七用途、401/400/模拟不可达 502、21 个不同请求号、日志脱敏通过；平台 `ChatCompletion.model_validate` 兼容校验通过。
- 额外合成测试（非正式单测、不计入 24 项）：300 种 UTF-8 跨块与 CR/LF/CRLF 组合；两轮 50 路并发换票（合计仅 2 次出站）；1000 组会话 ID 场景与模型 JSON 文本校验，全部通过。
- 复核：独立复核 24/24 无阻断（历史结论保留）；主负责人本地放行；真实 AIOS 与现场未验。

**阶段边界（未验证）**：真实字段名与成功标记、`expires_in` 语义、空 `assistant_id` 样例的绑定有效性、最小权限模式、助手无工具/无跨会话记忆、上游限流与计费停止行为、401 语义，均留现场确认后才能生产启用。

### 3.3 第七阶段 · 无真实网络的 AIOS 模拟联调栈

**相对 R2 的修改与原因**

1. 在适配器仓库新增测试栈（`mock_aios/`、`compose.mock.yaml`、`tests/run_mock.py`、`tests/mock_checks.py`、`tests/mock_contract.py`）：三容器仅接唯一内部网络、无宿主发布端口、全部只读；模拟 AIOS 以生产适配器镜像为基础仅拷贝服务端文件，起 HTTPS 8443（宿主临时签发一日证书，SAN 匹配服务名）；checks 容器结构上拿不到 SDK 密钥。
2. 模拟契约：控制平面（`X-Control-Key` 常量时间比对，带业务凭据一律 403）装载 18 个场景模式（normal/hold/会话 401/chat 401/partial/error/tool/afterdone/助手不符/换票 503/无 TTL/错配/重定向/限流/不可用/心跳/拒绝/broken 等），场景不可经业务通道指定；三条 SDK 接口严格校验方法、头部、票据归属与会话消费（校验通过才消费，跨票据复用均 400）。
3. 原因：本地无法访问真实 AIOS，需要真实套接字层验证 HTTPS、DNS、证书校验、SSE 分块与重启恢复；生产镜像零改动（仓库根 `.dockerignore` 默认全拒，`mock_aios/` 与 `tests/` 不进生产镜像，轮末复核镜像 ID 不变）。

**测试记录**（详见阶段文档第七节）

- `e225eac` 连跑两轮，每轮 57 条业务请求＋14 条探针全部对账；`115cfc5` 再跑两轮，每轮 71 个请求 ID 全部唯一（含宿主注入 `COMPOSE_PROFILES` 的干扰验证）。
- 故障分类复核：在适配器容器内以其信任链发起真实 TCP+TLS 连接，证书错误/DNS 失败/拒连三类型逐一与预期一致。
- 负测复现两处缺陷后修复：控制头混用未拒（修复后 403）；票据 B 的被拒 chat 提前消费票据 A 未用会话（修复为校验通过才消费）。
- 清理与不变性：`finally` 断言临时项目、网络、卷、镜像、证书全清理，基础镜像 ID 未变；临时副本改错预期或删除场景均以非零退出。
- 复核与放行：`0107894`、`e225eac` 获独立审查无阻断（历史结论保留）；`115cfc5` 经主负责人本人复核；主负责人决定本地放行（仅适配器模拟栈范围）。

**阶段边界**：mock 字段、`expires_in` 与 401 语义与真实 AIOS 的一致性待现场复验；本栈不能证明平台无直连（由第八阶段收口）。

### 3.4 第八阶段 · 平台强制使用 AIOS

**相对 R2 的修改与原因**

1. 移除全部旧直连：`AI_API_KEY`、`AI_BASE_URL`、`AI_MODEL`、`AI_TIMEOUT`、`HANDOVER_PROFILE_AI_*` 从配置定义、数据库密文、env 文件、热更新草稿、探针、子进程与浏览器提交链路退出；OpenAI SDK 客户端、`build_openai_client`、`response_format` 能力探测与 `opencode` 头删除（仅保留类型校验用 `ChatCompletion`）。原因：AIOS 强制接管，消除绕过适配器的旁路；静态搜索仅作登记，不能代替网络计数。
2. 七类用途统一路由（保留审核规则、提示词、结果校验、任务状态与库写入）：分类 `pipeline/material_index.py`（延迟扩展单飞并缓存失败，不重复请求）；提取 `pipeline/ai_extractor.py`（`extract:<检查项>` 出站归一，检查项名不出平台）；评分 `pipeline/ai_decision.py`；两类摘要 `services/workbook_extraction_service.py`、`services/milestone_summary_service.py`；交接预填 `services/handover_profile.py`（`AIOS_HANDOVER_ENABLED=false` 默认零出站，开启后仅三个封闭词表字段、载荷不含证据或原文）；试调 `services/runtime_settings/probes.py`。
3. 密钥与进程边界：`AIOS_SDK_API_KEY` 仅适配器；`AIOS_CLIENT_KEY` 仅后端内存 → 经子进程 stdin 载荷仅交给 `ai`/`review` 子进程；子进程注入 `REVIEW_START_GATE` 跳过 `.env`，环境剔除旧键；请求临时文件仅含消息、用途与截止时间；错误信息不含上游响应体。
4. 预算与并发：单一截止时间一次建立（等槽、排队、子进程启动、换票、对话、解析与业务重试共享，不重新计时）；保留用途槽（审核类 3 槽、摘要类 1 槽）并新增跨进程共享槽 `ai-global-0..N-1`（拿不齐先释放用途槽再等）；`X-Timeout-Ms` 发剩余毫秒；适配器 429 按容量失败终止，不自动重试、不自发引起一批 429。
5. 失败策略：移除评分 `_fallback_decision` 规则兜底与按规则给分路径；分类超限在发请求前报 `AI_CLASSIFICATION_LIMIT` 并终止本轮，禁止截断批次继续出报告；区分「合法业务结果/无输入可评」与「服务失败/非法 JSON/越界分数/来源不符」，只有完整但不合规的输出可在原预算内重试；必需 AI 失败任务 `failed`，无新成功报告、旧基准不替换、台账与通知无成功副作用。
6. 两类摘要不自动重放：认领写入 `ai_claim_id`（uuid4）＋30 秒续租，启动 `ai` 子进程前与写回前双重复核；消费者真退出、租约过期、进程丢失一律转 failed（可人工重试），重启、消费者与历史回填不自动补发；人工重试新建尝试与新会话，旧尝试迟到不得覆盖。继承摘要与接口回填来源隔离：来源轮隔离或缺失时展示 `unavailable`（`SUMMARY_SOURCE_QUARANTINED`/`SUMMARY_SOURCE_MISSING`），已生成的历史正文照常展示；普通失败可单独重试，重试端点对隔离轮次回 409。
7. 迁移 `20261214_02_aios_isolation`：`review_runs` 增加 `ai_quarantined`（存量行置隔离），摘要表增加 `ai_claim_id`；隔离轮次禁止补发摘要、禁止重新生成档案；迁移不可降级。
8. 受限升级机制：部署 env `REVIEW_ACTIVATION_MODE`（默认 `active`，非 `active` 即受限）；`UpgradeGuard` 中间件在鉴权层之外，受限窗口仅放行 `GET /` 与 `GET /api/health`，其余一律 `503 UPGRADE_RESTRICTED`；`lifespan` 不启动任务恢复、过期清理、台账同步、摘要消费、通知补发与历史回填；待办盘点由 `backend/scripts/manage_database.py pending` 只读提供（事务显式 `READ ONLY`，`blocking=tasks+uploads+ledger+unisolated`，隔离行不计入）。原因：升级窗口内不得自动外发旧材料；激活由安装器显式执行。
9. 设置收口：移除旧地址/模型/密钥输入与旧就绪判断；`GET /settings` 顶层 `aios` 仅 `{configured, handover_enabled, last_probe}`；试调仅接受 `{"mode":"saved"}`，固定合成题、独立 20 秒截止、5 秒最小间隔＋单飞，结果仅存当前进程内存；轮询与打开页面均不触发推理。评分防伪：引用必须落在所引文档同一文件的正文连续原文（排版等价归一、数字按完整 token 核对边界、负号/破折号变体、千分位/小数/指数），提取证据与评分出站载荷再过脱敏。

**关键代码索引**

| 位置 | 作用 |
| --- | --- |
| `backend/services/aios_client.py` | 平台调用端：固定端点、七用途白名单、状态码×错误码映射、严格响应校验、禁重定向/压缩/隐式重试 |
| `backend/services/ai_execution.py`、`backend/pipeline/ai_client.py` | 统一入口、截止时间与槽位 |
| `backend/services/process_control.py`、`process_worker.py` | 受控子进程、stdin 载荷、`InstanceLock`（Linux fcntl 文件锁）、`ai` 操作统一客户端 |
| `backend/pipeline/material_index.py`、`ai_extractor.py`、`ai_decision.py`、`orchestrator.py` | 分类/提取/评分业务与失败策略 |
| `backend/services/summary_lease.py`、`workbook_summary_manager.py`、`milestone_summary_manager.py` | 认领、租约、恢复不重放 |
| `backend/services/handover_profile.py` | 交接预填词表与零出站默认 |
| `backend/services/runtime_settings/{catalog,deployment,env_file,probes}.py` | 旧字段退场、部署参数只读注入、试调契约 |
| `backend/migrations/versions/20261214_02_aios_isolation.py`、`backend/db/models.py`、`backend/db/init_db.py` | 隔离列与认领列 |
| `backend/main.py`（`UpgradeGuard`、`restricted()`）、`backend/scripts/manage_database.py pending` | 受限启动与只读待办盘点 |
| `deploy/check_aios_platform.py`、`deploy/check_aios_entrypoints.py` | 平台级检查：七用途路由、七业务入口、旧目标零命中、日志脱敏 |
| `frontend/src/components/views/SettingsView.vue`、`src/composables/useSettings.js`、`src/api/index.js`、`frontend/tests/aios-settings.test.mjs` | 设置页收口与无旧字段提交 |

**配置**：`AIOS_TIMEOUT_SECONDS`（默认 120，收敛 R2 时代单次 600 秒）、`AIOS_MAX_CONCURRENCY`（默认 1，两端同参，分类并发跟随上限）、`AIOS_HANDOVER_ENABLED`（默认 false）均为部署注入；适配器地址固定常量 `http://aios-adapter:8000`，禁止从设置或草稿覆盖；保留 `AI_MAX_RETRIES`（仅业务 JSON 重试预算）、`MATERIAL_CLASSIFICATION_*` 与设置加密机制。

**测试记录**（详见阶段文档第十节 10.4–10.7）

- 平台级检查脚本（Linux）：限额 1 与 2 各覆盖七用途；两类摘要队列控制面计数 first 17 / restart 17 / retry 19（显式重试新增 chat，重启与租约过期不重放）；旧回环记录桩在各配置形态下命中恒零；消费者改为派发中真退出（`os._exit`）后恢复不重放（累计 21）；适配器日志断言不含密钥与材料标记。
- Linux 全量回归使用隔离 PostgreSQL 15.9 与独立文档服务容器。末轮 820 通过、349 子测通过、4 跳过、2 项平台专用排除。其余 6 项另在 Windows 单独通过，计数不相加。
- 受限启动：临时 PostgreSQL 32 秒受限窗口，健康返回 `restricted`，登录/上传/试调均 `503 UPGRADE_RESTRICTED`，盘点数与历史正文不变、无外发；`test_upgrade_restricted.py` 10/10（非法部署环境导入即失败、HTTP 面仅两个探活 GET、盘点只读且区分隔离行）。
- 评分样例修正：负号保留、实际编排对齐、正文内伪标题不串文档、数字 token 完整性，相关用例通过。
- 前端：`npm test` 15/15、构建成功（有 chunk 体积提示）；Chrome 合成回归通过；终审时合成挂载 `ExtractedView` 四场景（隔离来源、历史可读、合并视图、重试 409）通过。
- 放行：主负责人自行终审复核 `296d707..4cd71bf` 六个提交后决定本地放行（2026-12-14）；历史独立复核结论保留；现场未验。

**限流和容量**。历史专项在并发上限 1、2 下各模拟一次上游 429，均仅发起一次对话，恢复后七种用途可用。现场配额、大库迁移时长与锁行为仍待实测。

### 3.5 第九阶段 · 单文件配置、一键安装与五镜像离线交付

**相对 R2 的修改与原因**

1. 唯一安装入口 `deploy/install.py`（标准库＋本机 Docker，不联网安装软件、不构建镜像）：`--init` 生成包外私有 `site.ini`（目录 0700、文件 0600，已存在不覆盖）；`--check` 只读预检（不导入、不建容器、不连库）；`--upgrade` 受限升级；`--activate` 显式开放；`--reconfigure` 显式应用允许变更项。原因：现场只填一份私有配置、一个命令；配置变更先列字段名再显式应用，环境标识、项目名、数据库、GOC 地址、入口网段与升级组不可重配。
2. 严格配置解析 `deploy/site.ini.example`：UTF-8 INI、每行一项、关插值、拒未知键/重复键/占位值；错误只显示字段名与修正方法，不回显值；只读集成与升级组为成组字段。派生 `review.env`（0600）与安装记录 `install.json`（进度与镜像摘要脱敏保存），全部包外保存、禁止回填交付包。
3. 打包器 `deploy/package_goc.py`：五镜像（前后端新标签 `:goc-r3`，`aios-adapter:1.0.0`，未变的 `goc-auth-service:1.0.0` 与文档解析镜像按已验摘要复用，钉死哈希不符即拒绝）；ZIP 11 成员、清单覆盖除自身外 10 项 SHA-256；禁止打入 `site.ini`、`review.env`、旧模板、证书、材料与模拟服务。
4. 编排 `deploy/compose.yaml`＋`deploy/listeners.yaml`：五容器（frontend/backend/aios-adapter/goc-auth/document-service）；仅前端发布 `127.0.0.1:8080`；`documents/goc/ai` 内部隔离网段，仅 goc-auth 与适配器有受控出站网段；适配器私有 CA 只读挂载选择器；goc-auth 启动即核对 GOC 源指纹，不符退出不接票据；后端环境严格校验（缺项或非法值拒绝启动）。
5. 升级与回退内置化：`--upgrade` 核对旧容器/卷归属与原配置（伪造或不符停在迁移前），沿用原三把密钥并为 AIOS 新增内部密钥，迁移至 `20261214_02` 后受限启动；`--activate` 仅当待办盘点 `blocking=0` 放行；失败保留状态与脱敏诊断，不自动删除库、卷或旧镜像；中断后按真实库版本/镜像/容器状态恢复，不凭进度记录跳过检查。
6. 手册重写：`deploy/GOC-HANDOFF.md` 重写为 R3 安装与交接手册（11 成员清单、site.ini、三状态结果、Nginx 接入、R2 升级、现场签收、只读观察、回退、脱敏反馈），原 R2 手册随 R2 包走；其中命令已按 R3 核对，本报告不转抄。

**关键代码索引**

| 位置 | 作用 |
| --- | --- |
| `deploy/install.py` | 校验/导入/迁移/启动/自检、检查点（`review.env.next` 原子替换＋`install.json`）、项目互斥锁、升级归属核对、激活盘点 |
| `deploy/site.ini.example`、`deploy/test_site_config.py` | 配置模板与严格解析用例 |
| `deploy/package_goc.py`、`deploy/test_package_goc.py` | 打包、清单与归档校验（classic/OCI-only/架构错误/错误摘要反例） |
| `deploy/compose.yaml`、`deploy/listeners.yaml`、`deploy/nginx-goc.conf` | 五容器编排、监听形态与 CA 选择器、入口 Nginx include 片段 |
| `deploy/check_goc_stack.py`（`--verify-profiles`、`--package-dir`、`--fixtures-dir`） | 交付栈 HTTP 回归：解压件真实调用安装器、临时项目自建自清 |
| `deploy/test_install.py` | 安装器用例（重跑不变性、迁移中断、检查点恢复、冲突标签、外族卷/坏 CA、代理网段修正） |
| `deploy/GOC-HANDOFF.md`、`deploy/goc-topology.svg` | 随包手册与拓扑图 |

**配置**：统一见第四节；安装器固定 `TLS_ENABLED=false`、`FRONTEND_BEHIND_PROXY=true` 并写入私有 `review.env`（现场核对、不修改）；新装生成设置加密、文档服务、GOC 调用、AIOS 四把独立内部密钥；升级沿用原三把密钥并只为 AIOS 新增内部密钥。

**第九阶段实测结果**（2026-12-14，含最终 ZIP 验证，真实现场另行验收）

| # | 项 | 结果 |
| --- | --- | --- |
| 1 | 部署单测 | `c2531f2` 的 Linux 部署套件 28/28 通过。Windows 同集 19 通过、9 跳过，不合并计数 |
| 2 | 断网冷机装载 | 在断开外网的专用 Docker 守护进程上，候选归档五个交付标签全部缺失时，`--check` 确认后由 `install.py` 冷导入五镜像、完成迁移并启动五服务；入口未配置时单独提示「应用已安装，入口待配置」 |
| 3 | 真实同机入口 | 接入真实同机 HTTPS Nginx（TLS 在入口终止），`nginx -t` 与外部健康检查通过；配合模拟 GOC、模拟 AIOS 与 PostgreSQL 15.9 |
| 4 | 主机 ACL | 隔离演练证实容器分网本身挡不住按 IP 直连：另行配置宿主机出站规则后，后端无法直连模拟 AIOS、仅适配器可达。**网络分离不能代替 ACL**，此项已列入现场检查要求 |
| 5 | 重跑不变性 | 连续重跑安装器两次：五个容器、五个数据卷、内部密钥与登录会话均保持不变；不重复迁移、不清会话 |
| 6 | 合成全链路 | 合成材料经 HTTPS 入口完成上传→分类、提取、评分、摘要→报告可读；材料不足时审核结论为「未通过」，与任务流程成功明确区分（流程成功≠审核通过） |
| 7 | 故障边界 | 停适配器、模拟 AIOS 后，主动试调失败。模拟 GOC 停机时新换票失败。三种停机期间，已有有效会话仍能读取历史报告。恢复后再测通过 |
| 8 | 双环境隔离 | 另一套独立项目＋独立库：同名模拟用户分别建档（同名不同 ID 各自建档）；第一套 Cookie 在第二套只得匿名会话、受保护接口 401；第二套误指第一套库时，安装器在迁移与消费前停止 |
| 9 | R2 备份与恢复演练 | 同批 `pg_dump` 与五卷备份已在独立副本恢复，数据库版号 `20261213_01`，作废旧会话并逐卷核验。隔离条件下四个旧服务启动后停写，再使用最终包完成受限升级与激活 |
| 10 | 受限升级与激活 | 从 R2 受限升级至 `20261214_02`：受限窗口业务一律 503 拒绝；待办盘点 `blocking=1`（一条合成待办）时拒绝激活；消除该合成待办后 `blocking=0` 激活成功；原三把密钥保持不变 |
| 11 | 中断与 CA 修正 | 补测三种中断（配置只写一半、迁移后中断、容器启动失败）：重跑沿用原密钥、已完成的迁移不重复执行；同一 CA 路径替换证书内容时触发适配器更新，避免沿用旧证书；首次启动填错代理网段可用 `--reconfigure` 修正并保留原密钥 |
| 12 | 最终包 | 安装器与 CA 变更已包含在内。断网冷导入、两次重跑、合成全链路和恢复副本升级通过。[包摘要和测试结果](GOC-R3-最终包核验.md) |

## 四、配置说明

**现场唯一输入 `site.ini`**（包外私有，`--init` 生成或 `--config` 指定；严格解析，错误只报字段名）。

| 分组 | 必填 | 说明 |
| --- | --- | --- |
| `[site]` | `ENVIRONMENT_ID`、`PUBLIC_ORIGIN`、`NGINX_TRUSTED_CIDRS` | 唯一环境标识（安装后不可变）；浏览器 HTTPS 源（与菜单登记一致，Host 混用会被拒 400）；前端实际看到的同机代理来源网段（默认编排填网关 `/32`，禁 `0.0.0.0/0`；填错过窄经入口全 400、过宽伪造转发头生效） |
| `[postgresql]` | `DATABASE_URL` | `postgresql+psycopg://用户:编码后密码@主机:5432/库名`；主机须容器可达（禁回环地址）；新装为空专用库，升级沿用原库 |
| `[goc]` | `GOC_VERIFY_URL` | 现场 `findUserByToken` 完整地址（不含令牌与查询串）；安装后不可重配 |
| `[aios]` | `AIOS_HOST`、`AIOS_SDK_API_KEY`、`AIOS_ASSISTANT_ID`、`AIOS_EXTERNAL_USER_ID` | 服务 HTTPS 源、SDK 密钥原值（无需 URL 编码）、专用助手 ID（禁止自动选第一个）、服务调用身份；安装后不可重配 |
| 可选 | `PROJECT_NAME`、`INGRESS_PREFIX`、`SETTINGS_ALLOWED_CLIENT_CIDRS`、`AIOS_CA_FILE`、`AIOS_TOKEN_TTL_SECONDS`/`AIOS_TIMEOUT_SECONDS`、`AIOS_MAX_CONCURRENCY`、`AIOS_HANDOVER_ENABLED` | 项目名（升级必须与旧一致）、入口网段、设置来源、私有 CA 宿主绝对路径、票据/超时、并发上限（平台与适配器同参）、交接发送许可（默认 false） |
| `[integration]` | 台账令牌独立；只读集成四项成组 | 新装留空＝不启用；升级留空＝沿用原配置，不默默清空 |
| `[upgrade]` | `PREVIOUS_ENV_FILE`、`PREVIOUS_COMPOSE_FILE`、`BACKUP_REFERENCE` | 仅升级，三项成组；原配置与编排绝对路径＋已核验备份标识 |

**密钥与派生**

- 新装生成四把独立内部密钥：设置加密、文档服务调用、GOC 调用、AIOS 内部调用；升级沿用原三把并只为 AIOS 新增。均保存在包外私有文件，禁止手改 `review.env`、禁止回填交付包或外发。
- `DATABASE_URL` 密码按 URL 规则百分号编码；其余文本值按原样填写，安装器安全传递到容器，现场不需再转义。
- 部署参数由 `site.ini` 派生并显式注入（`REVIEW_ACTIVATION_MODE`、`AIOS_*`、绑定三项等）；应用自身 `.env` 不承载 AI 秘密，旧键被忽略。`REVIEW_ACTIVATION_MODE` 不列入任何模板，普通设置页面无法解除受限。
- 平台侧固定值：TLS 在入口 Nginx 终止，安装器固定 `TLS_ENABLED=false`、`FRONTEND_BEHIND_PROXY=true`、仅发布 `127.0.0.1:8080`；适配器地址为常量 `http://aios-adapter:8000`。

## 五、本轮复跑记录（2026-12-14，第九阶段期间）

主负责人在第九阶段期间回查前序阶段改动时复跑以下专项；各次运行独立记录、不相加，每项通过只证明其自身范围。

| 复跑项 | 环境 | 结果 |
| --- | --- | --- |
| 独立鉴权服务用例（`10-goc-auth-service` tests） | 本机 | 10/10 通过 |
| AIOS 适配器全仓用例（`11-aios-adapter` tests） | 本机 | 24/24 通过 |
| 平台 Windows 六文件专项 | Windows 本机 | 67 通过、10 项因缺少 PostgreSQL 测试配置跳过；不与 Linux 全量回归计数相加 |
| 前端 `npm test` | 本机 | 15/15 通过 |
| Chrome 合成回归（真实 Chrome 拦截模拟，全部请求拦截、不监听端口、不使用真实凭据） | 本机 | 合成双标签换人、429 重试、缺标记、前进后退与退出均通过 |
| `deploy/check_goc_stack.py --verify-profiles` | Linux（模拟 GOC） | 通过（HTTP 层档案/标签核验；不替代浏览器级与现场） |
| 平台七类 AI 调用与两类摘要队列（平台检查脚本） | Linux（隔离 PostgreSQL＋容器内模拟） | 通过：消费者真退出后重启不补发、租约过期计数不增（21）、旧模型直连地址命中 0 |

回查范围与结论：

- 覆盖阶段五 F1–F6、阶段六两处阻断修复（会话 ID 归一、嵌套一致性）、阶段七非阻断建议、阶段八 P1–P3（预算收敛、分类并发、环境严格校验）与 M1–M7、评分引用收紧建议。
- 结论：未发现需要整体撤回的改动；随包手册中少数命令已随 R3 重写核对（以包内手册为准）。
- 复核口径：`296d707` 及更早区间的历史独立复核结论照旧保留；其后增量按最新决定由主负责人自行完成最终复核，未宣称独审通过。

## 六、排查方法（分层读数与错误码）

### 6.1 分层读数

具体命令一律以随包手册 `deploy/GOC-HANDOFF.md` 第 10 节为准（只读边界、日志查看与脱敏同节），本报告不转抄命令。读数自下而上逐层确认：

| 层 | 读什么 | 正常读数 | 异常时先看 |
| --- | --- | --- | --- |
| L0 私有文件 | 包外私有目录与文件权限 | 目录 700、`site.ini`/`review.env`/`install.json` 均 600、属主为部署用户 | 权限漂移先纠正再继续，勿手改内容 |
| L1 编排与容器 | 五容器状态 | 全部 `Up (healthy)`；仅前端发布回环端口；无不明项目 | `Exited` 先记退出码与时间，再按服务查日志；不自行重启或清理 |
| L2 健康探针 | 本机与外部入口健康接口 | HTTP 200 且 `"status":"ok"`。受限时另有 `"mode":"restricted"` | 本机 503 先查数据库连接。外部不通先查 Nginx 证书、include 和 Host |
| L3 匿名会话 | 会话状态接口 | `{"state":"anonymous"}`；入口页提示从 GOC 菜单进入 | 有残留会话先核对是否本人，不当作故障清除 |
| L4 登录/换人/退出（主动联调） | 双用户菜单进出 | 自动建档、地址栏净化、换人生效、退出回匿名、门户不受影响 | 冲突码见 6.2；属写库操作，先与部署负责人确认 |
| L5 链路观察 | 文档服务连接测试、AIOS 状态展示 | 连接测试 `ok`；AIOS 状态仅展示配置与最近试调（打开/轮询不触发推理） | 适配器 unhealthy→适配器日志（配置未就绪即 503） |
| L6 日志脱敏 | 按服务和时间范围查看 | 适配器请求日志仅记请求 ID、状态码和错误码。各服务的请求 ID 可能不同 | 先确认日志非空。外发前人工排查票据、密钥、Cookie、材料及模型输入输出。保持两个入口前缀的访问日志关闭 |

对齐一次报错：记录响应 `X-Request-ID` 与时间点 → 按 L1→L5 分层定位 → 到各服务日志查同一时间点；反馈时按第十节模板回传。

### 6.2 错误码速查

| 错误码 | HTTP | 含义与先看 |
| --- | --- | --- |
| `UPGRADE_RESTRICTED` | 503 | 受限窗口内仅健康检查放行；核对激活条件（待办盘点）而非重试业务 |
| `AUTH_UNAVAILABLE` | 503 | 鉴权服务不可用或调用密钥错误 |
| `GOC_TOKEN_INVALID` | 401 | GOC 明确拒绝令牌；从菜单重新进入 |
| `GOC_UNAVAILABLE` / `GOC_BAD_RESPONSE` | 502 | GOC 网络异常或响应与约定不符；查 goc-auth 出站连通与日志（含 DNS/TLS） |
| `GOC_IDENTITY_CONFLICT` | 409 | 同名异 ID 或 ID 被占用；属预期保护，按现场账号规则核实，不自动重试 |
| `UPLOAD_SESSION_CHANGED` | 409 | 上传会话标签不符；重新选择材料，现有登录不受影响 |
| `INTERNAL_AUTH` | 401 | 平台→适配器 Bearer 错误 |
| `INVALID_REQUEST` / `REQUEST_TOO_LARGE` | 400 / 413 | 用途/超时/载荷不合法或请求体超 2 MiB |
| `CONFIG_NOT_READY` | 503 | 适配器配置缺项、地址非法、限额非法或 CA 不可读 |
| `ADAPTER_BUSY` / `AIOS_RATE_LIMITED` | 429 | 并发上限或上游限流；平台与适配器上限一致时不应出现，出现即容量问题 |
| `AIOS_UNAVAILABLE` / `AIOS_BAD_RESPONSE` / `AIOS_ACCESS_DENIED` | 502 | 换票网络失败 / 响应或流不符 / 凭据错误（不外传上游 401） |
| `BUDGET_EXHAUSTED` | 504 | 预算耗尽（含排队与等待） |
| `AI_CLASSIFICATION_LIMIT` | — | 分类批次超上限，本轮任务终止，不截断出报告 |
| `REVIEW_RUN_QUARANTINED` | 409 | 历史轮次已隔离，禁止重新生成 |
| `SUMMARY_SOURCE_QUARANTINED` / `SUMMARY_SOURCE_MISSING` | 409（重试）/展示 unavailable | 继承摘要来源受限或缺失；在新一轮审核重新提交对应清单，后台不补算 |
| 摘要失败码（`ASSET_SUMMARY_*`、`MILESTONE_*` 等） | — | 失败可见、可人工重试（新建尝试与新会话）；中断提示手动重试 |
| `GOC source fingerprint mismatch` | 容器退出 | `GOC_VERIFY_URL` 与源指纹不符；核对注入值，容器退出期间不接票据 |

现场高频症状对照（详见手册第 10 节排错起点速查）：goc-auth unhealthy→其日志（地址格式/源指纹）；backend unhealthy→数据库链路；登录 `GOC_UNAVAILABLE`→出站 DNS/TCP 或 429/5xx；AI 调用 502/429/504→后端日志错误码与配额参数；外部入口 400→`NGINX_TRUSTED_CIDRS` 或 `Host` 与 `PUBLIC_ORIGIN` 不一致；上传/解析失败→超限额（40 MiB/300 页）或解析异常。

## 七、联调与回退

### 7.1 现场联调

安装器分别报告应用健康、外部入口和现场联调状态。外部 HTTPS 入口仍可能待配置。真实 GOC 与 AIOS 由现场按手册第 9 节逐项验证。

1. **入口与菜单**：引入随包 Nginx 片段至现场 HTTPS 站点；登记菜单地址 `{PUBLIC_ORIGIN}/smc/?isAddShsncToken=true`；确认 `Host` 与 `PUBLIC_ORIGIN` 一致、`NGINX_TRUSTED_CIDRS` 与实际来源一致（可用只读网络检查核对网关）；两个前缀访问日志保持关闭。
2. **限制入口来源。** 平台校验 Host、代理转发头和写请求的 Origin，设置页还受允许来源网段约束。所有 GOC 用户同权，需在 Nginx 或防火墙限制两个前缀的访问来源，保持 8080 仅本机可达。
3. **主机 ACL（从隔离演练得出的硬要求）**：容器网络分离不能代替 ACL——需在宿主机/防火墙配置出站规则，使后端无法直连现场 AIOS、仅适配器可达 AIOS；后端仅放行已登记依赖（数据库、内部服务）。
4. **GOC 登录**：两名测试人员验证同名复用、首次自动建档、权限一致、换登与退出；核实用户名大小写稳定性与上游 `userId` 是否出现/变更；同名异 ID 或 ID 被占用得 `409 GOC_IDENTITY_CONFLICT`，属预期保护；菜单回调 token 中 `+` 必须编码为 `%2B`。
5. **AIOS 接入与能力**：服务地址与 CA 信任链、助手授权、服务身份、票据有效期；用合成样本验证 JSON 结构、上下文与输出上限、并发、限流与耗时；按实测调参，禁止悄悄裁掉材料；助手应无工具、无自动执行、无跨会话记忆（现场验证）。
6. **故障边界。** 在隔离测试环境模拟适配器或 AIOS 不可达，确认登录、历史查询仍可用，依赖推理的操作明确报错。请勿为演练停用现场共享服务。
7. **容量**：文档解析限额（40 MiB/300 页）与总超时按实测确认；升级/新装前按手册完成同批备份与恢复演练。

签收记录要素：环境、包摘要、阶段、时间、现象、请求 ID、错误码、预期与实测、是否恢复；三状态（应用/Nginx 外部入口/现场联调）分别签收，测试与生产分别注入参数并核对五镜像摘要一致。一轮获准的代表性合成审核完整跑通后，再考虑开放真实业务。

### 7.2 回退

先停写并保留当下数据库和五卷的同批备份。**启动失败也可能发生在迁移之后。** 由数据库管理员核对目标库归属和 `public.alembic_version` 中的实际版本，再按下表处置。全程禁止 `down -v`。

| 情况 | 处置 |
| --- | --- |
| 版本缺失、未知或数据库归属不符 | 保持停服，核对连接目标与备份，禁止覆盖 |
| 原库确认为 `20261213_01` 且尚未迁移 | 保留现场，核实旧配置、原卷和旧镜像。按下方隔离要求决定是否启动诊断副本 |
| 已迁移至 `20261214_02`，尚未激活 | 停止 R3 并保留卷。恢复升级前同一批次的数据库、五个数据卷、原配置与密钥，核对旧编排和镜像 |
| 已激活后 | 先停写、备份新增数据并确认差异处理，再按上一行恢复；禁止直接覆盖 |
| 恢复备份后重新启动任何版本前 | 由数据库管理员在恢复库中显式作废 `platform_auth.goc_sessions` 的旧会话，防止备份中的会话摘要让旧 Cookie 恢复有效。保留用户档案和历史记录 |

**R2 恢复限制**。本轮在断网隔离环境恢复了旧库和五卷，启动四服务后停写并完成 R3 升级。R2 仍有模型直连能力，恢复副本必须作废旧会话、封禁直连、停用审核与后台外发，不能证明隔离有效就保持停服。

升级阻断即停：身份错配、数据串用、旧地址命中、AI 故障仍出正式结论、校验失败或数据损坏时，立即暂停新增审核与对外写入，保留脱敏证据并确认迁移是否已执行；先评估回退，不反复重试迁移。

## 八、单列边界（本地已验证 / 未验证）

| 边界 | 界定 | 本地已验证 | 未验证 / 待现场 |
| --- | --- | --- | --- |
| 五服务（部署形态） | frontend 仅发布 `127.0.0.1:8080` 并做 `/smc_api/`→`/api/` 同源代理；backend 无宿主端口，位于 ingress/documents/goc/ai 内网；aios-adapter 为唯一 AI 出口（受控出站网段）；goc-auth 仅 goc/goc_egress 且启动即核对 GOC 源指纹；document-service 仅 documents 网段（2 vCPU/2 GiB、单文件 40 MiB、PDF 300 页） | 冷机断网装载五容器健康；端口/网络断言；镜像标签与摘要核对；停机恢复演练 | 现场 Nginx/证书/防火墙、真实依赖未接；跨机入口属例外场景需先评估 |
| GOC 登录 | 唯一入口 GOC 菜单；无密码、无角色、全员同权；8 小时会话；建档冲突表；部署环境绑定 | 模拟 GOC 全链路；双环境隔离与误指旧库拒绝；并发/冲突/补绑/失败注入 | 真实菜单结构、`userId` 稳定性、大小写、`%2B` 编码、真实业务码、门户注销是否联动撤销本平台会话 |
| AIOS 通道 | 仅适配器可达 AIOS；SDK 密钥仅在适配器；每次调用独立会话、严格一对一；chat-once；票据单飞与提前刷新；后端与适配器共用并发上限 | 契约测试、模拟栈两轮回归、故障矩阵、日志脱敏、断网冷机验证 | 真实字段与成功标记、`expires_in` 语义、空助手 ID 绑定有效性、最小权限、限流与计费停止 |
| 前端 | 移除旧 AI 输入与旧就绪判断；设置页仅展示状态，打开/轮询不触发推理；上传动作冻结会话标签；双标签广播同步 | `aios-settings` 等用例 15/15；Chrome 合成双标签/429/缺标记/前进后退/退出 | 实站摘要展示与真实材料下的交互（本地为合成环境验证） |
| 评分 | 无规则兑底；引用必须落在所引文档正文；数字按完整 token、符号保留；必需 AI 失败即任务 `failed`，不伪造结论 | 评分样例修正与回归；故障注入下无正式通过结论、旧基准不替换 | 现场真实材料规模下的表现与调参 |
| 摘要 | 认领/租约/发送前复核；消费者、历史回填与重启不自动补发；人工重试新建尝试；继承摘要与接口回填来源隔离 | 消费者真退出、租约过期、重启不重放（控制面计数 17/17/19/20/21/21）；隔离来源展示与 409 | 现场数据量与生成时长 |
| 历史隔离 | `ai_quarantined` 存量隔离：不消费、不通知、不回填、不可从设置解除；待办 `blocking>0` 拒绝激活；迁移事务清空旧会话 | 受限 32 秒窗口无外发；盘点只读且区分隔离行；激活盘点实测 | 大库迁移时长与锁行为；现场旧库放行范围决策 |

## 九、未验证条件与风险（汇总）

1. **版本核实**。最终 ZIP 已验证。现场须从可信渠道核实 [SHA-256](GOC-R3-最终包核验.md)，并确认导入后的运行版本和交付包一致。
2. **真实环境未接**：真实 GOC、真实 AIOS、现场数据库与现场入口证书均未接入；所有本地结论基于模拟 GOC、模拟 AIOS 与隔离 PostgreSQL 15.9。
3. **生产边界**。本地恢复使用合成数据，未在生产业务库演练迁移、回退或数据合并。
4. **协议假设待现场确认**：AIOS 字段、成功标记、`expires_in`、空助手 ID、401 语义、限流与计费停止行为；GOC 返回字段、业务码与菜单行为。
5. **性能与容量**。现场需评估大库迁移时长、锁等待、长材料、新请求配额、限流与超时。
6. **运行计数**。不同系统的结果分别记录。最终部署套件在 Linux 通过 28 项，Windows 通过 19 项、跳过 9 项。
7. **权限边界**：所有能进入平台的 GOC 人员权限相同，现场须核对门户菜单授权范围并以入口来源限制收敛；台账与只读集成仍用独立机器凭据。

## 十、现场脱敏反馈模板（回传开发）

回传前必须删除（出现即先脱敏再发送）：任何密钥与凭证（SDK/内部调用/GOC 调用/台账与只读令牌、数据库连接串、`site.ini` 与 `review.env` 任何内容）；Cookie 值（只可写属性名）；URL 查询串（尤其含 snc-token 的回调与菜单地址，只写路径与参数名）；业务正文（材料、报告、检查项明细、提示词、模型输出、SSE 原文）；真实姓名与 GOC 显示名（用「用户A」「用户B」或岗位代称）；GOC/AIOS 地址可只写主机名或网段。

```text
环境/日期：
包文件名与 SHA-256 前 8 位：<包名>.zip /
类型：新装 / 升级 / 激活 / 回退

分层读数（对照随包手册第 10 节逐层执行，只回传结论）：
- L0 私有文件权限：正常 / 异常（现象）
- L1 五容器状态：全部 healthy / 异常（哪个容器、退出码）
- L2 本机健康 / 外部入口健康：各自状态码
- L3 匿名会话读数：
- L5 文档服务连接测试 / AIOS 状态展示：
- L6 日志脱敏抽检：确认无密钥/Cookie/材料标记（人工复核）

步骤核对（是/否/不适用）：手册第 6 节清单逐项 + 第 9 节对应分项
异常记录：
- 现象与时间点：
- 状态码与错误码：
- X-Request-ID（如可见）：
- 相关容器日志片段（已脱敏）：
- 现场已尝试的排查与初步判断：
```

结论只陈述已执行的检查与实际观察结果；未执行的项如实标注，不写「通过」。

（完）
