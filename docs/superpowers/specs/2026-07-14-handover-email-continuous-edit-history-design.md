# 交维邮件持续编辑与系统级发送历史设计

## 1. 状态与适用范围

本文是确认交维邮件现有设计的增量变更规范，适用于以下需求：

1. 邮件投递和人工对账不再要求填写操作人姓名、邮箱、工号或部门。
2. 当前系统的发送历史跨全部审核轮次展示，且所有批次均可查看详情。
3. 同一审核轮次的交维邮件在 `sent` 后仍可直接编辑和再次正式发送。
4. 当前 To/Cc 可以调整，但每次历史发送中的 To/Cc 永久保留。
5. 移除重新生成、复制新草稿和废弃流程。

本文覆盖 `2026-07-14-handover-email-rich-editor-ai-profile-design.md` 中与以下规则有关的内容：

- `sent` 是不可编辑终态。
- 每份草稿只能创建一条正式发送根链路。
- 修改已发送邮件必须复制为新草稿。
- 测试、正式发送、失败重试、修订补发和 Pending 对账必须填写操作人。
- 发送历史只按当前草稿查询。
- 用户可以重新生成、复制或废弃草稿。

未被本文明确修改的规则继续有效，尤其包括不可变发送快照、逐收件人结果、幂等、乐观锁、附件完整性校验、Pending 人工对账、受控内网边界和永久保留。

## 2. 目标与非目标

### 2.1 目标

- 用户在同一审核轮次始终编辑同一封交维邮件，不需要管理草稿版本链。
- 每次正式发送均面向发送时的完整当前 To/Cc，并形成独立、可追溯的发送记录。
- 当前邮件后续修改不得覆盖任何历史正文、附件、To/Cc 或逐地址结果。
- 当前系统的所有测试、正式以及历史重试、补发和 Pending 批次均可发现、筛选和查看。
- 发送确认只要求固定确认声明，不采集未经验证的操作人信息。

### 2.2 非目标

- 不增加登录、SSO、RBAC 或可信人员身份审计。
- 不改变 SMTP From 和 Reply-To 的部署配置规则。
- 不增加自动发送、定时发送、后台任务队列或自动重试。
- 不允许修改历史发送快照。
- 不隐藏或逐人拆分 To/Cc；完整名单仍写入邮件头。
- 不把跨审核轮次的邮件合并成一个可编辑对象；每个审核轮次仍有自己的交维邮件。

## 3. 核心方案

采用“可持续编辑邮件 + 不可变发送快照”模型。

- 每个审核轮次最多一封 current 交维邮件；旧流程留下的其他草稿只读保留。
- 交维邮件是持续编辑的工作对象；发送批次是不可变的历史事实。
- current 邮件处于 `active` 或 `sent` 时均允许编辑。
- `sent` 表示该邮件至少有一条正式发送根链路已经覆盖全部根目标，不再表示锁定。
- 每次正式发送创建新的独立根批次，并冻结当前修订。
- 当前邮件的正文、附件或 To/Cc 变化只增加 revision，不修改既有发送批次。

不采用发送后自动复制草稿的方案，因为它会保留用户不需要的草稿链、当前版本选择和附件复制复杂度。不采用以邮件修订替代草稿模型的全面重构，因为当前需求可以在现有草稿和快照边界内完成。

### 3.1 领域对象

- **当前交维邮件**：一个审核轮次唯一可持续编辑的邮件工作对象，沿用现有 Draft 存储，但不再把“草稿”理解为发送前临时对象。
- **邮件修订**：当前交维邮件每次保存后的单调递增 revision。正文、附件、CID 图片或 To/Cc 任一变化都产生新 revision。
- **正式根批次**：一次面向发送时完整当前 To/Cc 的正式发送。每次正式发送都是新的 root，互不合并结果。
- **冻结快照**：SMTP 前提交的不可变主题、正文、附件、CID 图片、To/Cc、模板和 revision。
- **根链路完成度**：以 formal 根批次冻结的目标集合为基准，汇总 root 和全部历史子批次的逐地址成功结果。每个根目标至少成功一次且链路无 Pending 时为 complete；仍有从未成功的根目标时为 incomplete。
- **未完成根链路**：完成度为 incomplete，链路无 Pending，且尚未被后续完整正式发送替代的 formal 根链路。不能只根据 root 行自身的 `partial|failed` 状态判断，因为旧子批次可能已经补齐全部根目标。
- **链路结束事件**：后续完整正式发送提交时追加到旧未完成根链路的审计事件，表示旧链路不再作为后续操作对象；它不改写旧批次的实际投递状态。
- **历史子批次**：旧流程产生的 `retry_unchanged|resend_revised` 批次。新流程不再创建，但永久保留并可查看。

