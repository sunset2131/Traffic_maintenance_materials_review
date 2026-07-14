# 确认交维邮件：AI 信息档案、富文本草稿与人工发送规范

## 1. 状态与适用范围

状态：已完成需求拷打，可进入实施计划。

配套文档：

- 领域模型与状态机：`docs/handover-email-domain-model.md`
- 领域术语：`docs/domain-glossary.md`
- ADR 索引：`docs/architecture/decisions/README.md`
- 剩余风险：`docs/handover-email-risk-register.md`

本设计取代 `2026-07-13-handover-email-editor-delivery-design.md` 中以下决策：

- 取代“结构化字段编辑 + HTML 预览”，改为“后台结构化信息档案 + 前台富文本正文”。
- 取代“不提供自由富文本或 HTML 编辑”，改为 Tiptap 富文本与 CodeMirror 6 HTML 源码双模式。
- 取代“先上线纯人工版、后整改 AI”，改为先完成邮件所需的最小系统级 AI 归并层。

本轮只提供以下附件能力：

- 人工上传附件。
- 一键生成并附加当前审核轮次 PDF。

从原始审核 ZIP 选择文件、自动生成联系人表和团队表不在本轮范围内。原附件管理设计保留为后续扩展参考，不作为本轮验收范围。

本轮不增加登录、SSO、RBAC、异步任务队列、定时发送或自动发送。根据 `ADR-001`，本轮明确接受受控内网中的无身份认证发送模式；操作人信息只是未经验证的声明，不是可信身份。根据 `ADR-004`，远程图片 URL 只能作为导入来源，正式邮件必须使用冻结的 CID 内嵌图片。

### 1.1 规范性用语

- **必须/不得**：实现和验收不可偏离的强制要求。
- **应当/不应当**：默认必须满足；只有形成新的 ADR 后才可偏离。
- **可以**：不影响核心业务契约的可选实现。

当本文与旧设计冲突时以本文为准；当本文与 ADR 冲突时，先修正文档使其一致，不允许由实现者自行选择解释。

## 2. 目标

审核状态为 `passed` 的审核轮次可以创建“确认交维邮件”草稿。系统根据该轮审核的 AI 信息档案和版本化模板生成完整 HTML 初稿，用户使用富文本编辑器或 HTML 源码编辑器修改，导入 To/Cc，管理附件，测试发送并在二次确认后手动正式发送。

正式发送成功后冻结草稿和发送快照。修改或补发必须复制为新草稿，历史内容不可被当前草稿覆盖。

## 3. 核心设计原则

### 3.1 后台结构化，前台富文本

系统内部保留可追溯的机器数据契约，但不要求用户逐项填写结构化表单。用户进入邮件功能后直接看到可编辑的完整邮件正文。

### 3.2 AI 不替用户编造事实

AI 只能从审核材料和已有提取证据中选择、归并或总结。缺失、冲突或低置信度内容写入统一的待确认标记，不生成无证据事实。

### 3.3 初稿只生成一次

首次创建草稿时渲染模板。后续模板升级、AI 重跑或信息档案变化不会覆盖人工编辑。重新生成必须由用户显式触发，并产生新的草稿版本。

### 3.4 手动发送

确认交维邮件只能由用户显式点击测试或正式发送触发。审核完成、草稿创建、保存、预览、附件操作、应用启动和后台任务都不得自动发送。

### 3.5 发送前冻结

SMTP 调用前必须创建并提交不可变发送快照。发送结果按收件人记录，保证失败、部分失败和进程中断均可审计。

### 3.6 账户秘密排除

根据 `ADR-002`，账号名称、内网 IP、端口和主机名可以进入 AI 信息档案和邮件；密码、Token、Cookie、私钥、AK/SK、客户端密钥及带凭据的连接信息不得进入 AI 提示、结构化档案、正文或可解析附件。`ADR-003` 定义的 `unscanned` 不透明附件是已接受例外，系统不能保证其字节或发送快照不含账户秘密。

秘密检测和替换必须在材料正文进入现有逐项 AI 提取之前执行，并在 AI 结果持久化、档案写入、草稿保存和发送前重复校验。检测日志不得包含秘密原值。

## 4. 总体架构

新增五个业务边界：

1. `system_profile`：按审核轮次归并系统级 AI 信息和证据。
2. `handover_template`：管理版本化邮件模板和初稿渲染。
3. `handover_draft`：管理草稿、修订号、正文净化和复制。
4. `handover_recipient_attachment`：管理 XLSX 导入、收件人和精简附件能力。
5. `handover_delivery`：管理测试发送、正式发送、快照、幂等和失败重试。

数据流：

```text
审核材料
-> 现有逐项 AI 提取和评分
-> 系统级信息档案归并
-> 版本化模板生成 HTML 初稿
-> Tiptap / CodeMirror 6 人工编辑
-> 导入或维护 To/Cc
-> 上传附件或附加审核 PDF
-> 人工确认
-> 冻结发送快照
-> SMTP 发送
-> 保存逐收件人结果
```

## 5. 系统级 AI 信息档案

### 5.1 与现有审核的关系

现有 AI 提取继续服务逐项审核和评分。本轮不推翻 `rules.json`、预判或评分决策，而是在合并报告之上增加系统级归并层。

每个审核轮次拥有独立的信息档案生成历史。每次生成或重试创建不可变版本，档案不能只保存系统最新版，否则无法还原历史草稿使用的 AI 信息。

复审完成后，以“上一轮已通过项 + 本轮复审项”的合并报告生成新档案，旧档案保持不变。

根据 `ADR-015`，审核接口只保存并返回审核结果，不生成系统级信息档案。用户首次进入已通过审核轮次的邮件功能时才显式生成。未通过轮次不能触发生成。

生成状态使用 `not_requested|generating|ready|partial|failed`。生成接口幂等且单飞，通过带 attempt ID 和过期时间的租约避免并发模型调用；租约过期后允许用户重试。失败或部分成功不改变审核状态，用户也可以跳过 AI，使用模板创建人工草稿。

### 5.2 信息主题

`v1` 档案覆盖：

- 系统基本信息：系统名称、系统等级。
- 交维信息：交维或并行维护开始日期、并行维护期限、涉及团队。
- 运维责任：运维科室、主管、团队。
- 开发责任：开发科室、主管、团队。
- 运营责任：运营科室、主管、团队。
- 数据库责任：数据库科室、主管、团队。
- 主机 OS 责任：维护科室、主管、团队。
- 账号管理：账号归属、申请方式、程序账号、访问地址或主机、可用范围。
- 工程配合：应用发布、主机重启、版本变更、全局参数变更等责任边界。
- 安全加固：安全报告、漏洞整改、基线扫描、开源软件扫描和处理团队。
- 故障处理：常规维护范围、升级协作边界和涉及团队。
- 签名：姓名、手机、邮箱。

### 5.3 单条信息契约

每条归并信息至少保存：

```json
{
  "value": "...",
  "source_file": "...",
  "evidence": "...",
  "confidence": "high|medium|low",
  "review_item": "...",
  "extracted_at": "...",
  "candidates": [],
  "status": "resolved|missing|conflict"
}
```

### 5.4 归并规则

1. 复用逐项 AI 提取结果。
2. 通过确定性映射将同义字段归入统一主题。
3. 相同值去重，不同值保留为候选并标记冲突。
4. 根据 `ADR-020`，仅对有证据的冲突或需要摘要的内容调用独立配置的企业内部模型；完全缺失时直接标记 `missing`，不调用 AI 猜测。
5. AI 归并输入只包含候选值及其证据，不允许脱离证据补充事实。
6. 归并结果与审核轮次、模型、提示版本和生成时间一起保存。
7. 候选值和证据必须先经过账户秘密排除；命中秘密的原值不得进入档案或日志。

内部档案模型未配置、不可用或调用失败时，不回退到现有外部 AI。服务改用确定性归并：一致候选按规则保存，冲突保留为 `conflict`，需要摘要的内容标记待确认。

内部档案模型使用独立 Base URL、模型、凭据和超时配置。凭据不得进入数据库、日志、档案或快照。现有逐项审核 AI 的端点选择本轮不改变。

档案完整状态枚举为 `not_requested|generating|ready|partial|failed`。档案失败不改变审核状态，也不阻止人工创建草稿；缺失内容使用待确认标记。

### 5.5 改造边界

本轮必须前置：档案契约、现有提取结果适配器、证据归并、持久化和模板映射。

