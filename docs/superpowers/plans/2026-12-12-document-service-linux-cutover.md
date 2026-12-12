# 任务四 · 纳管平台 Linux 容器化与文档服务切换

日期 2026-12-12。基线为平台 2c572ee 与工作区的内网 HTTP 及同目标协议切换修订，配套文档服务 aa57d2e90b5c。上游契约与材料对照见[接入总方案](2026-12-11-document-service-integration.md)。交付范围为可发布代码、镜像配置和隔离演练，现场停机、生产库升级、正式流量切换由运维在验收后执行。保留现有平台、数据库、WSL 容器、凭证和原件，不把原始材料及凭证放进构建上下文或测试报告。

## 隔离验收记录

2026-12-12 在 WSL RockyLinux 使用隔离的 Compose 项目、PostgreSQL 15.9、测试证书、合成材料和固定模型。文档服务为 `aa57d2e90b5c`，镜像 ID 前缀 `cdb332316afd`，实际限制为 2 vCPU、2 GiB、40 MiB 上传及 300 页。最后运行的后端镜像 ID 前缀为 `ea3d7ea9d9f0`，前端为 `21043ce1b522`。仅在测试环境验证了升级与回退，未切换生产流量。

| 环节 | 结果 |
| --- | --- |
| 网络与登录 | 平台只发布 HTTPS 前端，后端与文档服务没有宿主机端口。三个容器均使用 UID 10001。初始密码外部登录和伪造回环被拒，使用前端容器内 TLS 回环完成首次改密，外部重新登录获得 Secure 会话。跨源写入与错误 Host 均被拒。 |
| 设置与浏览器 | 未配置、错误 Token 和有效凭证分别覆盖。两份设置页 Playwright 脚本使用模拟 API 运行通过。另用 Chromium 经隔离平台 HTTPS 入口登录，在宽屏与 390 像素视口分别测试已保存设置和当前草稿，真实服务均返回 `ok`，Token 输入框保持空白。另用真实设置 API 将同一主机和端口的协议从 HTTP 改为 HTTPS 再改回，每次仅提交地址，恢复 HTTP 后鉴权探针通过。 |
| 审核 | 混合包列出两个旧版文件，确认后首审、复审各完成一次，索引均为 `partial`，各 14 块。四格式包直接入队并发布 14 块 `ready`。同类输入在恢复或重建前后分别核对 10 个检查项，分数、通过状态和缺项相同。合成 ZIP 生成时间不同，混合包的联系人差异来自测试时关闭脱敏。再次使用重建前完全相同的 ZIP 字节并固定脱敏设置，10/10 个检查项的分数、通过状态、缺项和完整字段 JSON 全部一致，文档索引为 `ready`。固定模型没有生成符合格式的进度摘要，未验证真实模型的判断质量。 |
| 证据与报告 | 下载了 5 份模板，两份中文报告各 9 页。两条审核证据分别追溯到第 1、2 轮，PDF 可读但返回 `evidence_not_found`。另用可精确匹配的原句在 DOCX、XLSX 和原 PDF 中各命中 1 处高亮，同名 Word 文件正确选中深层成员。 |
| 停服与恢复 | 停止解析服务后，两个 Office 预览均为 503，新任务以 `DOCUMENT_SERVICE_UNREACHABLE` 失败且未建轮次，旧报告摘要不变。服务恢复后探针、预览和重新提交成功。完整包索引失败时保留旧快照，重排后恢复 `ready`。混合包重建仍存在旧版缺口，发布受阻并保留已有 `partial` 快照。 |
| 重建 | 配置目录原子替换和备份权限均为 0600，重建后可读取。数据、日志、输出、设置及上传卷可写。5 份原 ZIP 的 SHA-256 未变，旧日志可读。模拟中断分别产生 `UPLOAD_INTERRUPTED` 与 `REVIEW_TASK_INTERRUPTED`。合成通知使用替身重复调度只调用一次，实际外发为零。 |
| 升级与回退 | 空库先升级再初始化管理员。协调器运行时升级锁拒绝迁移，第二个容器无法取得同一协调器锁。另从合成历史库构造 `20261212_01` 备份，使用 `2c572ee` 的后端代码先登录回查，升至 `20261212_02` 后网页 Token 仍可解密，`gb18030` 覆盖移至审核组，旧路径被清除。恢复原数据库与上传快照后旧代码再次登录，两轮历史报告及 5 份 ZIP 摘要一致。旧版需在部署层明确授权相同的 HTTP 基址。 |

