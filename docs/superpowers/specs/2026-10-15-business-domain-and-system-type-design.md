# B/M/S 业务域与 S-OS 纳管类型调整设计

日期：2026-10-15

状态：实施中。用户已确认分类规则及上传前填写名称、选择审核类别的流程，前后端同步改造。

## 1. 目标与范围

上传支持 B、M、S、S-OS 四种选择。对外明确区分业务域、纳管类型和审核类别，OS 纳管属于 S 域。已有 BM 数据统一归入 B，已有 OS 数据归入 S 域的 OS 纳管。

本次实现范围为后端、旧库兼容迁移、前端上传身份流程、相关测试、README 和接口文档。不重新审核历史材料，不删除或自动合并已有系统，不重生成旧 AI 正文或已发送邮件，不调整审核评分、并发限制和部署架构。保持单 API 协调器、独立审核进程及短事务，不引入中间件。

用户已明确前后端按接口文档协同升级，沿用现有样式增加名称输入与同名系统选择。

## 2. 已确认分类

| 上传选择 | 业务域 domain | 纳管类型 system_type | 审核类别 review_domain | 内部模板规则族 |
|---|---|---|---|---|
| B | B | 应用系统 | B | BM |
| M | M | 应用系统 | M | BM |
| S | S | 应用系统 | S | S |
| S-OS | S | OS纳管 | S-OS | OS |

`domain`、`system_type` 和 `review_domain` 三个响应字段均为字符串。B 与 M 不能通过材料结构区分，以用户选择为准。业务域不输出 BM 或 OS；审核类别不输出 BM 或 OS。材料本身的原始单元格、已生成历史自然语言和实际 ZIP 文件名不属于分类元数据，不篡改。

## 3. 分类模型与持久化

由集中分类模块负责旧值/新值规范化、业务域/审核类别/类型/规则族映射和响应字段构造，避免路由重复实现分类映射。

经核对现有逻辑，`domain` 同时参与模板规则选择、系统列表输出和清单快照继承边界。若把 S-OS 存进 `domain`，会令业务域筛选和按域隔离的历史逻辑产生歧义。因此显式拆分业务域和审核类别：

- `System.domain`、`ReviewRun.domain` 保存业务域：B、M、S。
- 新增 `System.review_domain`、`ReviewRun.review_domain` 保存审核类别：B、M、S、S-OS。
- 上传及任务的 `requested_domain`、`previous_domain` 保存业务域；新增 `requested_review_domain`、`previous_review_domain` 保存审核类别。
- `system_type` 由审核类别确定，不重复写入数据库：S-OS 映射为“OS纳管”，B/M/S 映射为“应用系统”。
- 内部规则族单独映射：B/M -> BM，S -> S，S-OS -> OS。规则匹配、账号脱敏和清单提取均使用规则族，不使用业务域字段猜测类别。

`system_key` 是既有系统的稳定身份键，可能保留 `_BM` 或 `_OS` 后缀；本次不重写、不据此计算当前分类。新系统冲突检查不按类别放行同名记录。

### 系统名称与身份选择

- 上传前填写名称并选择审核类别。`GET /api/systems/name-conflicts?system_name=...` 按去空白的登记名或展示别名查同名候选，返回别名优先的展示名、登记名、分类和最新轮次。
- 选择候选后明确按该 `system_id` 进入 `existing_full`；保留名称、别名、负责人和历史，可通过完整审核切换类别。
- 不选择已有系统时，须修改名称到无冲突后才能新建。创建会话及任务入队时重复校验；活动新建上传/任务也占用名称，防止并发重复建账。
- 显式名称不得被 ZIP 目录识别名覆盖。已有系统以持久化身份为准。
- 旧客户端未传名称时保留识别兼容，但识别名与已有系统冲突时后台报错，不静默合并。
- 同名拒绝返回 `409 REVIEW_SYSTEM_NAME_CONFLICT` 和候选数组；名称占用返回 `409 REVIEW_SYSTEM_NAME_BUSY`，允许取消后重提。

自动识别仍不能从 BM 模板推断 B 或 M：显式选择 M 时类别为 M；未选择类别的旧客户端按兼容规则将 BM 结构记为 B。自动识别 OS 结构时记为 S-OS；S 结构记为 S。未知结构继续保留未知/错误语义，不猜成 B。

## 4. 请求契约

### 上传与审核入口

沿用 `POST /api/review-uploads` 的请求 `domain`，允许 B、M、S、S-OS；同义参数也适用于现有 legacy multipart 完整审核入口。为兼容旧调用方，输入 BM 规范为 B，OS 规范为 S-OS；去除首尾空白并转大写。其他字符串、空字符串和非字符串值返回 `400 REVIEW_DOMAIN_INVALID`。请求 `domain` 表示上传者选择的审核类别，不能因返回的业务域值为 S 而误将 S-OS 用 S 规则审核。

首次投递示例：

```json
{"task_type":"new_full","system_name":"订单系统","domain":"M","file_name":"材料.zip","file_size":43418586,"contacts":[]}
```

示例中负责人仍按现有实际校验规则填写；分类调整不放宽负责人要求。