后续专项整改：统一文档切片与检索、跨审核项共享证据、减少重复模型调用、置信度校准、冲突质量和系统级信息复用。

## 6. `v1` 邮件模板

根据 `ADR-014`，模板作为代码和静态资源随仓库发布。每个版本 ID 和内容哈希不可变；任何内容或映射变化都创建新版本。系统不提供全局模板编辑页面。

应用配置指定新草稿默认模板。页面可以查看和选择已部署版本，但不能修改模板文件。默认版本回滚只影响之后创建或显式重新生成的草稿，不覆盖已有草稿。

模板依据用户提供的邮件示例，采用以下结构：

1. 主题：默认使用 `关于{系统名称}交维新进展-{YYYYMMDD}`，允许用户修改。
2. 称呼：各位好。
3. 开场说明：涉及团队、系统名称、并行维护开始日期和暂定期限。
4. 系统与责任团队表。
5. “后续如有更新，请及时通知”等固定提醒。
6. 维护工作边界划分提要。
7. 账号管理。
8. 工程配合。
9. 安全加固。
10. 系统故障处理服务。
11. 签名、手机和邮箱。

责任表 `v1` 包含：

```text
系统名称 | 系统等级
运维科室 | 运维主管 | 运维团队
开发科室 | 开发主管 | 开发团队
运营科室 | 运营主管 | 运营团队
数据库科室 | 数据库主管 | 数据库团队
主机OS维护科室 | 主机OS维护主管 | 主机OS维护团队
```

模板使用兼容邮件客户端的表格和内联样式。桌面端尽量还原示例中的横向责任表；窄屏允许单元格换行，不依赖 JavaScript 或客户端脚本。

模板只负责渲染，不直接调用 AI。模板版本与草稿一起保存。

根据 `ADR-005`，模型置信度为 `high` 且同时具备来源文件、可定位原文证据、无冲突、格式有效并通过账户秘密排除时，允许直接预填。直接预填不代表事实已验证或人工已确认。

根据 `ADR-008`，本轮不建立人工真值集，不设置准确率发布门槛或影子运行，开发完成后直接启用高置信度预填，最终正确性由发送人整封检查承担。系统不得宣称达到特定准确率。

系统提供独立紧急开关 `HANDOVER_AI_DIRECT_PREFILL_ENABLED`。关闭后，新草稿中的全部 AI 值均使用待确认标记；开关不覆盖已有草稿。

中低置信度、缺失来源或证据、冲突、格式失败或缺失的值在首次初稿中统一渲染为：

```text
【待确认：字段名称】
```

根据 `ADR-009`，待确认标记只用于初稿提示。用户可以修改或删除，系统不检查是否已经补全；即使标记仍存在也不阻断正式发送。

## 7. 草稿与编辑器

### 7.1 访问条件

系统工作区增加“确认交维邮件”标签。只有当前审核轮次 `status == "passed"` 时启用。前端禁用只用于体验，后端必须独立校验。

### 7.2 草稿生命周期

- 根据 `ADR-010`，每个审核轮次最多一份 `active` 草稿，唯一性由数据库约束或等效事务锁保证。
- 首次进入：创建接口幂等；已有活动草稿时直接返回，没有时才根据信息档案和当前模板创建主题及 HTML 初稿。
- 保存：防抖自动保存，同时提供显式保存按钮。
- 冲突：保存携带 `expected_revision`，版本不一致返回 409，不覆盖服务端内容。
- 重新生成：二次确认后，将原活动草稿标记为 `superseded`，从指定档案和模板创建新活动草稿，不覆盖原内容。
- 废弃：用户显式将活动草稿标记为 `abandoned`。
- 正式发送成功：草稿锁定，不能编辑、修改附件或再次正式发送。
- 修改或补发：从历史草稿或发送快照复制为新草稿。
- Pending 未人工对账前禁止重新生成、废弃或复制。

草稿至少保存：审核轮次、信息档案版本、模板版本、模板内容哈希、主题、正文 HTML、纯文本正文、`active|superseded|abandoned|sent` 状态、修订号、来源草稿 ID、创建来源和时间。

### 7.3 富文本模式

富文本编辑器使用 Tiptap。工具栏提供：

- 撤销、重做。
- 粗体、斜体、下划线。
- 标题和正文。
- 有序与无序列表。
- 文字颜色和对齐。
- 链接。
- 表格增删行列。
- 图片。
- 清除格式。

Word 或网页粘贴内容需要清理不安全标签和样式。

### 7.4 HTML 源码模式

HTML 源码编辑使用 CodeMirror 6。允许编辑常用 HTML、内联 CSS、表格、链接和远程图片导入地址。

安全边界：

- 允许输入 `<img src="https://...">` 作为图片导入来源。
- 禁止非 HTTPS 图片来源。
- 禁止 `<script>`、`<iframe>`、`<object>`、`<embed>` 和表单。
- 禁止事件属性，例如 `onclick`、`onerror`。
- 禁止 `javascript:` 等可执行 URL。
- 内联 CSS 使用属性白名单；禁止 `expression`、`@import`、脚本协议和非图片用途的 `url()`。
- 服务端保存时必须再次按白名单净化。

根据 `ADR-004`，保存时后端必须下载并冻结远程图片，将草稿 HTML 改写为受控图片资源引用。正式发送时再改写为 `cid:`。保存后的编辑和预览不得继续请求原始外部 URL。

图片下载只允许配置的域名，且必须对 DNS、连接地址和每次重定向执行 SSRF 检查。默认拒绝 loopback、link-local、私有网段、组播和保留地址；企业内网图片服务器只能按具体主机单独放行。允许 PNG、JPEG、GIF、WebP，禁止 SVG 和无法确认类型的内容。

源码存在非法标签或语法问题时保留当前源码并列出错误，不直接切换回富文本。净化删除内容时返回删除项摘要，用户确认后才能继续发送。

草稿保存前扫描账户秘密。疑似密码、Token、密钥、Cookie、私钥或带凭据连接串会阻断保存，并只返回命中的规则和位置类型，不回显秘密原文。账号名称、内网 IP、端口和主机名不触发该阻断。

预览运行在不授予脚本、导航、表单和同源权限的 `sandbox iframe` 中。

### 7.5 AI 来源查看

页面不显示结构化字段表单。可折叠的 AI 来源侧栏只用于查看初稿采用的值、来源、证据、置信度、模型和提示版本，不要求逐项确认，人工正文修改也不反向覆盖信息档案。直接预填内容必须标明“AI 高置信度预填”，不得标为“已验证”或“已确认”。

AI 来源侧栏只说明首次初稿的生成依据。用户自由修改后，系统不判断当前正文是否仍使用这些值，也不把来源侧栏解释为当前正文的事实证明。

## 8. 收件人和 XLSX 导入

收件人支持手工维护 To/Cc，以及 `.xlsx` 批量导入。系统提供标准导入模板，只有两列：

```text
邮箱 | 类型
user@example.com | 收件人
manager@example.com | 抄送
```

规则：

- 类型只接受“收件人”或“抄送”，可兼容大小写不敏感的 `To`、`Cc`。
- 上传后先解析预览，不立即写入草稿。
- 错误行显示行号、原值和原因；任一数据行错误都会阻断整次应用，不允许忽略错误行或只导入有效子集。
- 同一邮箱大小写不敏感去重。
- 同一邮箱同时为 To 和 Cc 时保留 To，并显示警告。
- 根据 `ADR-011`，预览展示相对当前名单将删除、将新增和类型变化；用户确认后以 Excel 为完整来源，原子替换草稿全部 To/Cc，不保留旧手工地址。
- 预览令牌绑定文件哈希、草稿 ID、草稿修订号和过期时间；应用时携带令牌与 `expected_revision`，条件变化后必须重新预览。
- 正式发送至少一个 To，Cc 可以为空。
- 根据 `ADR-012`，应用不限制 To+Cc 人数且不自动拆分；完整名单作为单封邮件交给 SMTP。XLSX 仍受文件大小、解析时间、单元格长度和工作表数量等技术资源限制。
- 根据 `ADR-013`，完整 To/Cc 写入邮件头并对所有收件人可见，不支持 Bcc 或逐人隐私发送。
- 根据 `ADR-016`，To、Cc、测试、原样重试和修订补发地址不限制邮箱域名，也不显示外部域名额外警告；系统只校验邮箱语法、规范化和去重。

## 9. 附件

本轮支持：

- 人工上传允许类型的附件。
- 调用现有 PDF 报告能力，生成并附加当前审核轮次 PDF。

