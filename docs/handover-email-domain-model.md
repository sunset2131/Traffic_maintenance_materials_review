# 确认交维邮件领域模型

本文把确认交维邮件设计中的实体、聚合、状态和不变量集中描述。具体取舍由 `docs/architecture/decisions/ADR-*.md` 记录，主设计位于 `docs/superpowers/specs/2026-07-14-handover-email-rich-editor-ai-profile-design.md`。

## 1. 聚合与所有权

### ReviewRun

现有审核轮次。只有 `status=passed` 的 ReviewRun 可以生成系统级信息档案和确认交维草稿。

### SystemInformationProfile

按 ReviewRun 和 generation_no 形成不可变版本历史的系统级 AI 信息档案，保存归并值、候选、来源、证据、模型与提示版本。草稿引用具体 profile ID，档案失败不改变 ReviewRun 状态。

### HandoverDraft

确认交维编辑聚合根，拥有：

- 主题和 HTML 正文。
- 草稿修订号。
- To/Cc 收件人。
- 人工附件和审核 PDF 引用。
- 受控内嵌图片引用。
- 模板、档案和来源草稿关系。

同一 ReviewRun 最多一份活动草稿。正文生成后不执行业务语义完整性校验。

### HandoverDelivery

不可变发送聚合根，拥有：

- 测试、正式、原样重试或修订补发类型。
- 冻结主题、HTML、纯文本、From 和 Reply-To。
- 冻结 To/Cc、envelope recipients、附件和内嵌图片。
- 操作人声明、请求来源和二次确认。
- 逐收件人 SMTP 结果。
- 追加式人工对账事件。

SMTP 调用前必须先提交 `pending` Delivery。

### TemplateCatalog

随代码发布的不可变模板集合。每个模板版本 ID 对应固定内容哈希，不属于数据库可编辑聚合。

## 2. 信息档案状态

```text
not_requested
  -> generating
       -> ready
       -> partial
       -> failed

generating --租约过期后重试--> 旧 generation failed + 新 generation generating
failed     --显式重试-------> 新 generation: generating
partial    --显式重试-------> 新 generation: generating
```

不变量：

- 同一 ReviewRun 同时最多一个有效生成租约。
- 已完成 generation 不可修改，重试创建新版本。
- 过期恢复原子结束旧 generation 并创建新 generation；迟到响应不得覆盖。
- 未配置内部档案模型时执行确定性归并，不回退外部模型。
- 账户秘密在任何 AI 调用或持久化之前移除。
- 档案状态不改变审核状态。

## 3. 草稿状态

```text
active
  -> superseded
  -> abandoned
  -> sent
```

不变量：

- 同一 ReviewRun 同时最多一个 `active` 草稿。
- `superseded`、`abandoned` 和 `sent` 不可重新变为 `active`。
- 重新生成或复制会创建新草稿，不覆盖旧草稿。
- 存在未对账 Pending 时，禁止重新生成、废弃、复制或新正式发送。
- 第一次正式发送部分成功后，根目标地址集合冻结；正文和附件仍可修订，收件人不可增删。
- 根目标地址全部至少成功一次且不存在 Pending 时，草稿转为 `sent`。

所有主题、正文、附件、内嵌图片或允许阶段内的收件人变化都增加草稿修订号。保存使用 `expected_revision`。

## 4. 发送批次状态

```text
pending
  -> sent
  -> partial
  -> failed

pending --人工对账--> sent
pending --人工对账--> failed
```

状态只向前变化，不允许回退。人工对账追加事件，不修改原快照。

### 发送类型

- `test`：只发测试地址，不建立根目标集合，不锁定草稿。
- `formal`：使用当前完整 To/Cc，创建根目标地址集合。
- `retry_unchanged`：只向父批次失败地址发送父快照内容。
- `resend_revised`：只向根目标集合中的失败地址发送草稿新修订。

### 完成规则

- Formal 全部成功：草稿立即 `sent`。
- Formal 全部失败：草稿保持 `active`，允许修改名单和内容后新建 Formal，或原样重试。
- Formal 部分成功：草稿保持 `active`，根目标地址冻结。
- 部分链路后续跨版本全部成功且无 Pending：草稿 `sent`。
- Pending 未对账：禁止重试、修订补发和新 Formal。

## 5. 收件人导入

XLSX 导入是两阶段命令：

```text
上传
-> 解析与完整校验
-> 生成绑定文件哈希、草稿和修订号的预览令牌
-> 展示删除、新增和类型变化
-> 使用 expected_revision 原子替换完整 To/Cc
```

任一数据行错误都会阻断应用。导入不合并旧地址，不限制邮箱域名和人数。完整 To/Cc 对所有收件人可见。

## 6. 附件和内嵌图片

附件扫描结果：

- `scanned`：文本可解析且未命中账户秘密。
- `blocked`：命中秘密或安全规则，不进入草稿。
- `unscanned`：无法可靠检查，受控内网模式允许发送。

远程图片 URL 必须经白名单和 SSRF 检查下载到内容寻址存储。草稿引用受控资源，发送快照引用冻结字节，MIME 正文使用 CID。

附件和内嵌图片共同计入邮件内容总量限制，并永久保留。

## 7. 正式发送不变量

正式发送前必须满足：

- ReviewRun 仍为 `passed`。
- 草稿状态和修订号有效。
- 发送功能开关启用，请求来自部署允许边界。
- 主题和正文非空。
- HTML、账户秘密和内嵌图片检查通过。
- 至少一个 To，邮箱语法有效。
- 附件路径、大小、哈希和扫描状态有效。
- 固定 From、Reply-To 和 SMTP 配置有效。
- 幂等键尚未用于其他请求，或返回已有批次。
- 操作人完成二次确认。

系统不检查正文业务事实、章节、待确认标记或与 AI 档案的一致性。测试发送不是正式发送前置条件。

## 8. 保留和信任边界

- 操作人是未经验证的声明，不是可信身份。
- 收件人域名不受限制。
- 不透明附件可能含有系统无法发现的账户秘密。
- 数据永久保留且可以明文存储，只依赖操作系统访问控制。
- 邮件模板随代码发布，页面不能修改全局模板。