### 3.2 核心不变量

1. 每个审核轮次恰有零或一个当前交维邮件；首次进入后必须有且只有一个。
2. 当前邮件可以变化，任何已提交发送快照不得变化。
3. 每个正式根批次只引用一个明确 revision 和发送时完整 To/Cc。
4. 新完整正式发送会结束同一邮件所有旧未完成根链路；旧结果仍保持 `partial|failed`。
5. 新流程不存在按失败地址重试或补发的命令；失败恢复只能创建面向完整当前 To/Cc 的新正式根批次。
6. 任一 Pending 存在时，当前邮件及其发送命令全部冻结，直到人工对账。
7. 同一当前邮件的保存、名单/附件修改、对账和发送命令必须在服务端串行化。
8. `sent` 只陈述“至少有一次完整正式发送成功”，不陈述当前 revision 已发送。

## 4. 邮件生命周期

### 4.1 创建与加载

审核轮次通过后，首次打开交维邮件时创建一封邮件；以后重复打开返回同一封邮件，包括状态为 `sent` 的邮件。

创建逻辑不能只查询 `status == "active"`。它必须通过显式 current 标记按审核轮次查询既有可持续编辑邮件，避免正式发送后再次进入页面时创建第二封邮件。Draft 增加 `is_current` 整数字段，并建立 `review_run_id WHERE is_current = 1` 的部分唯一索引；不能创建普通的 `(review_run_id, is_current)` 唯一索引，因为那会错误地限制每个审核轮次只能有一份非 current 历史草稿。

迁移既有数据时，若同一审核轮次有多份草稿，优先把现有 `active` 标记为 current；没有 `active` 时选择 `updated_at DESC, id DESC` 的最新 `sent`。其余 `sent|superseded|abandoned` 全部保留为非 current 只读历史。若只有 `superseded|abandoned`，不恢复旧对象，下一次进入时创建新的 current 邮件。

### 4.2 编辑与保存

只有 `is_current = 1` 且处于以下状态的邮件允许编辑主题、HTML 正文、普通附件、CID 图片和 To/Cc：

- `active`
- `sent`

每次修改继续提交 `expected_revision`。服务端比较当前 revision，成功后 revision 加一；不一致返回 409，且不得覆盖服务端内容。

`sent_at` 记录首次完整正式发送成功的时间。后续编辑不会清除 `sent_at`，后续正式发送也不会覆盖它。最近一次发送时间从发送批次查询，不复用 `sent_at`。

### 4.3 移除的操作

页面和后端业务路由移除：

- 重新生成。
- 复制新草稿。
- 废弃草稿。

既有三个路由保留兼容响应但不再执行业务操作，统一返回 410 `DRAFT_VERSIONING_REMOVED`：

```text
POST /api/handover-email-drafts/{draft_id}/regenerate
POST /api/handover-email-drafts/{draft_id}/copy
POST /api/handover-email-drafts/{draft_id}/abandon
```

信息档案或模板后续变化不得自动覆盖当前邮件。用户直接在现有邮件中完成修改。

既有 `source_draft_id`、`creation_mode` 和历史状态数据继续保留，避免破坏旧记录；新流程不再创建新的草稿版本链。

### 4.4 Pending 阻断

只要当前邮件存在任一 `pending` 发送批次，服务端必须禁止：

- 保存正文。
- 修改 To/Cc。
- 新增、删除或替换附件与 CID 图片。
- 测试发送或正式发送。

人工对账完成后恢复相应操作。该限制避免用户在 SMTP 结果未知期间改变工作副本，导致无法可靠判断哪一修订可能已经发出。

## 5. 正式发送与状态

### 5.1 多次独立正式发送

删除“同一 draft 只能存在一条 `formal` 根批次”的限制。

每次正式发送：