人工上传允许 `.pdf`、`.doc`、`.docx`、`.xls`、`.xlsx`、`.csv`、`.txt`、`.zip`、`.png`、`.jpg`、`.jpeg`。拒绝脚本、可执行文件、HTML、SVG 和包含危险扩展段的双扩展名。

根据 `ADR-003`，附件内容扫描分为：

- `scanned`：成功提取文本并完成账户秘密检测。
- `blocked`：检测到账户秘密或违反安全规则，禁止保存或发送。
- `unscanned`：ZIP、图片、加密、损坏或无法可靠解析的文件；受控内网模式允许发送。

可解析附件执行尽力秘密扫描，命中时严格阻断。`unscanned` 附件不要求用户声明，但必须在附件列表、正式确认页和发送快照中清楚显示扫描状态。系统明确不保证 `unscanned` 附件不含账户秘密。

附件字节不得进入 AI 提示或系统级信息档案。生成的审核 PDF 也必须执行相同附件扫描和完整性流程。

附件保存在受控根目录。数据库保存显示文件名、MIME 类型、大小、SHA-256 和相对存储键，不保存客户端路径。

发送前重新校验文件存在、受控路径、大小和哈希。默认单个普通附件或内嵌图片上限为 15 MB，普通附件与 CID 图片合计上限为 20 MB；部署可以通过环境变量调整，并承担 SMTP MIME Base64 膨胀后的限制风险。

## 10. 发送与审计

### 10.1 操作人

当前系统没有登录鉴权。测试和正式发送要求填写操作人姓名和邮箱；工号和部门可选。该信息定义为“操作人声明”，系统不验证其真实身份，不能作为可信身份或不可抵赖证据，也不改变 SMTP From。

发送快照同时记录服务端解析的客户端 IP、User-Agent 和请求时间。客户端 IP 只用于辅助定位请求来源，不代表具体人员身份。

根据 `ADR-018`，From 和 Reply-To 由部署配置固定，页面只读，草稿接口不接受用户覆盖。发送前服务端重新读取并校验配置，发送快照保存当次实际使用值。配置缺失、非法或与 SMTP 身份不兼容时阻断测试和正式发送。

### 10.2 部署控制

确认交维发送使用独立环境开关，默认关闭。测试和正式发送接口只有在开关启用且请求来源符合部署侧 IP/CIDR 白名单时才可用。

系统只能部署在本机或受控内网，禁止公开网络访问。反向代理或主机防火墙必须限制来源地址，并对发送接口配置请求频率、请求体大小和并发限制。只有来自明确配置的可信反向代理时，后端才读取其客户端 IP 请求头。

### 10.3 测试发送

- 测试地址由用户临时填写，不使用正式 To/Cc。
- 主题增加 `[测试]` 前缀。
- 正文顶部增加测试提示。
- 可以携带当前附件。
- 每次测试创建独立快照。
- 测试发送不锁定草稿。
- 根据 `ADR-019`，测试发送不是正式发送前置条件。系统记录测试对应的草稿修订号，当前修订未测试、测试失败或只有旧修订测试记录时只在确认页提示，不阻断正式发送。

### 10.4 正式确认

正式发送前展示：

- 系统和审核轮次。
- From、Reply-To。
- 完整 To/Cc 及数量。
- “完整 To/Cc 将对所有收件人可见”的明确提示。
- 主题和最终正文预览。
- 图片原始来源域名、内嵌数量及总大小。
- 附件名称、大小和总量。
- 每个附件的 `scanned` 或 `unscanned` 状态。
- 操作人。
- 当前修订的测试状态；该状态只提示，不阻断。

操作人必须勾选“我已检查邮件正文、收件人、抄送人和附件，并确认发送该邮件”。

确认页明确说明：系统只检查技术与安全条件，不检查正文业务内容的完整性、正确性或与 AI 档案的一致性，发送人承担最终检查责任。

### 10.5 固定发送顺序

```text
校验请求结构、网络边界和发送开关
-> 读取幂等键及请求指纹
-> 已存在相同请求则直接返回原批次
-> 重新读取数据库状态
-> 校验审核仍通过
-> 校验草稿修订号和状态
-> 净化并检查最终 HTML
-> 检查账户秘密
-> 校验并冻结内嵌图片
-> 校验主题和正文非空
-> 校验 To/Cc 和附件
-> 创建 pending 不可变快照
-> 提交快照
-> 调用 SMTP
-> 保存逐收件人结果
-> 汇总批次和草稿状态
```

### 10.6 结果状态

- `sent`：全部成功，锁定草稿。
- `partial`：部分失败，草稿仍可编辑。根据 `ADR-007`，可以原样重试旧快照，也可以用草稿新修订只向失败地址执行修订补发；不得把两个版本合并为同一发送批次。
- `failed`：全部失败，不锁定草稿。
- `pending`：SMTP 调用前已保存快照，但结果未知。根据 `ADR-006`，必须人工对账，禁止自动超时、自动失败或自动重发。

每个测试、正式发送或重试请求使用客户端生成的 UUID 幂等键。相同幂等键返回原批次，不再次调用 SMTP。

### 10.7 失败重试与复制补发

失败或部分失败批次可以执行原样重试，只向上一批失败地址投递上一批冻结的主题、正文、附件和收件人类型，不读取后来修改的草稿，也不重复投递上一批成功地址。

部分成功后也允许执行修订补发：用户编辑并保存草稿后，使用新修订创建独立快照，只向上一批失败地址发送新版本。确认页必须明确提示成功地址已收到旧版本。发送历史按邮箱展示其实际收到的批次和草稿修订号。

根据 `ADR-022`，第一次正式发送冻结根目标地址集合。部分成功后不能在原活动草稿中增删该集合；变更收件人必须复制为新草稿。根目标中的每个邮箱跨原发送、原样重试、修订补发或人工对账至少成功一次，且不存在 Pending 时，草稿自动转为 `sent` 并锁定，不要求所有邮箱收到同一修订。

如果需要让全部 To/Cc 收到更新版，必须复制历史草稿或发送快照生成新草稿，再执行完整正式发送，保留来源关系并创建新的审计链。

### 10.8 Pending 人工对账

处理人根据 SMTP 日志、发件箱、邮件网关记录或收件确认，将 `pending` 显式处理为 `sent` 或 `failed`。请求必须包含操作人声明、固定二次确认、非空处理原因和可选外部日志或工单引用。

原发送快照不得修改。系统追加独立对账事件，记录处理前后状态、操作人声明、客户端 IP、User-Agent、原因、引用和时间。对账前禁止重试、复制发送或为同一草稿创建新的正式发送批次；同一批次并发或重复处理返回 409。

对账事务必须把该 Delivery 中仍为 `pending` 的 envelope recipient 结果统一改为处理结论 `sent` 或 `failed`，再更新批次状态并追加事件；三者必须原子提交。

### 10.9 规范状态机

#### 信息档案

| 当前状态 | 命令 | 下一状态 | 约束 |
|---|---|---|---|
| `not_requested` | 生成 | `generating` | 仅已通过审核轮次；创建唯一有效租约 |
| `generating` | 完整成功 | `ready` | 保存归并结果、模型和提示版本 |
| `generating` | 部分成功 | `partial` | 保存可用值及错误摘要 |
| `generating` | 失败 | `failed` | 不改变审核状态 |
| `generating` | 租约过期后重试 | 旧版本 `failed` + 新版本 `generating` | 原子标记 `LEASE_EXPIRED`，generation_no + 1 |
| `partial` / `failed` | 显式重试 | 新版本 `generating` | 旧版本不可变；generation_no + 1 |

同一审核轮次同一时间必须最多存在一个未过期生成租约。过期恢复必须在同一事务中结束旧版本并创建新版本。完成写入必须比较 profile ID、attempt ID 和 `status=generating`；迟到的旧模型响应必须丢弃。

#### 草稿

| 当前状态 | 命令 | 下一状态 | 约束 |
|---|---|---|---|
| 无活动草稿 | 创建 | `active` | 同一审核轮次最多一个 active |
| `active` | 保存 | `active` | `expected_revision` 匹配后 revision + 1 |
| `active` | 重新生成 | `superseded` + 新 `active` | 原草稿不覆盖 |
| `active` | 废弃 | `abandoned` | 存在未对账 Pending 时禁止 |
| `active` | 复制 | `superseded` + 新 `active` | 新草稿记录来源 ID |
| `active` | 根目标全部成功 | `sent` | 不存在 Pending；之后不可编辑 |

