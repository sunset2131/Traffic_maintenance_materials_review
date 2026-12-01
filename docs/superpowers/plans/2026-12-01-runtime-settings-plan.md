# 纳管材料预审平台运行设置实施计划

> 实施时使用 `superpowers:subagent-driven-development` 或 `superpowers:executing-plans`，按任务逐项验证并勾选。提交与推送按本次实施授权执行。

**目标** 为内网使用者提供可读写的 `/settings`，覆盖现有应用配置，支持运行时即时生效、部署配置保存及变更查询。

**架构** 由后端字段名录统一定义类型、来源与生效方式。运行时字段的页面覆盖存入 PostgreSQL，启动和构建字段写回 `.env`。请求和后台任务在明确的边界捕获配置，Office、AI 和 SMTP 使用同一工作单元内固定的配置版本。

**技术栈** FastAPI、SQLAlchemy、Alembic、PostgreSQL、Vue、Vite、Windows PowerShell 启动器与项目便携运行时。

**依据** [运行设置设计](../specs/2026-12-01-runtime-settings-design.md)。

## 全局约束

- 内网使用者可读写全部业务及部署设置，无需额外登录或管理员角色。内网访问边界、可信代理、出站限制和凭证加密主密钥属于设置服务的部署基础设施。
- 页面覆盖 `.env.example` 的字段及当前应用支持的 `.env` 字段。兼容别名合并显示，未挂载功能或废弃字段注明实际状态。业务任务临时环境变量和操作系统通用环境变量不属于应用字段。
- 运行时字段优先级为真实进程环境变量、PostgreSQL 页面覆盖、`.env`、代码默认值。启动与构建字段取真实进程环境变量、`.env`、代码默认值。
- 页面保存为组内操作。混合存储的分组在界面分段保存；响应分别报告已生效、待重启或待重新构建。正在执行的工作保留已取得的配置。
- 对外响应、历史、日志、命令行和任务持久化记录不得含明文密钥。使用经允许的外联目标与服务器已安装的受信任办公工具。
- 当前工作区有其他启动器及前端改动。实施时保留已有变更；基于实际 `project.bat` 验证。所有数据库和外联验证使用隔离环境，不读取生产 `.env` 的值作为测试数据，不向业务联系人发送测试邮件。

## 文件与接口

下列标为新增的路径为实施落点。测试文件沿用项目的 `unittest`，浏览器验收走构建后的生产入口。

| 任务 | 新增或主要修改 | 对下游的接口 |
| --- | --- | --- |
| 1. 配置名录 | 新增 `backend/services/runtime_settings/catalog.py`、`backend/services/runtime_settings/env_file.py`；修改 `backend/config.py` | `FIELD_DEFINITIONS`、`read_env_file(path)`、`resolve_values(process_env, file_values, overrides)` |
| 2. 持久化和快照 | 新增 `backend/db/runtime_settings_models.py`、`backend/migrations/versions/20261203_01_runtime_settings.py`、`backend/services/runtime_settings/store.py`、`backend/services/runtime_settings/runtime.py`；接入 `backend/db/models.py` 和 `backend/main.py` | `SettingsSnapshot`、`capture_settings(groups)`、`save_runtime_group(...)`、`reload_env()` |
| 3. 内网边界与部署写入 | 新增 `backend/settings_router.py`、`backend/services/runtime_settings/boundary.py`、`backend/services/runtime_settings/deployment.py`；修改 `backend/main.py`、`backend/frontend_server.py`、`project.bat`、`.env.example` | `/api/settings`、`PATCH /api/settings/groups/{group}`、`/reload-env`、`/history` |
| 4. 审核 AI 和资产问答 | 修改 `backend/pipeline/ai_client.py`、`backend/pipeline/orchestrator.py`、`backend/services/review_task_manager.py`、`backend/services/review_task_runner.py`、`backend/services/process_control.py`、`backend/services/process_worker.py`、`backend/services/asset_runtime.py`、`backend/services/asset_qa_service.py`、`backend/services/asset_qa_ai.py` | 审核、问答与子进程捕获同一版本；问答独立并发 |
| 5. 邮件与通知 | 修改 `backend/services/email_service.py`、`backend/services/notification_service.py`、`backend/services/milestone_summary_manager.py` | 投递边界读取 SMTP 与通知联合快照 |
| 6. 文档及审核限流 | 新增 `backend/services/runtime_settings/document_tools.py`；修改 `backend/pipeline/doc_parser.py`、`backend/pipeline/office_converter.py`、`backend/services/source_evidence.py`、`backend/services/request_runtime.py`、`backend/review_task_router.py`、`backend/services/review_upload_service.py`、`backend/frontend_server.py` | `resolve_document_tools(snapshot)`；请求及转换的固定配置 |
| 7. 连接和工具测试 | 新增 `backend/services/runtime_settings/probes.py`；扩展 `backend/settings_router.py` | `POST /api/settings/groups/{group}/test` |
| 8. 页面与交付 | 新增 `frontend/src/components/views/SettingsView.vue`、`frontend/src/composables/useSettings.js`；修改 `frontend/src/App.vue`、`frontend/src/api/index.js`、`backend/frontend_server.py`、`docs/backend-api-inventory.md` 和 `README.md` | 直接打开 `/settings`，完成七分组交互及发布说明 |