在最后一次原 ZIP 重放和协议切换前，平台文件日志中采集了 73 条文档服务调用记录，65 条成功。故障演练记录了 5 次无法连接、1 次探针超时、1 次未配置和 1 次鉴权拒绝。4 次本地排队合计 1461 毫秒，单次最长 503 毫秒。没有上游繁忙或重试。成功请求 `a6f941c64ead494ba1d4a74be3d09c5c` 在两端日志匹配。检查 111 份平台日志未发现本次临时文档 Token 和模型密钥原值。抽取的 cgroup 最高内存读数约为后端 365 MiB、文档服务 263 MiB、前端 47 MiB。重建会重新计数，这些数据只描述本次合成样本。

### 最终回归与审查

Windows 全量执行 `backend/tests`，使用独立 PostgreSQL 与专用测试文档服务，**959 项通过，0 失败，0 跳过**，耗时 620.04 秒。前端生产构建、两套 Node 回归、两套设置页 Playwright 脚本、真实登录与连接探针通过。镜像内 `pip check`、Compose 配置校验和 `git diff --check` 通过。

- 首轮 9 个失败中，资产和工作进程旧用例依赖本机解析，已改为真实回环 HTTP 夹具。原 PDF 用例显式设置隐私开关，根配置模板同步移除旧字段。历史 `test_domain_catalog.py` 调用了已更名的私有迁移函数，已修正为 `_migrate_upload_fields`，保留原幂等与报告不改写断言。
- 后续全量中 Windows 的 AI 超时测试在请求到达测试服务器前触发了 3 秒预算。测试预算改为 10 秒，增加超时类型和耗时下界检查，保留请求到达、进程释放、并发槽与工作目录断言，生产时限未改。两项依赖本地旧目录的模板测试改为读取随平台发布的 BM、S、OS 压缩包，并按现行工作表及表头验收。最终计数只取最后一次完整回归。
- 复核修正了设置页按钮说明、旧版 HTTP 配置回退要求、Windows 停服升级步骤及容器首次改密说明。配置核验命令只输出字段名。发布前仍需现场备份、业务样本复核和正式切换。

### 复核步骤

1. 依照[部署说明](../../../deploy/README.md)使用独立项目名、新卷、私有配置和空白数据库。文档服务使用固定镜像与专用测试 Token。启用资产索引，关闭审核通知与交维发送，模型指向隔离的固定响应服务。
2. 在项目根目录准备隔离测试进程。将 `PLATFORM_ENV_FILE` 指向临时文件，`DATABASE_URL` 指向临时数据库，`POSTGRES_TEST_ADMIN_URL` 使用具有建库权限的测试实例。设置 `TEST_DOCUMENT_SERVICE_URL` 和配套的 `TEST_DOCUMENT_SERVICE_TOKEN`，两项都指向专用测试服务。测试进程需可达该服务，可以另开仅绑定回环的实例。不要把凭证放入命令行。
3. 运行 `python -X utf8 -m pytest -q --tb=short -ra backend/tests`，再运行 `node frontend/tests/document-service-url-reuse.test.mjs`、`node frontend/tests/settings-save-scope.test.mjs` 和 `npm --prefix frontend run build`。两份 `frontend/tests/settings-*.e2e.js` 各自提供 Playwright 页面函数和模拟接口。
4. 从真实平台入口测试服务连接，用含 DOCX、XLSX、PDF、TXT 的合成 ZIP 分别执行正常提交和添加 DOC、XLS 后的确认提交，记录任务及轮次 ID。按第四节重复停服、重建和回退。比较时固定模型、脱敏设置与 ZIP 字节，分开核对评分、原句、来源和 PDF 高亮。

## 一、先验证容器运行环境