`superseded|abandoned|sent` 是终态，不得恢复为 `active`。主题、正文、普通附件、内嵌图片、允许阶段内的收件人变化都必须增加修订号。

#### 发送批次

| 当前状态 | 事件 | 下一状态 | 约束 |
|---|---|---|---|
| 无批次 | 创建快照 | `pending` | 必须先提交数据库，再调用 SMTP |
| `pending` | 全部地址成功 | `sent` | 保存逐地址结果 |
| `pending` | 部分地址成功 | `partial` | 保存成功和失败地址 |
| `pending` | 全部地址失败 | `failed` | 不锁定草稿 |
| `pending` | 人工确认已发送 | `sent` | 追加对账事件 |
| `pending` | 人工确认未发送 | `failed` | 追加对账事件 |

`sent|partial|failed` 是批次终态。原样重试和修订补发必须创建新的 Delivery，禁止修改原批次状态或快照。

### 10.10 发送类型与根链路

| 类型 | 收件目标 | 内容来源 | 对草稿影响 |
|---|---|---|---|
| `test` | 临时测试地址 | 当前修订快照，加测试前缀与提示 | 不建立根目标，不锁定 |
| `formal` | 当前完整 To/Cc | 当前修订快照 | 创建根目标集合 |
| `retry_unchanged` | 父链路失败地址 | 父批次冻结快照 | 不读取当前草稿内容 |
| `resend_revised` | 根链路当前失败地址 | 当前草稿新修订 | 成功地址不会重复收到 |

第一次 `formal` 冻结根目标地址集合。Partial 之后主题、正文和附件可以继续修改，但收件人集合不得改变。全部根目标跨批次至少成功一次且没有 Pending 时，草稿必须转为 `sent`。SMTP 接受只表示同步投递成功；本轮不处理异步退信。

### 10.11 并发与幂等不变量

- 草稿创建必须通过数据库唯一约束和事务保证单一活动草稿，不能依赖前端。
- 所有草稿修改必须比较 `expected_revision`；冲突返回当前 revision，不接受最后写入覆盖。
- 测试、正式、原样重试和修订补发分别携带全局唯一 UUID 幂等键。
- 同一幂等键与原请求类型、资源或规范化载荷不一致时返回 409；一致时必须在当前草稿状态校验前返回原批次，保证响应丢失后的安全重试。
- 幂等记录必须在 SMTP 调用前提交，并永久保留。
- 同一草稿存在 Pending 时，必须拒绝新 Formal、重试、修订补发、重新生成、复制和废弃。
- 收件人导入预览必须绑定草稿 ID、revision、文件 SHA-256 和过期时间，应用时再次比较全部绑定条件。

## 11. 数据模型规范

新增表：

- `system_information_profiles`：审核轮次级 AI 信息档案。
- `handover_email_drafts`：邮件草稿和修订号。
- `handover_email_recipients`：草稿 To/Cc。
- `handover_content_objects`：普通附件和内嵌图片共用的不可变内容对象。
- `handover_email_attachments`：草稿附件引用。
- `handover_email_inline_images`：受控下载图片、来源、哈希和草稿引用。
- `handover_recipient_import_previews`：XLSX 预览、差异、错误和应用状态。
- `handover_email_deliveries`：不可变发送批次快照。
- `handover_email_delivery_recipients`：逐收件人结果。
- `handover_email_delivery_events`：Pending 对账等追加式状态事件。

本轮只新增表和索引，不修改现有 `systems|review_runs|review_items|system_contacts|review_notifications` 字段。SQLite 外键必须启用；时间统一保存 UTC，API 输出 ISO 8601。

### 11.1 `system_information_profiles`

关键字段：

| 字段 | 约束 |
|---|---|
| `id` | 主键 |
| `review_run_id` | 审核轮次外键 |
| `status` | 数据库只保存 `generating|ready|partial|failed`；`not_requested` 是无记录时的 API 虚拟状态 |
| `generation_no` | 同一审核轮次从 1 递增 |
| `attempt_id` | 当前生成 UUID；完成时必须匹配 |
| `lease_expires_at` | generating 租约过期时间 |
| `source_report_hash` | 输入合并报告的 SHA-256 |
| `provider_type` | `internal_ai|deterministic` |
| `model_name` / `prompt_version` | 可空；不得保存凭据 |
| `profile_schema_version` | 档案 JSON 契约版本 |
| `profile_json` | 该生成版本的不可变档案对象；失败时可以为空对象 |
| `error_code` / `error_summary` | 不得含秘密或完整模型响应 |
| `created_at` / `updated_at` / `completed_at` | UTC |

`review_run_id + generation_no` 必须唯一。同一 ReviewRun 同时最多一行未过期 `generating`。重试创建新行，不修改旧 `ready|partial|failed` 行；草稿通过 `profile_id` 直接引用具体生成版本。

### 11.2 `handover_email_drafts`

关键字段：

| 字段 | 约束 |
|---|---|
| `id` | 主键 |
| `review_run_id` | 外键，必须指向 passed 审核 |
| `profile_id` | 可空；跳过 AI 时为空 |
| `profile_generation_no` | 冗余展示值，必须与 profile_id 对应行一致 |
| `template_version` / `template_hash` | 必填且版本内容不可变 |
| `status` | `active|superseded|abandoned|sent` |
| `revision` | 从 1 开始，任何可编辑内容变化 +1 |
| `subject` / `html_body` / `text_body` | 净化后内容；主题与正文非空 |
| `creation_mode` | `ai|template_only|regenerate|copy` |
| `source_draft_id` | copy/regenerate 时关联来源草稿 |
| `created_at` / `updated_at` / `sent_at` | UTC |

必须创建“每个 `review_run_id` 只有一行 `status='active'`”的部分唯一索引或等效事务约束。终态草稿的正文、收件人、附件和图片不得修改。

### 11.3 `handover_email_recipients`

| 字段 | 约束 |
|---|---|
| `id` / `draft_id` | 主键与草稿外键 |
| `email` | 原始展示地址 |
| `normalized_email` | 去空白并规范化域名后的比较值 |
| `recipient_type` | `to|cc` |
| `sort_order` | 稳定展示顺序 |

`draft_id + normalized_email` 必须唯一。同一邮箱 To/Cc 冲突时只保存 To。Partial 产生根目标后，该活动草稿的收件人行不得变化。

### 11.4 内容对象、附件和图片

`handover_content_objects` 保存：`sha256` 唯一键、相对 `storage_key`、真实 MIME、字节大小和创建时间。文件路径必须由服务端根据哈希生成，客户端不能提交。

`handover_email_attachments` 保存：草稿外键、内容对象外键、显示文件名、来源类型 `upload|review_pdf`、扫描状态 `scanned|unscanned`、扫描规则版本和创建时间。`blocked` 是拒绝结果，不得写成可用附件行。同一草稿显示文件名大小写不敏感唯一。

`handover_email_inline_images` 保存：草稿外键、内容对象外键、原始 HTTPS URL、规范化来源主机、宽高、草稿资源 ID 和创建时间。发送时 CID 按 Delivery 生成，不能把草稿资源 ID 当作跨批次 CID。

内容对象永久保留，不做引用计数删除。读取、预览和发送前必须重新校验实际路径、大小和 SHA-256。

### 11.5 `handover_recipient_import_previews`

保存 token 哈希、草稿 ID、expected revision、XLSX SHA-256、规范化最终名单、差异、全部错误、创建时间、过期时间和 applied 时间。原始 token 只返回客户端，不明文入库。

存在任一错误时不得生成可应用状态。应用必须在同一事务中锁定预览、比较 revision、替换全部收件人、增加草稿 revision，并标记预览已应用。相同预览不得应用两次。

### 11.6 `handover_email_deliveries`

关键字段：

| 字段 | 约束 |
|---|---|
| `id` / `draft_id` | 主键与草稿外键 |
| `root_delivery_id` | Test/Formal 为空；retry/resend 必须指向根 Formal |
| `parent_delivery_id` | 重试或补发的直接父批次 |
| `delivery_type` | `test|formal|retry_unchanged|resend_revised` |
| `status` | `pending|sent|partial|failed` |
| `idempotency_key` | 全局唯一 UUID |
| `request_fingerprint` | 类型、资源和规范化请求的 SHA-256 |
| `draft_revision` | 冻结修订号 |
| `snapshot_json` | 版本化不可变快照 |
| `operator_json` | 未验证操作人声明 |
| `client_ip` / `user_agent` | 请求来源 |
| `confirmation_text` / `confirmed_at` | Formal、重试、补发和对账必填 |
| `requested_at` / `completed_at` | UTC |