## 任务 1　配置名录与解析

- [ ] 新增 `backend/tests/test_runtime_settings_catalog.py`。提取 `.env.example` 的有效键，断言每个键在 `FIELD_DEFINITIONS` 或显式别名映射中；扫描 `config.py`、`project.bat`、`frontend/vite.config.js` 与仓库内直接读环境的业务代码，补上如 `ENTITY_INFORMATION_ENABLED`、`HANDOVER_*` 的现有消费者。将已废弃字段和未挂载的交维功能单独注明。测试逐项检查字段所属分组、默认值、密钥标记和生效模式。
- [ ] 运行 `.\localinstall\runtime\python\python.exe -X utf8 -m unittest discover -s backend/tests -p test_runtime_settings_catalog.py`，先确认覆盖断言可以识别遗漏。
- [ ] 定义 `FieldDefinition(key, group, value_type, default, apply_action, secret, aliases, status)`。`apply_action` 使用 `live`、`restart`、`rebuild`、`restart_and_rebuild`，未挂载与废弃作为独立的 `status`。例如 `LIBREOFFICE_PATH` 为 `document_tools/live`；`DATABASE_URL` 为 `deployment/restart` 且敏感；`ENTITY_INFORMATION_ENABLED` 为 `deployment/rebuild`。
- [ ] 在注入 `.env` 前保存真实进程环境；将文件解析和类型转换用于启动、热重载和页面写入。兼容现有引号、空值、`MAIL_*`、UTF-8 与 Windows CRLF。对页面或重载候选拒绝越界值，不能提交后悄悄截断。
- [ ] 回归优先级。测试案例中进程 `AI_MODEL=process`、覆盖 `AI_MODEL=web`、文件 `AI_MODEL=file` 时得到 `process`；移除进程值后得到 `web`；恢复文件配置后得到 `file`。同层 `SMTP_HOST` 优先于 `MAIL_HOST`。

```python
def test_model_precedence(self):
    file_values = {"AI_MODEL": "file"}
    overrides = {"AI_MODEL": "web"}
    self.assertEqual("process", resolve_values({"AI_MODEL": "process"}, file_values, overrides)["AI_MODEL"])
    self.assertEqual("web", resolve_values({}, file_values, overrides)["AI_MODEL"])
    self.assertEqual("file", resolve_values({}, file_values, {})["AI_MODEL"])
```

## 任务 2　PostgreSQL、加密和即时重载

- [ ] 新增 `backend/tests/test_runtime_settings_postgresql.py`，沿用 `test_postgresql.py` 的 `POSTGRES_TEST_ADMIN_URL`，每用例建临时数据库。覆盖 `20261202_01` 升级、空库升级、同组冲突、不同组更新、事务回滚、恢复文件值、密钥保存和重启读取。另用临时 `.env` 测试背景重载、手动重载与无效文件保持原配置。
- [ ] 新增 `runtime_settings_groups` 和 `runtime_settings_changes`。分组行保存版本、非敏感覆盖和加密覆盖，每组更新锁定对应行，涉及其他组时按固定顺序加锁，核对有效版本后同事务更新并写历史。历史按分组和时间倒序查询，凭证只记录操作。迁移通过 Alembic 链加入，在实际开工时再次确认链尾。
- [ ] 使用 `cryptography` 的认证加密保存 API Key、SMTP 密码等运行时秘密。密文包含格式版本和随机 nonce，并以字段名作关联数据。主密钥由服务环境或受保护的部署配置注入；缺失时拒绝启用需要解密的配置覆盖。便携 Python 已可导入 `cryptography`；将它显式写入 `backend/requirements.txt`，并验证 `localinstall/manifests/requirements.txt` 和便携制品能独立安装后使用。
- [ ] 固定服务接口 `capture_settings(groups: tuple[str, ...]) -> SettingsSnapshot`。快照包含不可变值和跨组的有效版本令牌；在数据库提交后才对新工作可见。API 进程启动、单元测试、工作子进程分别初始化其来源，避免子进程再启动后台监控。
- [ ] 每 5 秒检查 `.env`，手动重载立即执行同样的读取和校验。读取落在编辑过程中时延后一次；失败只更新错误状态。组令牌包含本组及其依赖的有效文件字段，避免无关分组更改制造冲突。
- [ ] 使用 `python -m unittest discover -s backend/tests -p test_runtime_settings_postgresql.py` 跑实库验证，确认测试结果无因缺少 `POSTGRES_TEST_ADMIN_URL` 而跳过。比较加密前后字段的实际读取，确认持久层、审计和序列化结果中无测试明文。