已有系统切换至 OS 纳管示例：

```json
{"task_type":"existing_full","system_id":8,"base_run_id":25,"domain":"S-OS","file_name":"完整材料.zip","file_size":43418586}
```

未提供类别时：新系统沿用自动识别，已有系统冻结当前完整审核类别，而不是公共业务域。S-OS 系统省略类别时必须继续使用 OS 规则。

完整审核切换、基准校验、互斥、上传取消及入队状态均沿用现有契约。复审只能保持原审核类别，即使 S 与 S-OS 同属 S 域也不允许相互复审切换；返回现有 `409 REVIEW_DOMAIN_SWITCH_REQUIRES_FULL`。

### 查询筛选

实施者选择：本次明确在 `GET /api/systems` 新增三个可选查询参数，保持不传参数时的原列表响应结构。`domain=B|M|S` 按业务域筛选；S 包含 S 应用系统与 S-OS。`review_domain=B|M|S|S-OS` 精确类别筛选，`system_type=应用系统|OS纳管` 类型筛选；多条件按交集，不互相覆盖。系统列表当前没有分页，本次不新增分页或统计接口。

业务域筛选 `domain` 只接受 B、M、S，旧别名 BM 等价 B；OS 仅作为 `review_domain=OS` 的旧调用别名，映射到 S-OS，不能当作第四种业务域。非法筛选值返回明确 400。每个返回系统的 `run_count` 仍表示该系统全部历史轮次数，而不是只计算当前类别的轮次。审核轮次、任务和进度列表本次不新增归属筛选参数；其现有分页、计数与状态筛选保持，响应归属字段仍须统一调整。

## 5. 响应契约

系统、轮次、报告、进度、提取快照、监控结果等对象，在原本承载归属的位置统一返回：

```json
{"domain":"S","system_type":"OS纳管","review_domain":"S-OS"}
```

轮次、历史报告及其提取、监控、导出以该轮审核类别为准，不使用系统当前类别覆盖历史。系统列表/详情按系统当前类别返回。报告 PDF/XLSX 的分类栏分开展示业务域与类型，不再把旧模板标记直接展示为业务域。仅含证据文本、原始行数据、联系人等不具备归属元数据的子对象，不机械增加三个字段。

### 任务与上传的目标和历史归属

上传会话/任务保持原有结构，在现有冻结目标/来源语义上返回：

- `requested_domain` / `previous_domain`：目标/来源业务域 B/M/S，可空。
- `requested_review_domain` / `previous_review_domain`：目标/来源审核类别 B/M/S/S-OS，可空。
- `requested_system_type` / `previous_system_type`：目标/来源纳管类型，可空。
- `domain_changed`：有已知来源及目标时，业务域是否变化。
- `review_domain_changed`：有已知来源及目标时，审核类别是否变化。

轮次列表/详情按该轮记录自己的业务域 `domain`、`system_type`、`review_domain` 返回；`previous_domain` 是前一轮业务域，并补充 `previous_review_domain`、`previous_system_type` 和 `review_domain_changed`。首轮 previous 字段为 null，两个 changed 字段均 false。原有 `previous_domain`、`domain_changed` 语义明确为业务域变化，不再表示审核类别变化。

例如 S 应用系统切换 S-OS：`previous_domain=S`、`requested_domain=S`、`domain_changed=false`，但 `previous_review_domain=S`、`requested_review_domain=S-OS`、`review_domain_changed=true`。前端以后必须使用审核类别字段回显上传选择，不能仅以业务域推断。

输入 BM/OS 的兼容仅保障旧调用方请求仍能创建审核，不承诺旧前端对新响应字段的展示正确。前端同步调整筛选值、名称输入、同名选择、切换判断及展示字段，不增加临时响应开关。

## 6. 材料、规则、提取与切换

分类检查继续在审核进程解压后、正式解析与 AI 调用前执行，不在上传 HTTP 路径全量解析。

- B/M 均接受 BM 目录结构，按同一规则与清单路径检查，不互相判材料错域。
- S 接受原 S 应用系统结构；S-OS 接受原 OS 结构，账号密码脱敏继续执行。
- 保留独有目录与清单正向冲突证据、混合结构拦截及不完整旧材料兼容，不能用默认 S 检测结果误拒绝未识别材料。
- 报错说明采用新审核类别，并可解释 B/M 共用模板；错误码沿用 `REVIEW_DOMAIN_MISMATCH`、`REVIEW_DOMAIN_AMBIGUOUS` 等。

完整审核切换按审核类别判断。B↔M、S↔S-OS 均需完整材料，正常完成并保存报告后才切换。系统 ID、名称、别名、负责人和轮次序列不变；失败不产生半切换状态。保留现有系统键为稳定内部身份，不能因历史键中含 BM/OS 重写主键或合并同名系统。新建身份冲突按规范化名称及别名跨类别检查；归入已有系统仅使用用户明确选择的 system_id。

清单继承、比较、AI 概述、回填、人工通过和监控的历史隔离以连续 `review_domain` 区间为边界。B↔M 也视作新的区间，即使共用模板；S↔S-OS 不能因业务域相同而继承。切回先前类别也不能穿过切换边界恢复更早快照。相应地，所有原先以 `ReviewRun.domain` 判断模板种类或切换边界的查询必须改为使用 `review_domain` 映射规则族。