Formal 的有效根 ID 为自身 `id`；子批次的有效根 ID 为 `root_delivery_id`。Test 不属于正式根链路。

`snapshot_json` 必须包含审核轮次、档案生成版本、模板版本和哈希、主题、HTML、纯文本、固定 From/Reply-To、完整可见 To/Cc、envelope recipients、内嵌图片来源与内容对象、附件元数据/哈希/扫描状态，以及测试提示或版本分歧说明。快照只引用永久内容对象，不把客户端路径写入数据库。

Delivery 创建后，除 `status|completed_at` 和追加的逐地址结果外，快照字段不得修改。状态更新和逐地址结果必须在同一事务中完成。

### 11.7 收件人结果与事件

`handover_email_delivery_recipients` 保存 Delivery 外键、normalized email、快照中的 To/Cc 类型、是否属于本次 envelope、结果 `pending|sent|failed`、SMTP 响应摘要和错误代码。错误摘要不得含凭据。

根目标逐地址成功账本必须从根链路全部 recipient 结果查询计算，不另设可变布尔汇总作为事实来源。

`handover_email_delivery_events` 仅追加，保存事件类型、处理前后状态、操作人声明、客户端 IP、User-Agent、原因、外部引用和时间。Pending 对账不得更新或删除旧事件。

### 11.8 永久保留

根据 `ADR-017`，AI 档案、全部草稿状态、收件人、附件、CID 图片、测试和正式快照、逐收件人结果及对账事件永久保留。系统不执行自动清理，不提供业务页面删除历史记录或物理附件的能力。

数据库和附件存储必须统一纳入备份、恢复和容量监控。监控至少覆盖数据库大小、附件总量、剩余磁盘空间和增长趋势。

### 11.9 静态存储访问控制

根据 `ADR-021`，SQLite、附件、CID 图片和备份不要求静态加密，可以明文保存。应用必须使用专用低权限系统账户，数据库、附件、配置和备份目录通过最小权限 ACL 限制访问，且不得由静态文件服务器直接暴露。

系统不宣称提供静态加密。取得宿主机、磁盘或备份读取权限的人员可能读取全部永久保留内容。

## 12. 错误行为

- 审核记录存在但状态未通过时创建档案、草稿或发送：409。
- Origin、自定义请求头或部署网络来源不符合边界：403，且不得创建或修改业务记录。
- 草稿、审核轮次、附件或发送批次不存在：404。
- 草稿修订号、锁定状态、同名附件或数据完整性冲突：409。
- XLSX、邮箱、HTML、图片来源、附件或确认信息非法：400。
- 图片域名未授权、SSRF 检查失败、下载超时、超限或内容类型不符：400，且不得保存包含原始外链的草稿版本。
- HTML、XLSX、普通附件、图片或合计字节超过配置上限：413。
- 正文或主题命中账户秘密：400，阻断保存和发送，错误响应不得回显秘密值。
- 附件内容缺失、大小或哈希变化：409 并阻断发送。
- 附件扫描状态为 `blocked`：400 并阻断保存或发送；`unscanned` 在受控内网模式下允许发送。
- AI 档案部分失败：不影响审核，初稿使用待确认标记；标记不阻断发送。
- SMTP 部分拒收：逐地址记录，批次为 `partial`。
- SMTP 整体异常：目标地址全部标记失败。
- From 或 Reply-To 部署配置缺失、格式非法或与 SMTP 身份不兼容：503，且不创建发送快照。
- SMTP 因收件人数或服务器策略拒绝：按实际返回记录 failed 或 partial，提示用户检查服务器限制；系统不自动拆分重试。
- 有效邮箱不因域名被阻断或警告；外部域名误发风险由发送人承担。
- 进程在 SMTP 期间中断：保留 `pending`，只允许按 ADR-006 人工对账。
- Pending 对账缺少原因或确认：400；批次状态已经变化或重复处理：409。
- 发送开关关闭或强制部署配置不完整：503；审核和只读历史接口仍可使用。

## 13. API 契约

### 13.1 通用规则

- JSON 接口使用 UTF-8；文件上传使用 multipart。
- 请求模型语法错误由 FastAPI 返回 422；业务校验错误使用本文定义的 400/403/404/409/413/503。
- 所有草稿修改必须携带 `expected_revision`，成功后返回完整 Draft Resource。
- 所有发送命令必须携带 UUID `idempotency_key`。Formal、重试、补发和 Pending 对账还必须携带固定确认文本。
- 错误响应不得包含账户秘密、AI 凭据、SMTP 凭据、完整 AI 提示/响应、附件正文或内部堆栈。

统一业务错误：

```json
{
  "detail": {
    "code": "DRAFT_REVISION_CONFLICT",
    "message": "草稿已被其他页面更新，请重新加载。",
    "context": {
      "draft_id": 12,
      "expected_revision": 4,
      "current_revision": 5
    }
  }
}
```

`context` 只能包含定位和恢复所需的非敏感值。

操作人声明统一形状：

```json
{
  "name": "张三",
  "email": "zhangsan@example.com",
  "employee_id": "E001",
  "department": "运行部"
}
```

`name|email` 必填，其他字段可空。它是未经验证的声明。

### 13.2 Profile Resource

```json
{
  "id": 8,
  "review_run_id": 42,
  "status": "ready",
  "generation_no": 1,
  "attempt_id": "uuid",
  "lease_expires_at": null,
  "provider_type": "internal_ai",
  "model_name": "internal-model",
  "prompt_version": "handover-profile-v1",
  "source_report_hash": "sha256",
  "profile": {},
  "error": null,
  "updated_at": "2026-07-14T10:00:00Z"
}
```

- `GET /api/review-runs/{run_id}/system-information-profile`：返回最新生成版本；从未创建时返回虚拟 `not_requested` Resource，不写数据库。
- `POST /api/review-runs/{run_id}/system-information-profile/generate`：首次生成或重试。新租约由当前请求同步执行并返回最终 Resource；已有有效租约时返回 202 和当前 `generating` Resource；审核未通过返回 409。

POST 请求：

```json
{
  "retry_failed_or_partial": false
}
```

最新版本为 `ready` 时重复请求直接返回原 Resource，不重新调用模型。最新版本为 `partial|failed` 时只有请求显式允许重试才创建下一 generation；generating 租约过期时，服务端原子把旧版本标记为 `failed/LEASE_EXPIRED` 并创建下一 generation。

### 13.3 Draft Resource 与命令

Draft Resource 必须一次返回主题、净化 HTML、纯文本、状态、revision、模板/档案版本、To/Cc、附件、内嵌图片、附件总量、最近测试状态、根发送链路摘要和允许动作集合。

```json
{
  "id": 12,
  "review_run_id": 42,
  "status": "active",
  "revision": 5,
  "template": {"version": "v1", "hash": "sha256"},
  "profile": {"id": 8, "generation_no": 1},
  "subject": "关于标签库交维新进展-20260714",
  "html_body": "<p>...</p>",
  "text_body": "...",
  "recipients": [],
  "attachments": [],
  "inline_images": [],
  "latest_test": {"status": "never_tested", "draft_revision": null},
  "delivery_summary": null,
  "allowed_actions": ["edit", "abandon", "formal_send"]
}
```

- `POST /api/review-runs/{run_id}/handover-email/drafts`：幂等获取或创建活动草稿。

```json
{
  "creation_mode": "ai",
  "template_version": "v1"
}
```

`creation_mode` 支持 `ai|template_only`。`ai` 要求 Profile 为 `ready|partial`；`template_only` 不要求 Profile。创建返回 201，已有活动草稿返回 200。

- `GET /api/handover-email/templates`：列出当前部署可用的不可变模板版本、哈希和默认版本。

- `GET /api/handover-email-drafts/{draft_id}`：返回完整 Draft Resource。
- `PUT /api/handover-email-drafts/{draft_id}`：保存主题和正文；后端净化 HTML、导入新图片、生成纯文本，并在全部检查成功后原子 revision + 1。

```json
{
  "expected_revision": 5,
  "subject": "...",
  "html_body": "..."
}
```

如果任一远程图片下载或安全检查失败，整个保存失败，草稿和内容对象引用均不变化。