## 任务 3　API、内网边界和启动配置

- [ ] 新增 `backend/tests/test_runtime_settings_api.py`，覆盖真实内网入口、外部请求伪造转发地址、非同源写入、缺失版本、字段级 `422`、过期版本 `409`、写入失败、回读脱敏及历史分页。使用临时 `.env` 模拟中文 Windows 路径、CRLF、未知键、文件权限错误及两个写入者。
- [ ] 在 `settings_router.py` 注册五个设计接口中的读取、保存、重载和历史。全组返回字段的 `key`、`label`、`value`、`source`、`apply_action`、`next_value`、`secret_configured` 与 `status`。秘密值一律省略。保存请求结构固定为 `group_version`、`effective_version`、`file_version` 与 `changes`，其中 `changes` 的字段动作使用 `set` 或 `restore_file`；省略字段表示保留。

```json
{
  "group_version": 3,
  "effective_version": "opaque-group-token",
  "file_version": "opaque-file-token",
  "changes": {
    "AI_MODEL": {"action": "set", "value": "review-model"}
  }
}
```

- [ ] 设置 API 校验部署声明的来源网段；`POST`、`PATCH` 同时校验显式允许的 `Origin` 和 JSON 请求类型。仅由受信任代理转交实际来源。内置前端代理先去掉来路可伪造的转发头，再按可信上游及实际连接重建设置 API 的来源信息。后端以可信直连代理为前提接受这些信息。设置相关响应使用 `Cache-Control: no-store`。联调验证直接打后端与经前端代理两条路径。
- [ ] 部署参数保存时，只替换所提交的合法键，保留文件注释、其他行、换行格式及已有别名。并发写入加同目录短锁，替换前重新读取文件版本，同卷原子替换。赋值禁止换行。保存前构造候选并依类型检查数据库目标结构、服务端口冲突或目录权限；数据库只进行连接与结构检查，目录只进行权限和存在性核验。
- [ ] 写入前生成受保护的 `.env` 恢复副本。文件写入与数据库历史分别回报；若文件成功且历史记录失败，界面明确显示待生效及历史记录错误，读取以文件当前版本为准。保存请求不启动服务、不迁移库、不搬目录。
- [ ] 校验启动器、后端、前端代理及 Vite 对同一候选 `.env` 的消费一致。让 `project.bat` 的 `Load-Config` 在存在外部环境值时遵循同样的优先级。数据库连接、端口和独立前端代理的 `PROXY_READ_TIMEOUT` 初版显示待重启；构建开关显示待构建。启动项与各实际消费者的启动快照比对；Vite 构建产物记录构建开关的实际值供后端比对，产物只包含已公开的构建标记。已有进程环境覆盖时，响应标明文件备用值及当前有效来源。

## 任务 4　AI、并发与子进程