1. 校验邮件存在、`is_current = 1`、状态为 `active|sent`、revision 和 latest formal ID 匹配且没有 Pending。
2. 校验当前主题、正文、附件和完整 To/Cc。
3. 要求至少一个有效 To。
4. 校验固定确认文本。
5. 锁定当前邮件的写入边界并重新执行 revision、Pending 和幂等检查。
6. 为所有旧未完成根链路追加结束事件，并关联即将创建的新根批次。
7. 使用新的 UUID 幂等键创建独立 `formal` 根批次。
8. 冻结当前主题、正文、附件、CID 图片、To/Cc、模板信息和 revision。
9. 在同一事务中提交链路结束事件和新的 `pending` 快照。
10. 事务提交后调用 SMTP，并更新批次及逐收件人结果。

每个新的正式根批次面向发送时完整的当前 To/Cc，不根据上一批次计算增量，也不排除以前已经成功的地址。

同一 revision 可以重复正式发送。若当前 revision 已有完整成功的 formal，确认页必须显示“该修订已发送过，本次会再次投递给完整名单”，但不增加额外输入或第二个确认框。

确认页还必须列出本次将结束的旧 incomplete 根链路、各链路尚未成功地址数量，并明确说明完整当前 To/Cc 中以前成功的地址会再次收到邮件。用户仍只需要勾选固定确认声明。

### 5.2 命令串行化

幂等键只能防止相同命令重放，不能阻止两个浏览器使用不同幂等键同时发送。因此，同一当前邮件的全部写命令必须共享服务端串行化边界。

- SQLite 实现必须在读取 revision 和 Pending 之前取得写事务，例如 `BEGIN IMMEDIATE`，并把数据库 busy/竞争转换为可识别的 409；不能先无锁校验再创建 Pending。
- 支持行锁的数据库应锁定 current 邮件行后再校验。
- 正式发送先检查幂等键；相同键和相同请求立即返回原批次，即使原批次仍是 Pending，也不得重复追加链路结束事件。
- 非重复命令继续校验 revision 和 Pending；旧链路结束事件与新 Pending 快照必须原子提交。
- 并发正式发送由先取得锁的请求继续；后续请求重新读取后因 Pending 或 revision/状态变化返回 409。
- 并发保存与发送也遵循同一顺序：保存先提交则发送因 revision 不匹配失败；发送先提交则保存因 Pending 失败。
- SMTP 调用不持有数据库写锁；事务提交的 Pending 记录承担跨 SMTP 调用的互斥作用。

### 5.3 邮件总体状态与批次状态

邮件状态和单次发送状态分离：

- 邮件 `active`：尚无任何 complete 正式发送根链路。
- 邮件 `sent`：至少有一条 complete 正式发送根链路。
- 批次 `sent|partial|failed|pending`：只描述该次投递结果。

一条正式根链路完整成功后，邮件从 `active` 变为 `sent` 并写入首次 `sent_at`。后续正式发送失败、部分失败或 Pending 不把邮件从 `sent` 改回 `active`，也不清除首次 `sent_at`。

Draft Resource 单独返回：

- `latest_formal`：最近一次正式根批次 ID、revision、状态和请求时间。
- `last_fully_sent_formal`：最近一次单个 formal 根批次自身即为 `sent` 的 ID、revision 和完成时间；旧链路通过多个子批次完成时，该字段可以为 null。
- `current_revision_fully_sent`：当前 revision 是否至少存在一条状态为 `sent` 的完整正式根批次。
- `incomplete_formal_roots`：尚未结束的 incomplete 根链路 ID、revision、请求时间和尚未成功地址数量，供正式确认页展示。

页面据此区分“已发送过”“当前修订已完整发送”和“已发送过，但当前修订未完整发送”。若相同 revision 曾成功、后来又重复发送失败，`current_revision_fully_sent` 仍为 true，同时 `latest_formal.status` 显示最近失败；两个事实不得互相覆盖。旧流程通过不同 revision 子批次补齐目标时，邮件可以是 `sent`，但 `current_revision_fully_sent` 仍为 false，因为不存在一个完整名单都收到当前 revision 的 formal。

### 5.4 失败链路结束与完整重发

新流程完全移除“原样重试失败地址”和“用当前修订补发失败地址”。根链路 incomplete 后唯一的投递动作是向完整当前 To/Cc 创建新的 formal 根批次。