- `POST /api/handover-email-drafts/{draft_id}/regenerate`：将当前活动草稿 supersede，并按指定档案/模板创建新活动草稿。
- `POST /api/handover-email-drafts/{draft_id}/copy`：复制当前或历史草稿。若同一审核轮次已有其他活动草稿，请求必须携带 `confirm_supersede_active=true`。
- `POST /api/handover-email-drafts/{draft_id}/abandon`：废弃活动草稿。

以上三个命令均携带 `expected_revision` 和 `confirmed=true`；存在 Pending 时返回 409。

### 13.4 收件人 API

- `PUT /api/handover-email-drafts/{draft_id}/recipients`：手工原子替换完整 To/Cc。

```json
{
  "expected_revision": 5,
  "recipients": [
    {"email": "owner@example.com", "type": "to"},
    {"email": "team@example.com", "type": "cc"}
  ]
}
```

- `GET /api/handover-email/recipient-import-template.xlsx`：下载固定两列模板。
- `POST /api/handover-email-drafts/{draft_id}/recipients/import-preview`：multipart 上传 `file` 和 `expected_revision`。有错误时返回 200 预览和全部错误，但 `can_apply=false`。
- `POST /api/handover-email-drafts/{draft_id}/recipients/import-apply`：应用预览。

```json
{
  "expected_revision": 5,
  "preview_token": "opaque-token"
}
```

成功后原子替换完整名单并返回 Draft Resource。预览过期、已应用、文件哈希或 revision 不一致返回 409。Partial 根目标已冻结后，手工替换和导入应用均返回 409。

### 13.5 附件与图片 API

- `POST /api/handover-email-drafts/{draft_id}/attachments/upload`：multipart 上传 `file` 和 `expected_revision`。
- `POST /api/handover-email-drafts/{draft_id}/attachments/review-pdf`：根据当前 ReviewRun 生成审核 PDF。
- `DELETE /api/handover-email-drafts/{draft_id}/attachments/{attachment_id}?expected_revision=N`：删除草稿引用，不删除内容对象。
- `GET /api/handover-email-drafts/{draft_id}/attachments/{attachment_id}/preview`：受控内联预览。
- `GET /api/handover-email-drafts/{draft_id}/attachments/{attachment_id}/download`：下载。
- `POST /api/handover-email-drafts/{draft_id}/inline-images/import`：显式导入单个 HTTPS 图片并返回受控草稿资源 URL；PUT 草稿也必须处理 HTML 中尚未导入的新 URL。
- `GET /api/handover-email-drafts/{draft_id}/inline-images/{image_id}`：仅供编辑和 sandbox 预览读取受控图片。

所有新增、删除和图片导入都必须比较 revision 并返回 Draft Resource。下载与预览每次重新校验路径、大小和哈希。终态草稿拒绝变更；Partial 时允许正文、附件和图片变化。

### 13.6 Delivery Resource

```json
{
  "id": 90,
  "draft_id": 12,
  "root_delivery_id": null,
  "parent_delivery_id": null,
  "type": "formal",
  "status": "partial",
  "draft_revision": 7,
  "subject": "...",
  "recipients": [],
  "attachments": [],
  "inline_images": [],
  "operator": {},
  "requested_at": "2026-07-14T10:00:00Z",
  "completed_at": "2026-07-14T10:00:04Z",
  "events": [],
  "allowed_actions": ["retry_unchanged", "resend_revised"]
}
```

详情必须从冻结快照构建，不读取当前草稿替代历史内容。

### 13.7 发送命令

- `POST /api/handover-email-drafts/{draft_id}/deliveries/test`

```json
{
  "expected_revision": 7,
  "idempotency_key": "uuid",
  "test_recipients": ["test@example.com"],
  "operator": {}
}
```

测试不使用正式 To/Cc，不要求正式确认文本，不改变草稿状态。

- `POST /api/handover-email-drafts/{draft_id}/deliveries/formal`

```json
{
  "expected_revision": 7,
  "idempotency_key": "uuid",
  "operator": {},
  "confirmed": true,
  "confirmation_text": "我已检查邮件正文、收件人、抄送人和附件，并确认发送该邮件。"
}
```

- `POST /api/handover-email-deliveries/{delivery_id}/retry`：使用父批次失败地址与根链路当前尚未成功地址的交集，并发送父批次冻结快照。请求包含新幂等键、操作人、确认布尔值和固定确认文本，不携带 draft revision。
- `POST /api/handover-email-deliveries/{delivery_id}/resend-revised`：只允许 Partial 根链路；请求包含当前 `expected_revision`、新幂等键、操作人和确认。目标由服务端计算为根链路当前尚未成功地址，客户端不能提交。
- `POST /api/handover-email-deliveries/{delivery_id}/resolve-pending`：只允许 Pending。

```json
{
  "resolution": "sent",
  "reason": "已核对 SMTP 网关日志",
  "external_reference": "INC-20260714-001",
  "operator": {},
  "confirmed": true,
  "confirmation_text": "我已核对外部邮件记录，并确认本次发送处理结论。"
}
```

`resolution` 只支持 `sent|failed`。人工对账不调用 SMTP。

对账成功响应前，服务端必须原子更新 Delivery 状态、该批次仍 pending 的逐地址结果并追加事件。

### 13.8 查询 API

- `GET /api/handover-email-drafts/{draft_id}/deliveries`：按请求时间倒序返回批次摘要。
- `GET /api/handover-email-deliveries/{delivery_id}`：返回完整冻结详情、逐地址结果、版本分歧和事件。

发送命令同步等待 SMTP 返回。新批次正常完成返回 200；幂等重复返回 200 和原批次；进程中断留下 Pending，由后续查询和人工对账处理。

## 14. 配置规范

| 环境变量 | 默认值 | 要求 |
|---|---|---|
| `HANDOVER_DELIVERY_ENABLED` | `false` | 关闭时测试、正式、重试、补发和对账均不可用 |
| `HANDOVER_ALLOWED_CLIENT_CIDRS` | 空 | 启用发送时必须显式配置；由应用或可信代理边界执行 |
| `HANDOVER_TRUSTED_PROXY_CIDRS` | 空 | 只有这些代理来源可以提供客户端 IP 请求头 |
| `HANDOVER_ALLOWED_ORIGINS` | 空 | 启用发送时必须配置精确前端 Origin，不允许 `*` |
| `HANDOVER_ALLOW_NON_BROWSER_CLIENTS` | `false` | false 时写操作要求合法 Origin 和自定义请求头 |
| `HANDOVER_AI_DIRECT_PREFILL_ENABLED` | `true` | 只影响新生成草稿 |
| `HANDOVER_PROFILE_AI_BASE_URL` | 空 | 空时确定性归并；不得回退现有外部 AI |
| `HANDOVER_PROFILE_AI_MODEL` | 空 | 内部档案模型名称 |
| `HANDOVER_PROFILE_AI_API_KEY` | 空 | 仅环境读取，不记录 |
| `HANDOVER_PROFILE_AI_ALLOWED_CIDRS` | 空 | 配置内部模型时必须提供；每次解析和连接必须命中 |
| `HANDOVER_PROFILE_AI_TIMEOUT` | `600` | 单次内部模型超时秒数 |
| `HANDOVER_PROFILE_LEASE_SECONDS` | `900` | 必须大于模型超时并覆盖结果提交 |
| `HANDOVER_DEFAULT_TEMPLATE_VERSION` | `v1` | 启动时验证版本和内容哈希 |
| `HANDOVER_ATTACHMENT_DIR` | `data/handover_attachments` | 受控内容寻址根目录 |
| `HANDOVER_MAX_SINGLE_CONTENT_BYTES` | `15728640` | 单普通附件或图片 15 MB |
| `HANDOVER_MAX_TOTAL_CONTENT_BYTES` | `20971520` | 普通附件与 CID 图片合计 20 MB |
| `HANDOVER_MAX_HTML_BYTES` | `2097152` | 净化后 HTML 2 MB |
| `HANDOVER_RECIPIENT_IMPORT_MAX_BYTES` | `5242880` | XLSX 5 MB；不等同收件人数限制 |
| `HANDOVER_RECIPIENT_PREVIEW_TTL_SECONDS` | `900` | 预览令牌 15 分钟 |
| `HANDOVER_REMOTE_IMAGE_ALLOWED_HOSTS` | 空 | 空时禁用 URL 图片导入；精确主机或明确子域规则 |
| `HANDOVER_REMOTE_IMAGE_PRIVATE_HOSTS` | 空 | 允许解析到私网的具体图片主机，不支持网段全放行 |
| `HANDOVER_REMOTE_IMAGE_MAX_REDIRECTS` | `3` | 每跳重新执行 SSRF 检查 |
| `HANDOVER_REMOTE_IMAGE_CONNECT_TIMEOUT` | `5` | 秒 |
| `HANDOVER_REMOTE_IMAGE_READ_TIMEOUT` | `15` | 秒 |
| `HANDOVER_REPLY_TO` | 空 | 启用发送时必填，页面只读 |