- [ ] 新增 `backend/tests/test_runtime_settings_ai.py`，用假的供应商或传输记录地址、模型、超时、思考参数和执行版本。启动任务 A 后保存配置并启动任务 B，断言 A 全链路使用旧版本、B 使用新版本；另覆盖已排队未领取任务、重试、工作进程超时和回收。
- [ ] 在 `review_task_manager.py` 领取并准备启动审核时捕获任务配置；`review_task_runner.py` 和 `orchestrator.py` 传入审核阶段及工作线程。资产问答在 `asset_runtime.py` 成功领取请求时捕获自己的快照，传至 `asset_qa_ai.py` 及执行链。同步预填、摘要、交维进度等使用审核 AI 的路径在各自工作开始时捕获审核组。
- [ ] 修改 `OwnedProcess` 与 `process_worker.py`，新增可选的受控标准输入管道。先完成 Windows Job Object 或进程组归属，再放行当前启动门；子进程在执行操作前读取并关闭配置管道。父进程在全局进程锁外进行有时限的写入，失败时回收该子进程。保留现有非敏感调用参数文件；密钥不写入该文件或命令行。任务配置显式传到后续 AI、Office 或解析子进程。过期快照由持有它的工作结束后释放。
- [ ] 让缓存的 AI 客户端、能力检测和超时预算按通道及实际配置版本使用。新增配置不主动关闭正在使用中的客户端。仍使用现有审核重试与响应格式降级策略。
- [ ] 将问答执行线程的容量和领取上限分开。领取事务依据当前 `ASSET_QA_AI_CONCURRENCY` 与正在运行数判断；固定线程容量最多为字段上限 `32`，维护和索引工作保留其独立名额。降档不取消执行中的请求；升档可领取到新上限。`ASSET_QA_ENABLED` 首版待重启。
- [ ] 回归 `test_asset_qa.py`、`test_asset_qa_postgresql.py`、`test_review_tasks.py`，覆盖调整前后并发、线程与子进程中配置一致、AI 错误不输出凭证。

## 任务 5　通知与 SMTP

- [ ] 新增 `backend/tests/test_runtime_settings_mail.py`，使用 SMTP 测试替身，断言保存开关时不发信；关闭后已排队且尚未投递的审核通知不建立 SMTP 连接；已开始会话完成后保留状态。重开时无历史批量补发。
- [ ] 在 `milestone_summary_manager.py` 的派发边界和 `notification_service.py` 的手动入口读取 `NOTIFICATION_ENABLED`，真正发送前核对当前策略。继续兼容现有发送时间、联系人筛选和通知历史。以同一联合快照调用 `email_service.py`，在 SMTP 会话内共享凭证与 TLS 模式。
- [ ] 测试端点若直接验证 SMTP 通道，其仅做连接/登录或明确的测试投递，由任务 7 实现。测试走独立执行路径，避免触碰业务通知状态、联系人和重试队列。主动交维路由仍按现有未挂载状态处理。

## 任务 6　文档工具与审核运行限制

- [ ] 扩展 `backend/tests/test_office_parsing.py`、`backend/tests/test_source_evidence.py` 和 `backend/tests/test_review_tasks.py`。覆盖 LibreOffice 路径换后下一次转换使用新路径、旧转换不受影响、Antiword 路径与字符映射同时更新、Office 禁用后走现有兜底、上传中变更大小上限时使用已捕获限制。
- [ ] `resolve_document_tools(snapshot)` 统一处理 LibreOffice、Antiword、字符映射、COM 开关、转换超时和 ZIP 编码。对最终本地路径解析、候选文件名和可信安装目录作校验，拒绝目录逃逸、未认可的网络路径以及参数混入。LibreOffice 文档解析和证据预览均使用此处的同一规则，Microsoft Office 仍走现有受控 COM 流程。
- [ ] `request_runtime.py` 与 `review_task_router.py` 在请求开始读取上传大小、请求限流与空闲超时。上传会话填报、PUT 接收、压缩包校验使用一致的有效上限。`review_upload_service.py` 的入队上限在锁内核对。任务侧按领取时快照读取材料分类、文件时限、脱敏、检查项并发、ZIP 编码和索引时限。
- [ ] 当前 `frontend_server.py` 是独立进程。初版把它单独消费的 `PROXY_READ_TIMEOUT` 标为重启项；若同一上限也参与后端请求处理，名录给出端到端的统一生效方式。`UPLOAD_IDLE_TIMEOUT` 若两端共同约束，完成代理配置版本接入后才标为即时生效，否则保留待重启并写明原因。
- [ ] 在可用的 Windows 便携环境回归指定的现有用例。Office 实机测试分别验证转换完成、超时回收子进程，以及用两个配置连续做转换后未残留工具进程。缺少工具时用模拟用例验证服务逻辑并清楚记录实机覆盖缺口。

## 任务 7　测试动作和出站校验

