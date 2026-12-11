# 纳管材料预审平台性能优化实施计划

> 执行使用 `superpowers:executing-plans`。主代理实施后端，前端由用户指定的 Pi `magpie/opencode-go/deepseek-v4.1-flash`（Max，1017）实施。计划先经 `$grill-me` 自问自答复核，各端完成后联合审查。

**目标** 保护轻量读取的并发响应，减少首屏和时间线传输，降低标准清单翻页和监控命令的工作簿读取成本。

**架构** 按现有 Vue、FastAPI、SQLAlchemy 和 PostgreSQL 划分任务。先隔离普通读取和重处理，随后给页面提供兼容的精简投影与分页。工作表按行派生保留后续门槛。

**设计** [已批准的性能优化方案](../specs/2026-12-11-platform-read-performance-design.md)

## 不变量及复核重点

- 保留现有登录、权限、脱敏、归档、审核、复审、历史和外部 API 语义。现有 API 默认响应保持兼容，精简为显式参数。
- 现有普通数据库连接上限按配置计算，默认 10 个。`DATABASE_RESERVED_READ_CONNECTIONS` 默认将其中 3 个保留给普通读取和只读会话验证，主池使用其余连接且至少保留 1 个。设为 `0` 回到共池，改动在重启后生效。验收时明确实际配置。SQLite 仍仅作为现有离线工具或测试用途。
- 全局交维时间线首取 30 条，使用虚拟列表与底部增量加载。筛选重置分页，快速切换取消旧请求。系统登记簿保留一次加载及客户端筛选，本次不启用翻页控件或修改它的 API。
- 优先覆盖已结束任务恢复、认证池饱和、同任务事件在轮次创建时更换 ID、不同分页窗口、缺表与旧快照、来源域和表头合并，以及监控实际模板的输出对等。

## 任务 1 · 普通读取与数据库容量隔离（后端）

文件位于 `backend/db/session.py`、`backend/auth_router.py`、`backend/main.py`、`backend/review_task_router.py` 和 `backend/address_book_router.py`。

- [x] 在 `test_review_performance.py` 覆盖重处理槽占满时汇总成功，在 `test_review_uploads.py` 覆盖 GET 能报告已超期且维护线程可清理。确认和取消继续依赖现有写锁。
- [x] 增加 `ReadSessionLocal`，只读认证与适合普通读取的路由用预留连接。主池保留写、后台和文件请求。普通汇总使用预留连接。退出生命周期时清理读池。上传 GET 用只读方式投影超期状态，确认和取消在主池处理超期状态，定期维护继续回收。
- [x] 运行两组回归和真实 PostgreSQL 容量与并发验证。重处理返回带 `Retry-After` 的 `429`，容量释放后重试成功。

## 任务 2 · 兼容的时间线和报告精简接口（后端）

文件位于 `backend/services/milestone_timeline_service.py`、`backend/main.py`、`backend/services/review_store.py`。

接口契约如下。

- `GET /api/milestones?view=feed&limit=30` 和 `GET /api/systems/{id}/milestones?view=feed&limit=30` 返回基础事件、窗口内匹配条数 `total`、`limit`、`next_cursor` 和 `has_more`。游标固定首屏时间上界与筛选范围，失效返回 `400`，客户端重新取首屏。支持 `cursor`、`q`、`review_domain` 及现有状态参数。全局限最近 1,000 条候选，先应用状态再划定窗口，材料域和关键字在窗口内过滤。全局 `stats` 包含 `total`、`passed`、`failed`、`systems`、`ready_summaries`、`pending_summaries`、`latest_at`、`window_size`，采用未筛选窗口。系统视图保留 `current`、`current_by_domain`、`summary_text`。
- 同一 feed 地址可用重复的 `event_id=task:1&event_id=run:2` 查询当前事件（上限 30）。返回 `items` 和 `removed_event_ids`，同一任务若已生成轮次，按 `task_id` 返回新事件。显式查询的旧事件在删除、移出筛选或更换 ID 后列入 `removed_event_ids`。状态轮询与游标互斥，并且不会因首屏未返回而删除之前加载的条目。
- `GET /api/milestones/events/{event_id}` 返回完整单个事件对象，系统详情可传 `system_id` 限定归属。feed 事件用 `has_details` 标识可取详情，展开后取得完整检查项。
- `GET /api/review-runs/{id}?view=compact` 返回 `run` 和含 `review_item_id` 的 `report`，同时保留默认响应的 `items`。

- [x] 在 `test_milestone_summaries.py` 覆盖现有响应、游标过滤与同时间事件、任务到轮次替换、搜索失败项和当前域。在现有审核报告用例覆盖精简与默认响应。
- [x] 批量读取当前事件及必要事实，保留摘要与现有遮罩。用事件 ID 和稳定时间键生成分页，游标校验筛选范围。
- [x] 跑时间线、报告和外部集成回归，核对新旧模式。