- 新 formal 的确认事务重新计算同一邮件每条 formal 根链路的目标成功覆盖，并为所有尚未结束的旧 incomplete 根链路追加 `closed_by_full_resend` 事件。已经 complete 的旧链路不得追加结束事件。
- Delivery Event 增加 nullable `related_delivery_id` 外键。结束事件通过该字段保存 replacement delivery ID，同时保存关闭时间和固定原因，不采集操作人；不得把关联 ID 拼进自由文本后再解析。
- 旧批次状态和逐地址结果仍保持 `partial|failed`，历史页面另显示“已由完整重发结束”。
- 如果新 formal 也失败，已经结束的旧链路不恢复；新 formal 成为下一条未完成根链路。
- 如果事务提交后 SMTP 结果未知，新 formal 保持 Pending，旧链路仍已结束；必须先对账新 formal。
- 既有 `retry_unchanged|resend_revised` 子批次及 root/parent 关系永久保留并可查看，但新页面不提供动作，新服务不再创建这些类型。

链路结束是审计和操作资格状态，不是对历史投递结果的更正。不得把旧 `partial|failed` 改写成 `sent`、`cancelled` 或新 formal 的结果。

历史 Resource 为 formal 根批次返回派生 `chain_state`：

- `complete`：根目标跨 root/children 已全部成功且无 Pending。
- `pending`：链路中存在 Pending。
- `closed_by_full_resend`：未完成链路已有结束事件。
- `incomplete`：仍有未成功根目标、无 Pending且无结束事件。

同时返回 `outstanding_recipient_count` 和 `replacement_delivery_id`。历史子批次不单独计算 chain state，而是返回所属 root ID。

## 6. 操作人和确认

### 6.1 新请求契约

以下新请求不再要求或采集 `operator`：

- 测试发送。
- 正式发送。
- Pending 人工对账。

正式发送继续要求：

```text
我已检查邮件正文、收件人、抄送人和附件，并确认发送该邮件。
```

Pending 人工对账继续要求独立对账确认文本、`sent|failed` 结论、非空原因和可选外部引用。测试发送只要求有效测试邮箱和幂等键，不要求正式确认。

### 6.2 审计保留

新发送批次和对账事件继续保存：

- 固定确认文本和确认时间（适用时）。
- 客户端 IP。
- User-Agent。
- 请求时间和完成时间。
- 幂等键与请求指纹。
- 对账原因和外部引用（适用时）。

既有 `operator_json` 历史数据永久保留。为兼容现有表结构，新记录可以在该列写入空对象，并在 API Resource 中返回 `operator: null`；不得伪造默认操作人。后续数据库迁移可将该列改为 nullable，但不是本需求的前置条件。

### 6.3 命令 API

测试发送：

```text
POST /api/handover-email-drafts/{draft_id}/deliveries/test
```

```json
{
  "expected_revision": 7,
  "idempotency_key": "uuid",
  "test_recipients": ["test@example.com"]
}
```

正式发送：

```text
POST /api/handover-email-drafts/{draft_id}/deliveries/formal
```

```json
{
  "expected_revision": 7,
  "expected_latest_formal_id": 42,
  "idempotency_key": "uuid",
  "confirmed": true,
  "confirmation_text": "我已检查邮件正文、收件人、抄送人和附件，并确认发送该邮件。"
}
```

Pending 人工对账：

```text
POST /api/handover-email-deliveries/{delivery_id}/resolve-pending
```

```json
{
  "resolution": "sent",
  "reason": "已核对邮件网关记录",
  "external_reference": "INC-20260714-001",
  "confirmed": true,
  "confirmation_text": "我已核对外部邮件记录，并确认本次发送处理结论。"
}
```

`expected_latest_formal_id` 取自打开确认页时 Draft Resource 的 `latest_formal.id`，从未正式发送时为 null。服务端取得写锁后比较当前 latest formal ID；不一致返回 409 `FORMAL_HISTORY_CHANGED`，防止用户在未看到另一页面新批次和待关闭链路的情况下发送。幂等重复检查仍先于该比较，使原请求重放能够返回原批次。

三个请求均不接受客户端指定 From、Reply-To、当前正式 To/Cc、失败地址集合或 operator。正式 To/Cc 只能从锁定后的 current 邮件读取，测试地址只能用于 test 快照。`external_reference` 可选，其余示例字段必填。