- [ ] 新增 `backend/tests/test_runtime_settings_probes.py`，包含 AI URL、SMTP 和数据库部署目标的协议与白名单约束、DNS 解析目标与实际连接一致、禁止把旧凭证发给新目标、未知测试收件人、超时、限频、不返回异常原始正文。使用本机模拟服务验证，生产外部通道只由部署验收调用。
- [ ] 实现 `POST /api/settings/groups/{group}/test`。仅接受名录定义的测试类型。请求明确选择保存值或当前草案；若选草案，复用保存解析和校验，构造临时快照。测试响应提供结果码、状态、耗时和适合展示的提示，无持久化配置写入。
- [ ] AI 仅发送固定的短文本，验证当前模型与所配置调用方式。SMTP 默认连接、握手和登录；单独请求测试投递，要求明确收件地址并符合部署范围。Office 工具检查只调用已知探测动作，数据库检查只查询连接及 Alembic 版本。
- [ ] 对测试和真实调用共用目标验证。具体目标以服务器部署清单提供的协议、主机、端口与可信地址为准；校验后把连接限定到已确认地址并保留正确 TLS 主机校验。目标更改时要求新凭证或明确的目标专用部署凭证。恢复 `.env` 时按同样的运行时校验。

## 任务 8　设置页、部署与验收

- [ ] 为 `backend/tests/test_frontend_server.py` 增加直达 `/settings` 的集成用例，确认返回前端入口，同时未知 `/api/...` 保留后端状态。构建模式仅对已知 SPA 设置路径返回入口。开发服务与部署代理均能进入同一路径。
- [ ] 新增 `SettingsView.vue`、`useSettings.js`，接入现有 `App.vue` 的侧栏与导航。首次进入定位审核 AI；按 URL 查询参数或其他既有导航方式持久化分组，支持刷新和返回。定义七组入口，包括文档工具、审核与任务和部署参数。
- [ ] 表单按后端元数据渲染。支持中文名称和变量名查找；常用字段优先，高级项折叠；部署标签显示现用和待生效状态。秘密字段有单独的更换及恢复动作。发起保存前仅组装明确修改，保存成功后清空秘密草稿。离开未保存分组前提示，冲突时保留表单并提供重新载入。
- [ ] 接入文档工具检查、AI/SMTP 测试状态及修改历史抽屉。宽屏分组导航、窄屏选择器和单列字段的验收至少含键盘切换、错误聚焦与长路径换行。对于服务器参考页面，获准访问后只核对视觉和控件位置；验收记录如实注明是否有对照。
- [ ] 更新 API 说明与部署文档，列出字段名录、配置优先级、使用者范围、内网访问配置、恢复方法、PostgreSQL revision 和便携运行时前提。发布前生成完整 `frontend/dist`；若便携依赖制品缺加密库，同步制品并在隔离目录校验，而不是依赖服务器联网安装。
- [ ] 按下列命令完成项目级回归。测试数据库使用独立实例或可创建临时库的测试配置。真实服务器按停服、备份、升级、`check`、启动的顺序，由部署方实施。

```powershell
.\localinstall\runtime\python\python.exe -X utf8 -m unittest discover -s backend/tests -p "test_*.py"
npm --prefix frontend run build
git diff --check
```

## 验收矩阵

| 场景 | 通过条件 |
| --- | --- |
| 内网访问与配置全量 | 内网浏览器无需登录打开设置页。示例文件键与代码支持键的名录覆盖测试通过。外部来源不能调用设置 API。 |
| 即时切换 | 改动 AI、SMTP、通知或 LibreOffice 后，新启动的工作使用新值。正在运行的审核、问答、转换和投递延续其原快照。 |
| 手工修改 `.env` | 受监控配置在目标时间内重载。非法内容显示错误并保留上次生效值。页面覆盖及部署环境覆盖的来源可区分。 |
| 部署与恢复 | 端口、数据库等显示待重启，构建字段显示待构建。项目成功使用启动配置后待生效状态消失。可从受保护副本恢复，数据库与数据目录切换独立处理。 |
| 密钥和外联 | 配置与历史接口不返回明文。替换节点不复用旧目标凭证。Office 只能使用认可的安装路径。测试邮件只能到允许的测试地址。 |
| 并发和错误 | 同组陈旧版本返回 `409`。保存失败保留草稿，文件写入与运行时保存状态准确显示。降低问答并发不影响在途请求。 |
| 页面与产物 | 直达 `/settings`、刷新、分组定位、搜索、历史及窄屏键盘操作通过；生产构建可在便携目录启动。 |