## 任务 3 · 工作簿读取和证据处理（后端）

文件位于 `backend/workbook_extraction_router.py`、`backend/services/workbook_extraction_service.py`、`backend/services/monitor_command_service.py`、`backend/services/source_evidence.py`、`backend/main.py`。

- [x] 增加差异回归覆盖跨域同名表、重复列、当前表头、公式搜索和元数据缺失时的历史回退。测试监控命令筛表以及 K8s 来源判定。证据预览测试验证会话关闭后才开展转换。
- [x] `/extractions/rows` 先确定来源与目标工作表，再按现有规则过滤及分页并对齐本页列。用元数据和共享工作表选择规则减少 `/monitor-commands` 与导出的无关读取，快照元数据缺失时走兼容读取。
- [x] 先定位证据与来源，再关闭数据库会话处理源文件和 PDF。验证归档和隐私契约。
- [x] 运行工作簿、监控命令、证据与报告导出回归。以 1,000 和 10,000 行的同条件样本重测。最初的跨域查询触发进一步整改，批量投影与只对齐本页行后重测已通过大表门槛。

## 任务 4 · 越界不预取、虚拟列表、状态恢复（Pi 前端）

文件位于 `frontend/src/App.vue`、`frontend/src/composables/useSystems.js`、`frontend/src/components/views/MilestoneView.vue` 和 `frontend/src/api/index.js`。

- [ ] 进入概览与设置只拉各自所需数据。聚合视图只读汇总和检查项。单域查看、历史轮次和联系人按需请求。上传恢复直接查询上传会话，成功和失败的任务沿用终态提示，避免重复通知。
- [ ] 交维时间线采用动态行高虚拟渲染，保留原卡片内容与键盘焦点。底部哨兵触发下一页，每次只允许一个拉取，加载失败可重试。筛选和离开页面取消旧请求与轮询。任务更换事件 ID 后替换旧记录。时间线按需请求事件详情。系统登记簿保留现有一次加载、查询与筛选。
- [ ] 前端使用第一批兼容接口和第二批 feed。运行 `npm.cmd --prefix frontend run build`；浏览器覆盖 360 px 与桌面、长时间线触底、切筛选、空结果、终态替换、历史和已完成上传恢复。

## 任务 5 · 跨端审查与复测

- [ ] 两端先各自通过回归。隔离数据库测普通请求、文件拒绝再重试、页大小及读取工作量；真实认证纳入容量测试。按已批准设计记录成功响应、错误、SQL 和字节数。未达到的生产链路或完整压力目标单列。
- [ ] 按本次分支差异审查所有新代码，修复重要问题并重测。`git diff --check` 通过，仅提交本次方案及实现文件。

## 后续队列

先完成本轮交维、报告、工作簿、证据和资源隔离。独立资产问答批量、IP 分页下推、上传清单虚拟化及登记簿 SQL 分页按实际数据量再排期。数据库工作表派生仅在证实达不到第二批目标后实施。

## 验收记录

本地隔离 PostgreSQL 15 使用 300 个合成系统、6,000 条审核轮次、真实管理员会话和 ASGI 传输。占满 7 个主池连接时，系统登记簿、聚合审核、活动任务、上传状态和交维首屏全部返回 `200`。第二轮 60 秒混合测试由 10 个读取客户端和两份 40 MiB ZIP 组成，两个上传均返回 `202`，3,712 次读取全部返回 `200`。文件导出在重处理槽占满时返回 `429`，释放后重试返回 `200`。

| 读取路径 | 第二轮混合负载 P95 |
|---|---:|
| 系统登记簿 | 256.8 ms |
| 聚合审核汇总 | 203.4 ms |
| 活动审核任务 | 186.1 ms |
| 上传会话状态 | 182.5 ms |
| 全局交维首屏 | 244.7 ms |

另一次混合测试的登记簿 P95 为 531.9 ms。当前数据可验证轻量读取未被重处理拒绝，生产代理、网络和峰值内存仍需在部署环境验收。

工作表样本包含 3 个域，每个域的目标表有 1,000 行或 10,000 行。每种组合预热后测 100 次，每页 100 行。批量读取目标表并在组装前分页后，1,000 行样本的普通翻页与搜索 P95 分别为 32.8 和 36.0 ms，10,000 行样本分别为 230.2 和 261.2 ms。这两组万行查询均低于 350 ms，当前不需要第三批的数据库迁移及回填。

监控命令以命中物理主机清单的合成样本交替执行新旧路径 6 次，输出一致。耗时中位数从 836.2 ms 降至 612.1 ms，下降约 27%，低于设计的 40% 优化目标。大型真实材料涉及其他工作表、公式和表头分布，需补充生产样本复测。