以下旧命令停止提供业务能力并返回 410 `DELIVERY_RETRY_REMOVED`：

```text
POST /api/handover-email-deliveries/{delivery_id}/retry
POST /api/handover-email-deliveries/{delivery_id}/resend-revised
```

## 7. To/Cc 保留规则

当前邮件的 To/Cc 是可编辑工作数据：用户可以新增、删除地址或切换 To/Cc 类型。

发送历史中的 To/Cc 是不可变事实：

- 每个发送快照永久保存发送时完整名单和类型。
- 每个 Delivery Recipient 永久保存逐地址结果。
- 当前邮件名单变化不得更新或删除历史 Recipient。
- 历史详情只能从目标发送批次快照和 Recipient 行恢复，不得读取当前邮件名单进行覆盖。

删除首次正式发送后冻结根目标集合的限制。该限制只适用于旧的单根链路模型；新的每次独立正式发送会重新冻结自己的完整根目标集合。

XLSX 导入继续以当前邮件名单为目标执行全量替换。导入差异中的“删除”只影响当前名单，不影响历史快照。

## 8. 系统级发送历史

### 8.1 查询范围

发送历史按当前系统查询，跨该系统的全部审核轮次、交维邮件和发送批次。

结果包含：

- 测试发送 `test`。
- 正式发送 `formal`。
- 历史原样重试 `retry_unchanged`。
- 历史修订补发 `resend_revised`。
- `sent|partial|failed|pending` 全部状态。
- Pending 对账后的批次及其追加事件。

默认按 `requested_at DESC, id DESC` 排序，保证相同时间下顺序稳定。

### 8.2 API

新增：

```text
GET /api/systems/{system_id}/handover-email-deliveries
```

查询参数：

- `page`：从 1 开始，默认 1。
- `page_size`：默认 50，最大 100。
- `type`：可选，限制为已知发送类型。
- `status`：可选，限制为已知批次状态。

返回：

```json
{
  "items": [],
  "page": 1,
  "page_size": 50,
  "total": 0
}
```

列表项至少包含：

- delivery ID、root/parent ID、类型和状态。
- system ID、review run ID、审核轮次号。
- draft ID 和 draft revision。
- 快照主题。
- To/Cc 数量、成功/失败/Pending 数量。
- formal 根批次的 chain state、尚未成功地址数量和 replacement delivery ID。
- 请求和完成时间。

既有单批次详情接口继续使用：

```text
GET /api/handover-email-deliveries/{delivery_id}
```

详情必须返回冻结主题、HTML/纯文本正文、From、Reply-To、完整 To/Cc、附件、CID 图片、逐地址结果、版本分歧和对账事件。

既有 draft 级列表接口可以暂时保留供兼容调用，但新页面不得依赖它；后续确认无调用方后再删除。

### 8.3 页面

发送与历史标签加载当前系统的跨轮次历史。`App.vue` 必须把当前 `systemId` 显式传给 `HandoverEmailWorkspace`，工作区不得通过当前 run 的前端缓存间接猜测 system ID。

列表展示：

- 审核轮次。
- 发送类型。
- 批次状态。
- 邮件修订号。
- 主题。
- To/Cc 数量。
- 请求时间。

页面提供类型和状态筛选以及分页。任意列表项均可打开详情，详情使用目标 delivery ID 单独加载。页面不得只自动打开最新一条后让其他记录无法查看。

详情展示冻结正文、完整 To/Cc、附件、逐地址投递结果、父子链路和对账事件。用户切换审核轮次不会改变已打开历史详情的数据来源。

## 9. 前端交互调整

### 9.1 编辑工作区

- `locked` 不能再由 `draft.status !== "active"` 推导。
- 只有 `is_current = 1`、状态为 `active|sent` 且无 Pending 时允许编辑。
- 按钮可用性继续以服务端 `allowed_actions` 为权威。
- current `active|sent` 且无 Pending 时返回 `edit`；发送配置有效时再返回 `test_send|formal_send`。非 current 邮件不返回任何写动作。
- `allowed_actions` 不再返回 `copy|regenerate|abandon|retry_unchanged|resend_revised`。
- 移除重新生成、复制新草稿和废弃按钮及对应处理函数。
- 正式发送完成后刷新当前 Draft Resource 和系统级历史，保持当前邮件编辑上下文。