## 7. 历史数据库与旧报告

启动迁移为 systems、review_runs 增加 `review_domain`，为 review_uploads、review_tasks 增加目标及来源 `review_domain` 字段。历史值映射：systems/review_runs 的 BM -> domain=B、review_domain=B；OS -> domain=S、review_domain=S-OS；S -> domain=S、review_domain=S。冻结任务/上传中 BM、OS 同样规范为 B、S-OS，并从该类别派生业务域。已有 B/M/S/S-OS 按新契约保持。迁移幂等、事务化，不重建整库、不删除记录、不重新排队历史任务；部署前停服备份数据库。

历史报告 JSON、summary cache、里程碑缓存、任务结果和提取元数据仍可能包含 BM/OS。迁移不递归改写这些 JSON 或 AI 自然语言；读取历史轮次时依据对应 `ReviewRun.review_domain`，在公共响应投影中提供新 `domain`、`review_domain`、`system_type`。报告顶层旧 `domain` 需要在详情/raw/导出 API 的 JSON 响应适配为对应业务域，并增加 `review_domain` 和 `system_type`；保留检查项、原始材料、评分、摘要文本及其余 JSON 内容。`summary_cache_json` 只保存评分摘要，不以其内容推断类别。

所有新写入分类元数据采用新审核类别。历史读适配以相应轮次持久化类别为准，前后报告与缓存保持一致；不得将过去的 BM 历史轮次全部重标为系统后来切换的 M/S/S-OS。

为避免阻塞请求，迁移不解析材料包、不调用 AI、不批量重生成摘要。维持当前数据库短事务与异步重任务隔离。

## 8. 接口检查清单

实施时以路由和序列化调用点实查完整列表，至少覆盖：

1. `/api/review-uploads` 创建/查询/取消/完成、任务创建/列表/详情、legacy multipart 与直接审核入口。
2. `/api/systems` 系统列表/别名更新、`/api/systems/{system_id}/runs`、`/api/review-runs/{run_id}` 及 `/raw`、报告 PDF/XLSX 元数据与人工通过结果。
3. `/api/milestones` 与系统进度：事件分类由事件轮次决定；事件内 `system` 分类明确表示系统当前类别。未完成任务使用冻结的目标分类信息。摘要新生成时只读取该轮审核事实，并携带该轮业务域/类型元数据；不重写既有摘要正文。
4. 信息提取完整、元数据、分页、摘要及重试接口，监控命令接口，以及两种 XLSX 导出：顶层增加 `domain`、`system_type`、`review_domain`，来源以选择的审核轮次为准。响应子表原字段和值不改。历史回填按审核类别区间选择模板、隔离快照。
5. 材料模板列表：保留模板 ID、下载 URL、ZIP 实际文件名；BM 展示名称改为 B/M 共用，OS 说明属于 S 域 OS 纳管，增加适用审核类别列表 `review_domains`。不复制或重命名模板包。BM 模板/容器模板适用 B、M，S 模板/容器模板适用 S，OS 模板适用 S-OS。
6. 联系人及负责人响应嵌入系统对象时遵循系统当前分类；无分类字段的健康接口不因本次调整改变结构。调试接口 `/api/review`、`/api/test/pipeline`、`/api/test/raw` 若启用，也须遵循同一报告映射。

README、`docs/backend-api-inventory.md`、`docs/frontend-api-guide.md`、`docs/workbook-extraction-integration.md` 同步说明字段表、兼容别名、S 域包含 OS 的筛选规则、完整切换、错误及前端后续对接示例。术语定义记录在 `docs/GLOSSARY.md`。

## 9. 验证与验收

- 四类输入、大小写/空白及 BM/OS 兼容，非法值、缺省新系统识别与缺省已有 S-OS 系统。
- B/M 使用同一套规则与清单路径；S-OS 选 OS 规则且密码不泄露；错目录/混合材料在 AI 前拒绝。
- 四类别之间完整切换与复审限制、基准过期、失败及取消；名称/关联保留、轮次连续。
- S↔S-OS 的业务域不变但审核类别改变；B↔M 的两个 changed 标志均为 true。
- 系统列表的 S 筛选包含两种类型，精确类别/类型及组合筛选、别名与非法值符合契约；历史轮次计数正确，其余列表现有分页和状态筛选不退化。
- 旧库 BM/OS 系统、历史轮次及冻结字段迁移、重复启动幂等；旧 JSON 分类正确输出但评分、历史正文和数据数量不变。
- 历史轮次归属不被当前系统污染，继承/比较/回填不能跨审核类别区间。
- 任务/上传冻结语义、报告/进度/提取/监控/导出及模板元数据契约一致。
- 先运行针对性测试，再运行现有后端回归；无关失败单独报告，不借本次修改修复其他功能。

## 10. 实施交付

交付包含文件变更摘要、验证结果、接口字段变更表及前端调用示例。未经单独要求不提交或推送 Git、不改运行中的真实数据库。