- [x] 用平台根目录白名单构建前后端镜像，只纳入代码、依赖、规则、迁移文件及 `resources/material-templates` 所需模板。前端按 `ENTITY_INFORMATION_ENABLED` 构建 Vite 产物，后端同步读取同次构建的 `frontend/dist/settings-build.json`。平台不安装 Office，补齐 Linux 时区数据与报告可用的中文字体。验证模板可下载、导出 PDF 中文可读、时间正确。
- [x] 两端非 root，显式设置容器监听地址、端口及前端运行时 `VITE_API_PROXY_TARGET=http://backend:8000`，仅发布前端。后端单实例单 worker，关闭 reload。持久化 `UPLOAD_DIR`、`OUTPUT_DIR`、`LOG_DIR`，保持原 ZIP 相对路径和子进程共享的 `.document-service-locks`，验证写权限与临时空间上限。部署配置保存在后端专用可写目录，启动加载与热重载使用同一路径。按 [env_file.py](../../../backend/services/runtime_settings/env_file.py) 验证同目录临时文件、备份及原子替换，避免单文件挂载或用卷遮盖代码。密钥只在运行时注入所需容器。
- [x] 为 [frontend_server.py](../../../backend/frontend_server.py) 增加直接 TLS 入口，证书与私钥只读挂载。两端保持 `proxy_headers=False`。前端校验入口 Host 与端口，清除外来转发头、`X-Settings-*` 和上传预占头，按实际连接重建来源与协议。后端 `SETTINGS_TRUSTED_PROXY_CIDRS` 仅含固定前端地址，显式配置允许的客户端网段和 `SETTINGS_ALLOWED_ORIGINS`。验证同源写入、Secure Cookie、跨源与伪造来源拒绝、上传预占释放、预览和探针断开取消。
- [x] 生产连接外置 PostgreSQL。演练使用独立 Compose 项目、数据库、卷、端口和临时凭证，显式指定配置，禁止继承工作区 `.env`。停协调器后在后端镜像的 `/app/backend` 目录依次运行 `python scripts/manage_database.py upgrade`、`python scripts/manage_database.py check`。验证缺迁移、升级锁占用或重复协调器时相应操作失败。空库另运行 `python backend/scripts/manage_admin.py init`，升级库保留现有账号。
- [x] [初始或临时密码](../../../backend/services/authentication.py)仅允许客户端和访问主机均为回环时使用。先验证外部初始登录返回 `AUTH_BOOTSTRAP_LOCAL_ONLY`，再从前端容器内访问 `https://localhost:<前端端口>`，校验证书并带相同 Origin 登录改密，随后经发布入口重新登录。演练证书覆盖两个入口。现场也可直接执行 `python scripts/manage_admin.py activate` 交互改密，只需证书覆盖发布入口，密码不进命令行或日志。不得把容器网关视为回环。
- [x] 对照总方案核实文档服务镜像 ID、revision 与实际限制（2 CPU、2 GiB、40 MiB、300 页）。服务端 `DOCUMENT_CLIENT_TOKENS` 单独分配平台令牌。后端通过 `http://document-service:8000` 和专用令牌实测就绪、合成解析及 Office 预览，确认上游收到请求后再清理候选版本机链路。文档服务不发布端口，平台启动和 `/api/health` 不依赖其就绪。

## 二、设置与历史升级

- [x] 从配置目录、加载、探针、UI 和 `.env.example` 移除 `LIBREOFFICE_PATH`、`ANTIWORD_PATH`、`ANTIWORD_MAP`、`OFFICE_AUTOMATION_ENABLED`、`OFFICE_AUTOMATION_TIMEOUT` 及专用的 `SETTINGS_TOOL_ROOTS`。保留 `document_tools` 组的 `DOCUMENT_SERVICE_URL`、`DOCUMENT_SERVICE_TOKEN`。测试接口只接受 `probe=document_service`，拒绝旧本机探针及旧字段写入。缺服务配置时仍能登录修复。
- [x] 在 `20261212_01` 后增加 Alembic 迁移。先为带历史数据的隔离库保存升级前配套快照。一个事务内把 `runtime_settings.groups.values_json` 中的 `ZIP_FILENAME_ENCODING` 从 `document_tools` 移至 `review`。有旧值才补建缺失的目标组，冲突保留目标值，移除源键和废弃工具覆盖，递增变更组的 version。保留其余字段、`secrets_json` 和 `runtime_settings.changes`。沿用原 `SETTINGS_ENCRYPTION_KEY`，验证旧网页 Token 仍可解密且绑定原目标。
- [x] 覆盖空库、仅旧值、两组冲突和迁移中断回滚。重跑升级不改版本，旧页面写入冲突。以带中文文件名的 ZIP 核实进程、网页、文件、默认 `gbk` 的优先级与非法编码校验。执行 `restore_file` 后重启，确认旧覆盖未复活。
- [x] 前端交由 Pi DeepSeek V4.1 Flash 1017 Max 实施。更新分组、设置测试夹具和宽窄屏用例，验证单独保存、草稿隔离、版本冲突、Token 轮换和 ZIP 编码恢复。分开验证部署锁定和网页配对，网页模式从进程环境省略服务两键，空串也会锁定。保留内网 HTTP/HTTPS 和网址规范化，仅显式切换协议且主机、实际端口与路径不变时可复用网页 Token，换目标须重新配对。