SMTP 继续使用现有 `SMTP_HOST|SMTP_PORT|SMTP_USERNAME|SMTP_PASSWORD|SMTP_FROM|SMTP_USE_SSL|SMTP_TIMEOUT`，新增固定 `HANDOVER_REPLY_TO`。确认交维发送不受现有 `NOTIFICATION_ENABLED` 控制，必须使用独立开关。

配置内部档案模型时，Base URL 每次 DNS 解析和实际连接地址都必须命中 `HANDOVER_PROFILE_AI_ALLOWED_CIDRS`，并应由出站防火墙再次限制。校验失败时按内部模型不可用执行确定性归并，不得尝试其他 AI 端点。

启动时如果 `HANDOVER_DELIVERY_ENABLED=true`，应用必须校验 SMTP、From、Reply-To、允许 Origin、网络访问边界、模板版本和存储目录。任一强制配置无效时，应用可以继续提供审核功能，但所有确认交维发送端点返回 503，并在健康状态中报告 `handover_delivery=misconfigured`。

## 15. 前端交互规范

### 15.1 组件边界

前端不得继续把全部状态堆入 `App.vue`。新增主组件和职责：

```text
HandoverEmailWorkspace.vue       # 资源加载、允许动作、revision 与页面编排
HandoverProfileStatus.vue        # not_requested/generating/ready/partial/failed
HandoverRichEditor.vue           # Tiptap 与 CodeMirror 6 双模式
HandoverAiSources.vue            # 仅展示初稿来源
HandoverRecipientEditor.vue      # 手工完整名单
HandoverRecipientImporter.vue    # 模板、预览、差异、错误、替换
HandoverAttachmentPanel.vue      # 上传、审核 PDF、扫描状态、预览下载
HandoverDeliveryPanel.vue        # 测试、正式确认、Pending 对账
HandoverDeliveryHistory.vue      # 快照、逐地址结果和版本分歧
```

子组件通过 props/emits 和 API Resource 工作，不直接读取 `App.vue` 内部 ref。所有按钮可用性以服务端 `allowed_actions` 为准，前端状态判断只用于即时体验。

### 15.2 页面流程

1. 用户选择 passed 审核轮次并打开“确认交维邮件”。
2. 页面读取 Profile；`not_requested` 时显式开始生成，显示当前 attempt 状态。
3. Profile ready/partial 后创建 AI 草稿，或用户选择跳过 AI 创建模板草稿。
4. 加载唯一活动 Draft Resource。
5. 用户编辑正文、To/Cc、附件和图片；页面显示 revision 与保存状态。
6. 用户可以测试发送，也可以直接进入正式确认。
7. 正式确认必须展示当前 revision 的冻结预览，而不是编辑器未保存状态。
8. 发送后展示 Delivery Resource；Partial 提供原样重试和修订补发，Pending 只提供对账。
9. 草稿 sent 后编辑控件只读；新邮件通过复制创建新活动草稿。

### 15.3 编辑与保存

- 自动保存防抖建议 1 秒；切换标签、审核轮次或离开页面前必须处理未保存内容。
- 自动保存和手动保存共用同一串行请求队列；前一个保存未完成时不得并发发送旧 revision。
- 收到 409 后停止自动保存，保留本地内容，展示服务端 revision，并提供“重新加载”和“复制本地 HTML”恢复路径。
- Tiptap 与 CodeMirror 切换前先在本地完成语法检查；服务端净化结果是最终权威。
- 服务端删除危险 HTML 时返回净化摘要，页面必须展示；用户再次保存即表示接受净化结果。
- 原始远程图片 URL 在成功导入前只存在本地编辑状态，禁止在 sandbox 预览中直接加载。
- AI 来源侧栏标明“仅对应初始草稿”，正文修改后不追踪字段映射。

### 15.4 导入和附件

- XLSX 预览必须同时展示最终 To/Cc、删除、新增、类型变化和全部错误。
- `can_apply=false` 时不得显示可用的确认替换按钮。
- 替换确认文案必须说明“Excel 将替换当前全部收件人和抄送人”。
- 附件列表显示来源、大小、哈希摘要和 `scanned|unscanned`；`unscanned` 不要求额外勾选。
- 普通附件与内嵌图片共同显示总量进度；超过上限前端预警，后端仍独立阻断。

### 15.5 正式确认和历史

- 打开确认页前必须先完成当前保存；确认弹窗绑定 revision 和新幂等键。
- 草稿任何内容变化必须关闭旧确认弹窗并废弃其客户端幂等键。
- 发送请求进行中禁用重复提交；网络重试复用同一幂等键。
- 确认页完整展示本文 10.4 的信息，并明确内容正确性由发送人负责。
- Partial 修订补发必须突出版本分歧；用户不能自行选择 envelope 目标。
- 历史详情只读取 Delivery Resource，不从当前草稿拼接。

## 16. 部署、事务和可观测性

### 16.1 浏览器与网络边界

现有全开放 CORS 不得用于确认交维写操作。启用发送前必须把 CORS 限制到 `HANDOVER_ALLOWED_ORIGINS`，并要求浏览器写请求携带自定义头 `X-Handover-Request: 1`，使跨站请求必须通过预检。

当 `HANDOVER_ALLOW_NON_BROWSER_CLIENTS=false` 时，创建/修改草稿、附件、收件人和全部发送命令必须拒绝缺少 Origin、自定义头或 Origin 不匹配的请求。服务端不得信任客户端提交的 IP 或代理头。

### 16.2 事务边界

- 不得在 SQLite 写事务中执行 AI、SMTP、远程图片下载或文件解析。
- Profile 先短事务获取租约，事务外调用模型，再用 attempt ID 短事务提交结果。
- 图片和附件先写受控临时文件并完成校验，再原子移动内容对象并提交引用。
- Delivery 必须先事务提交 Pending 快照，事务外调用 SMTP，再用新事务写逐地址结果和终态。
- 文件已创建但数据库提交失败时，只能清理本次新临时文件；已存在的永久内容对象不得删除。
- SQLite 必须启用外键、busy timeout，并评估 WAL 模式以降低读写阻塞。

### 16.3 日志与指标

结构化日志至少包含：事件名、run/draft/delivery ID、revision、attempt ID、幂等键哈希前缀、状态转换、耗时和错误代码。不得记录正文、完整收件人列表、附件正文、AI 提示/响应或凭据。

指标至少包含：

- Profile 各状态数量、生成耗时、租约过期和确定性降级次数。
- Draft 创建、revision 冲突、净化/秘密阻断和图片导入失败次数。
- Delivery test/formal/retry/resend 的 sent/partial/failed/pending 数量和耗时。
- Pending 最老年龄、人工对账次数和结果。
- SMTP 逐地址拒绝数。
- 数据库大小、内容对象总字节、剩余磁盘和增长趋势。

### 16.4 运维检查

- 健康接口分别报告审核服务、确认交维配置、内部档案模型和存储状态；不得通过发送测试邮件做健康检查。
- Pending 必须出现在工作台显著位置，并提供 SMTP 日志/工单引用输入。
- 备份必须同时覆盖 SQLite 和内容对象目录；恢复演练必须验证快照引用的文件哈希。
- 部署清单必须确认：非公开网络、IP/CIDR 边界、Origin 限制、数据目录 ACL、发送开关、固定 From/Reply-To 和容量告警。

## 17. 测试与验收

### 17.1 后端