### 9.2 发送面板

- 正式确认弹窗移除全部操作人输入。
- 确认按钮只由发送可用状态、保存状态和固定确认复选框控制。
- 测试发送移除操作人 prompt。
- 移除原样重试和修订补发按钮及对应处理函数。
- Pending 对账移除操作人 prompt，保留结论、原因、可选引用和对账确认。

### 9.3 状态呈现

页面同时显示：

- 邮件总体状态：`active|sent`。
- 当前 revision 和保存状态。
- 当前 revision 是否已由单个完整 formal 全量发送。
- 最近一次正式根批次状态及时间。
- 首次根链路完成时间和最近单批完整成功 revision。

`sent` 的文案不得暗示邮件已锁定。`sent` 后保存新 revision 时显示“已发送过 · 当前修订未完整发送”。最近一次批次失败时，页面显示该失败状态，但不能把历史上已经发送过的邮件描述为“从未发送”。

## 10. 错误处理

- 邮件或系统不存在：404。
- 非 `active|sent` 历史草稿尝试编辑：409 `DRAFT_LOCKED`。
- revision 不匹配：409 `DRAFT_REVISION_CONFLICT`。
- 正式确认打开后 latest formal 已变化：409 `FORMAL_HISTORY_CHANGED`。
- 存在 Pending 时编辑或发送：409 `PENDING_RECONCILIATION_REQUIRED`。
- 固定确认未勾选或文本不匹配：400 `CONFIRMATION_REQUIRED`。
- 正式发送缺少 To：400 `FORMAL_TO_REQUIRED`。
- 历史筛选值非法或分页越界：400。
- 幂等键已用于不同请求：409 `IDEMPOTENCY_KEY_REUSED`。
- 幂等键对应相同请求：返回原批次，不再次调用 SMTP。
- 同一邮件的并发写命令竞争：409 `HANDOVER_WRITE_CONFLICT`，客户端刷新 Draft 和历史后再操作。
- 旧重试或修订补发路由被调用：410 `DELIVERY_RETRY_REMOVED`，不得创建新批次。

错误响应不得暴露 SMTP 凭据、受控存储路径、完整原始 SMTP 异常或敏感邮件正文。

## 11. 数据兼容与迁移

不删除任何既有草稿、发送、收件人、附件、事件或操作人数据。

上线时需要处理以下兼容点：

1. 为 Draft 增加非空 `is_current` 整数字段，默认 0，并建立 `review_run_id WHERE is_current = 1` 的部分唯一索引。
2. 同一审核轮次优先选择现有 `active`；没有时选择 `updated_at DESC, id DESC` 的最新 `sent`；其他旧草稿标记为非 current。
3. 只有 `superseded|abandoned` 时不恢复旧对象，下次进入创建新的 current 邮件。
4. 现有 current `sent` 直接获得 `edit`、`test_send` 和 `formal_send` 能力，但有 Pending 时除外。
5. 现有正式发送链路继续按原 root/parent 关系展示；重试和修订补发动作全部移除。
6. 新正式发送不再检查该 draft 是否已有 `formal` 根批次，而是结束旧未完成根链路并创建新 root。
7. Delivery Event 增加 nullable `related_delivery_id` 外键，用于结构化关联结束事件与 replacement formal。
8. 新记录的 `operator_json` 使用空对象兼容非空列，API 映射为 `null`。
9. 现有部分唯一索引 `status = 'active'` 可以保留，但 current 唯一性必须由新增约束负责。
10. 已存在多个历史草稿的审核轮次不合并数据；非 current 草稿及其发送记录继续保留在系统级历史中。

迁移必须在单一写事务中执行：新增字段与索引前先按上述优先级计算每个审核轮次的 current，写入标记后检查不存在一个审核轮次多个 current，再建立部分唯一索引。迁移失败必须整体回滚，不能留下部分标记状态。

## 12. 测试与验收

### 12.1 后端

必须覆盖：