## 三、统一文档处理

- [x] 清理 [doc_parser.py](../../../backend/pipeline/doc_parser.py) 的本机分支和 `main.py` 调试入口 `parse_directory`。首审、复审、目录解析、懒加载、资产子进程的 DOCX/XLSX/PDF/TXT 通用解析与 Office 预览均走统一客户端。同步去掉 `asset_documents.py`、`source_evidence.py` 中按 `enabled()` 选择本机链路的逻辑。保留快照、预算、跨进程排队和类型化错误。
- [x] DOC/XLS 沿用上传跳过和确认规则。历史重建报告覆盖缺口，旧原件可下载，预览提示旧格式。移出并保留 `office_converter.py` 中解析和预览共用的签名识别，覆盖伪装后缀及加密文件。保留原 PDF 阅读与高亮、标准工作簿校验、发送前账号脱敏、时间和来源坐标、空占位契约。
- [x] 移除本机 COM、LibreOffice、Antiword 模块、转换会话与发行检查。核对 `project.bat`、`localinstall` 和依赖清单，保留 Windows 进程管理、业务读表及报告依赖。改写 `test_office_parsing.py`、`test_office_process_live.py`、`test_structured_doc_parser.py`、`test_source_evidence.py` 及设置、并发测试中依赖旧实现的用例。替代测试覆盖真实 HTTP、签名、超时、取消和清理，缺配置或故障时断言零本机回退。

## 四、验收、交付和回退

用清理后重建的候选镜像重复第一节检查。隔离环境启动前设置 `ASSET_QA_ENABLED=true` 以启用索引，使用临时固定模型响应，关闭外部通知及交维发送。

| 演练顺序 | 通过条件 |
| --- | --- |
| 同源正常流程 | 浏览器登录、测试草稿与已保存配置，真实上传含四种支持格式和旧格式的合成包，确认后完成首审与复审。核实非空索引、来源轮次、同名消歧、高亮、历史报告与原档。对照固定输入的字段、分数、清单和关键证据，无未解释差异。 |
| 故障 | 无配置、配对错误、错误 Token 分别核对 `DOCUMENT_SERVICE_NOT_CONFIGURED`、`DOCUMENT_SERVICE_CONFIG_INVALID`、`UNAUTHORIZED`。暂停文档服务，独立触发审核、索引和 Office 预览，保留错误码及可用的请求 ID。审核失败且不新增轮次，索引失败且不覆盖可读快照，预览返回明确错误。登录、设置、历史报告、原 PDF 与原档仍可读。区分文件处理超时和传输超时。 |
| 恢复 | 恢复服务并通过鉴权探针，再重提审核、重试预览。对指定失败轮次运行 `python backend/scripts/backfill_asset_indexes.py --run-id <轮次ID> --apply --retry-failed`，核对重排和索引发布，无重复审核。 |
| 重建与回退 | 保留卷重建前后端，核对配置解密、ZIP 摘要、历史报告、索引、日志及通知记录。中断的传输与排队或运行中审核分别核对 `UPLOAD_INTERRUPTED`、`REVIEW_TASK_INTERRUPTED` 和可重提状态。用合成通知记录验证去重，不外发。另从升级前配套快照恢复旧版，验证登录和历史回查。 |

- [x] 执行前端构建、设置页面及后端全量回归，PostgreSQL 测试指向隔离实例。逐项记录失败和跳过，单列总方案已知的 `test_domain_catalog.py` 旧迁移用例基线。保留脱敏的版本、复现命令、镜像内容和权限、开放端口、请求关联、耗时、队列等待、拒绝数及内存峰值。只清理本次创建的资源。
- [x] 实施后交 Pi GLM-5.3-Flash Max 按结果更新使用、API、部署、回滚和验收文档，最后由主审检查代码和文档一致性。
- [ ] 现场由运维停止新提交，排空在途任务或确认可重提，停旧协调器，配套备份程序、镜像、配置与密钥、数据库和持久目录。升级检查通过后固定已验收的服务版本与配置，再开放新任务。升级失败、关键证据或清单回归、服务故障误判、历史档案不可用或超限立即停止放量。停新协调器，先保护切换后新增数据，再按同一时间点的整套快照恢复，对账新增任务、档案及通知后重开入口。禁止新旧协调器并行或按请求回退。