1. 未通过审核不能创建或发送邮件。
2. 信息档案只在首次进入邮件功能时生成，生成租约、并发单飞、过期恢复、归并、冲突、证据和复审版本关系正确。
3. 只有满足 ADR-005 全部条件的值直接预填，其他值均生成待确认标记。
4. 关闭 AI 直接预填开关后，新草稿中的全部 AI 值都生成待确认标记，已有草稿不被覆盖。
5. 模板版本和内容哈希不可变，模板只生成一次且不覆盖人工修改。
6. 待确认标记不阻断发送，系统不校验正文章节、事实或与 AI 档案的一致性。
7. HTML 净化、危险 URL、图片域名白名单、SSRF 防护和 CID 改写行为正确。
8. 账户秘密在进入 AI 前被移除，且不会出现在日志、结构化档案、正文或已扫描附件中；不透明附件例外按 ADR-003 展示和记录。
9. XLSX 正常导入、非法类型、重复邮箱、任一错误阻断整次替换及技术资源限制行为正确。
10. 应用不按收件人数拒绝或拆分，SMTP 人数限制按实际失败或部分失败记录。
11. MIME 邮件头包含完整 To/Cc，正式确认页明确提示名单对所有收件人可见。
12. 内部和外部有效邮箱使用相同校验，不存在域名白名单或外部域名额外警告。
13. 附件大小、哈希、路径越界、审核 PDF 和 `scanned|blocked|unscanned` 状态行为正确。
14. 活动草稿唯一性、并发创建、乐观锁、重新生成、废弃、复制和发送后锁定正确。
15. 测试发送不锁定草稿。
16. 从未测试、旧修订测试或当前修订测试失败都不阻断正式发送，确认页正确显示状态。
17. 正式发送成功、失败、部分失败和 pending 状态正确。
18. Pending 只能通过一次人工对账转为 sent 或 failed，原快照保持不变。
19. 相同幂等键不重复调用 SMTP。
20. 原样重试和修订补发都不重复投递成功地址，且分别使用旧快照与新修订快照。
21. 发送历史可按邮箱还原其实际收到的内容版本。
22. 历史快照可以完整还原。
23. 不存在自动发送确认交维邮件的调用路径。
24. 发送功能默认关闭，关闭时测试和正式发送均被拒绝。
25. 非部署网络 IP/CIDR 白名单来源被边界拒绝，且不创建发送快照。
26. 历史数据库记录、附件和 CID 图片不被自动清理，容量监控指标可用。
27. 草稿请求不能覆盖 From 或 Reply-To，发送快照保存部署配置的实际值。
28. 系统级归并只调用内部档案模型；未配置或失败时确定性降级且不调用外部模型。
29. 数据目录不被静态文件服务暴露，部署检查可以确认数据库、附件、配置和备份目录使用最小权限 ACL。
30. 根目标集合不可在部分发送链路中修改；所有根目标跨版本至少成功一次且无 Pending 时草稿自动 sent 并锁定。

### 17.2 前端

1. 审核通过时标签启用，其他状态禁用。
2. Tiptap 与 CodeMirror 6 双模式切换、校验和内容同步正确。
3. Word/网页粘贴清理正确。
4. 待确认标记可定位。
5. 自动保存、手动保存和版本冲突提示正确。
6. XLSX 模板下载、预览、错误提示和确认导入正确。
7. 人工附件和审核 PDF 操作正确。
8. 测试发送、正式二次确认、内嵌图片来源提示和防双击正确。
9. 发送后锁定、复制新草稿和发送历史正确。
10. 生产构建通过，桌面及移动端无内容重叠。

### 17.3 安全与运维验收

1. 跨站 Origin、缺少自定义头和伪造代理 IP 的请求被拒绝。
2. 日志扫描确认不包含正文、秘密、完整 AI 内容或 SMTP 凭据。
3. SSRF 测试覆盖 DNS 重绑定、私网/loopback、重定向越界、超时、超限和 MIME 欺骗。
4. ZIP/附件路径越界、危险双扩展名、内容篡改和不透明附件状态正确。
5. 进程在 Profile、图片下载、Pending 提交后和 SMTP 返回前中断时均可恢复到规范状态。
6. SQLite 并发创建活动草稿、并发保存、并发发送和重复对账不破坏唯一约束。
7. 数据库与内容目录联合备份恢复后，历史快照哈希验证通过。
8. 发送关闭或配置错误时审核功能仍可使用，交维发送端点统一返回 503。

## 18. 实施阶段

### 阶段 1：系统级 AI 信息档案

完成现有逐项 AI 前的账户秘密排除、不可变档案版本契约、生成租约、现有结果适配、确定性/内部模型归并、持久化、Profile API、复审版本关系和测试。该阶段不得改变现有审核评分语义。

### 阶段 2：模板、草稿与编辑器

完成新增数据库基础表、`v1` 代码模板、活动草稿唯一性、Draft API、Tiptap、CodeMirror 6、HTML/秘密检查、受控图片下载、CID 内嵌和 AI 来源查看。该阶段可保存草稿，但不得接入真实 SMTP。

### 阶段 3：收件人和精简附件

完成 XLSX 模板、预览令牌、全量替换、手工 To/Cc、内容对象、人工附件、审核 PDF、扫描状态、预览下载和存储完整性测试。

### 阶段 4：发送与审计

完成 Origin/网络边界、配置启动校验、测试发送、正式确认、不可变快照、逐收件人结果、幂等、原样重试、修订补发、Pending 对账、跨版本完成、永久保留、指标和运维验收。

每个阶段独立形成实施计划和验收结果，避免将 AI 改造、编辑器、附件和 SMTP 风险集中到一次发布。

## 19. ADR 追踪矩阵

| 决策组 | ADR | 规范章节 | 核心验收 |
|---|---|---|---|
| 无认证与部署边界 | 001 | 1、10.1、10.2、14、16.1 | 发送开关、CIDR、Origin、操作人声明 |
| 账户秘密与不透明附件 | 002、003 | 3.6、7.4、9、11.4 | AI 前脱敏、已扫描阻断、unscanned 例外 |
| 受控 CID 图片 | 004 | 7.4、11.4、13.5、16.2 | SSRF、内容冻结、CID、哈希 |
| AI 直接预填风险 | 005、008、009 | 6、7.5、10.4 | high 条件、无质量门槛、无语义阻断 |
| 发送未知状态 | 006 | 10.8、10.9、13.7 | Pending 一次性人工对账 |
| Partial 与跨版本完成 | 007、022 | 10.7、10.10、11.7 | 原样重试、修订补发、根目标账本 |
| 活动草稿唯一性 | 010 | 7.2、10.9、11.2 | 并发创建与终态不可逆 |
| 收件人导入 | 011 | 8、11.5、13.4 | 全错阻断、预览绑定、原子替换 |
| 人数和可见性 | 012、013 | 8、10.4 | 不限制/不拆分、完整 To/Cc 头 |
| 代码模板 | 014 | 6、11.2、13.3 | 版本/哈希不可变、无管理编辑 |
| 延迟档案生成 | 015 | 5.1、10.9、13.2 | 首次触发、租约、过期恢复 |
| 不限收件人域名 | 016 | 8、12 | 内外域名同样处理 |
| 永久明文存储 | 017、021 | 11.8、11.9、16.4 | 无清理、ACL、备份与容量监控 |
| 固定发件身份 | 018 | 10.1、13.7、14 | API 不接受覆盖、快照冻结实际值 |
| 测试发送可选 | 019 | 10.3、15.5 | 当前修订测试状态只提示 |
| 内部档案模型 | 020 | 5.4、14 | 无外部回退、确定性降级 |

## 20. Definition of Done

只有同时满足以下条件，整个确认交维邮件功能才可称为完成：

1. 四个阶段的后端、前端、安全与运维验收全部通过，不能只以页面可发送邮件作为完成标准。
2. 新表、索引、外键和活动草稿唯一约束可在现有 SQLite 数据库上增量创建，并有空库与已有数据两种验证。
3. 所有写接口实现统一错误结构、revision、幂等和敏感错误净化。
4. Profile、Draft、Delivery 状态转换均有非法转换和并发竞争测试。
5. SMTP、内部模型、图片下载和文件解析全部使用可替换测试桩，自动化测试不向真实外部系统发送数据。
6. 前端生产构建通过，并在桌面和移动视口验证编辑器、宽责任表、导入差异、确认弹窗和历史详情无重叠。
7. 搜索代码确认只有 test、formal、retry、resend 四类显式发送命令可以调用确认交维 SMTP 服务；审核完成路径不能发送。
8. 启用发送前完成部署清单：受控网络、CIDR、Origin、固定 From/Reply-To、SMTP、存储 ACL、默认模板、容量告警和备份恢复。
9. README 或运维文档记录所有新增环境变量、默认关闭行为、Pending 对账和恢复流程。
10. 主 spec、领域模型、术语表、风险登记和 ADR 与最终实现保持一致；任何偏离必须先形成新 ADR。