1. `sent` 邮件可保存正文并增加 revision。
2. `sent` 邮件可新增、删除 To/Cc，旧发送快照不变。
3. `sent` 邮件可新增、删除附件和 CID 图片，旧快照引用不变。
4. 同一 draft 可连续创建多个 `formal` 根批次。
5. 每个 formal 使用发送时的完整当前 To/Cc 和 revision。
6. 后续 formal 失败不清除邮件 `sent` 状态和首次 `sent_at`。
7. 当前 revision 是否完整发送、最近 formal 和最近单批完整成功 formal 的派生字段正确。
8. 相同 revision 可以再次 formal，确认页显示重复投递警告。
9. 新 formal 按 root/children 全链路覆盖正确识别 incomplete，原子结束这些旧链路并创建 Pending；已经 complete 的旧链路不被结束，旧投递状态不改写。
10. 新流程不能创建 `retry_unchanged|resend_revised`，旧类型仍可读取。
11. 测试、正式和对账请求均不要求 operator。
12. 新批次 Resource 的 operator 为 null，旧批次操作人仍可读取。
13. 任一 Pending 阻断正文、名单、附件、图片和所有新发送。
14. 对账完成后恢复编辑和发送。
15. 两个不同幂等键并发正式发送时只有一个创建批次，另一个返回 409。
16. 保存与发送并发时结果符合串行顺序，不发送未确认 revision。
17. 确认页打开后另一页面创建新 formal，即使 draft revision 未变化，旧请求也因 latest formal ID 变化返回 409。
18. 系统级历史跨多个审核轮次返回全部发送类型和状态。
19. 系统级历史的排序、类型筛选、状态筛选、分页和 total 正确。
20. 详情始终从冻结快照还原正文、附件和 To/Cc。
21. 重复幂等请求、幂等冲突、revision 冲突和 SMTP 全成功/部分失败/全部失败保持正确。
22. 重新生成、复制、废弃、重试和修订补发业务路由不再可用。

### 12.2 前端

必须覆盖：

1. `sent` 状态正文、附件和 To/Cc 可编辑。
2. 页面不存在重新生成、复制和废弃入口。
3. 正式确认弹窗不存在操作人字段，未勾选固定确认时不能发送。
4. 测试和对账不再弹出操作人输入，页面不存在重试和修订补发动作。
5. 正式发送成功后停留在同一编辑对象并刷新 revision、最近状态和历史。
6. 历史跨审核轮次展示，并可筛选、翻页和打开任意批次。
7. 打开旧批次后修改当前邮件，旧详情不变化。
8. Pending 状态禁用编辑和新发送，对账后恢复。
9. 当前 revision 未完整发送和相同 revision 重复发送警告显示正确。
10. 完整重发确认页列出将结束的旧 incomplete 链路、尚未成功地址数量，并提示完整名单会再次收件。
11. 桌面和移动视口下列表、筛选、分页、详情正文和长邮箱不溢出或重叠。

### 12.3 验收场景

1. 用户正式发送修订 3，随后修改正文和名单形成修订 5，再次正式发送；历史出现两条独立 formal，分别还原修订 3 和 5 的完整内容及名单。
2. 用户从当前名单删除某地址；旧批次详情仍展示该地址和原投递结果，新批次不再包含它。
3. 当前系统有三个已通过审核轮次，每轮存在不同类型发送；系统级历史能够查看所有批次及详情。
4. 新请求完全不提供 operator，测试、正式和对账均按各自其他校验正常执行。
5. SMTP 结果未知形成 Pending 后，正文、名单、附件和新发送全部被阻断；填写结论、原因和确认完成对账后恢复。
6. 一次 formal 部分失败后，页面不显示重试或补发；用户确认完整重发时，旧链路被追加结束事件，新 formal 面向完整当前 To/Cc。
7. 两个页面同时发送且使用不同幂等键时，只产生一个 Pending 和一次 SMTP 调用。

## 13. 运维与文档

更新领域词汇和 ADR，使以下定义保持一致：

- `sent` 是“至少完成过一次正式发送”，不是编辑终态。
- 同一交维邮件允许多个独立正式根批次。
- 操作人声明仅存在于历史数据，不再是新请求字段。
- 系统级发送历史跨审核轮次汇总，但每个详情仍来自独立快照。
- 失败恢复只允许完整重发，旧重试和修订补发批次仅作为历史类型保留。

README 需要更新发送操作说明、Pending 对账字段和历史查询接口。永久保留、联合备份、内容哈希校验和容量监控要求不变。
