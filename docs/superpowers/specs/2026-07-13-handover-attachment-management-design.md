# 确认交维邮件 Step 7：附件管理设计

> 状态：本轮实施范围已由 `2026-07-14-handover-email-rich-editor-ai-profile-design.md` 缩减为人工上传和审核 PDF。本文其余能力保留为后续扩展参考。

## 1. 目标与范围

为确认交维邮件草稿提供受控附件管理，支持负责人从以下来源添加附件：

1. 当前审核记录的 PDF 报告。
2. 当前审核记录原始上传 ZIP 中的指定文件。
3. 系统生成的联系人信息表。
4. 系统生成的团队信息表。
5. 负责人额外上传的文件。

本 Step 提供附件来源列表、添加、删除、清单、内联预览和下载能力，并落实大小、扩展名和实际路径安全校验。正式发送、测试发送、二次确认和前端草稿编辑器不在本 Step 范围内。

## 2. 已确认限制

- 单个附件最大 20 MB。
- 单个草稿的附件总大小最大 50 MB。
- 允许扩展名：`.pdf`、`.doc`、`.docx`、`.xls`、`.xlsx`、`.csv`、`.txt`、`.zip`、`.png`、`.jpg`、`.jpeg`。
- 拒绝可执行文件、脚本和危险双扩展名。
- 客户端不得提交或控制服务器实际存储路径。
- 附件内容必须位于项目配置的受控附件根目录中。

## 3. 存储方案

附件使用文件系统中的内容寻址仓库，数据库保存元数据和草稿引用，不把二进制内容存入 SQLite。

默认根目录：

```text
data/handover_attachments/
```

存储键格式：

```text
sha256/{哈希前两位}/{完整 SHA-256}{规范扩展名}
```

`handover_email_attachments.source_path` 只保存相对于附件根目录的存储键。下载或预览时，服务端重新解析路径并确认最终路径仍位于附件根目录内。符号链接、绝对路径、包含 `..` 的路径和越界路径均被拒绝。

文件按内容哈希不可变。删除草稿附件时只删除数据库引用，不立即删除仓库文件，从而避免已经创建的发送快照失去附件内容。物理垃圾回收不在本 Step 范围内。

## 4. 原始上传材料关联

现有上传文件只按时间戳保存，未与 `ReviewRun` 建立可靠路径关联。本 Step 对新审核统一增加规范化源包副本：

```text
uploads/review-runs/{run_id}/source.zip
```

源包路径完全由服务器根据整数 `run_id` 生成，不接受客户端路径。新系统完整审核、已有系统完整审核和复审成功保存后，均把当次 ZIP 保存到该位置。

历史审核如果不存在规范化源包，不根据相似文件名或时间戳猜测旧 ZIP。此时来源列表明确返回原始材料不可用，但审核 PDF、生成信息表和人工上传仍可使用。

## 5. 来源处理

### 5.1 审核 PDF

读取草稿关联的 `ReviewRun`，调用现有 `build_review_pdf(run, merged_report)` 生成字节，建议文件名为：

```text
review-run-{run_id}-report.pdf
```

### 5.2 原始上传材料

来源列表直接读取规范化 ZIP 的成员清单，不依赖审核管道留下的临时解压目录。ZIP 成员必须通过以下检查：

- 不是目录。
- 不是符号链接。
- 路径不是绝对路径或盘符路径。
- 规范化后不包含 `..`，且不能逃逸虚拟 ZIP 根目录。
- 文件名和扩展名符合附件白名单。
- ZIP 声明大小及实际读取大小均不超过 20 MB。

添加时只读取用户选中的成员，并在最多 20 MB 后停止读取。不能使用 `extract()` 或把成员路径直接拼接到本地目录。

### 5.3 联系人信息表

使用 `openpyxl` 根据当前系统的 `system_contacts` 生成 XLSX，包含姓名、邮箱、角色、电话和启用状态。文件名：

```text
{系统名称}-联系人信息表.xlsx
```

### 5.4 团队信息表

使用 `openpyxl` 根据草稿结构化字段中的运维、开发、运营、数据库和主机 OS 信息生成 XLSX。文件名：

```text
{系统名称}-团队信息表.xlsx
```

缺失值显示“待填写”，不从 AI 候选中绕过现有确认状态生成额外数据。

### 5.5 人工上传

通过 multipart 接收文件。服务端只使用经过校验的展示文件名，不信任客户端 MIME 类型或路径。实际 MIME 类型根据规范扩展名确定，实际字节长度用于大小校验。

## 6. 文件名与类型校验

展示文件名必须满足：

- 非空且不包含 NUL、`/` 或 `\`。
- 不是 `.` 或 `..`。
- 最终扩展名位于允许列表。
- 文件名任一扩展段不得命中危险集合，例如 `.exe`、`.com`、`.bat`、`.cmd`、`.ps1`、`.js`、`.vbs`、`.sh`、`.msi`、`.dll`、`.scr`、`.jar`、`.html`、`.svg`。

同一草稿内展示文件名大小写不敏感重复时返回冲突，不自动覆盖已有附件。来源添加请求允许提供可选的安全展示文件名，用于解决原始 ZIP 中同名文件冲突。

## 7. 服务边界

新增独立的 `handover_attachment_service.py`，负责：

- 校验文件名、扩展名、单文件大小和草稿总大小。
- 列出可用附件来源。
- 生成 PDF、联系人表和团队表。
- 安全读取 ZIP 成员。
- 将内容写入内容寻址仓库。
- 创建和删除附件数据库引用。
- 读取并校验附件内容用于预览或下载。
- 增加草稿 `revision` 并执行乐观锁检查。

现有 `handover_email_store.py` 不再允许公共草稿创建或更新请求直接写入 `attachments` 元数据。所有附件必须通过专用附件服务创建，避免伪造 `source_path` 绕过安全校验。

## 8. API

### 8.1 列出来源

```text
GET /api/handover-email-drafts/{draft_id}/attachments/sources
```

返回审核 PDF、原始 ZIP 状态及成员、联系人表和团队表等可选来源。

### 8.2 从来源添加

```text
POST /api/handover-email-drafts/{draft_id}/attachments/from-source
```

请求示例：

```json
{
  "source_type": "original_upload",
  "source_key": "工程管理/变更方案.pdf",
  "filename": "变更方案.pdf",
  "expected_revision": 3
}
```

`source_type` 支持 `review_pdf`、`original_upload`、`generated_contacts` 和 `generated_team`。

### 8.3 人工上传

```text
POST /api/handover-email-drafts/{draft_id}/attachments/upload
Content-Type: multipart/form-data
file=<binary>
expected_revision=3
```

### 8.4 删除

```text
DELETE /api/handover-email-drafts/{draft_id}/attachments/{attachment_id}?expected_revision=3
```

只删除当前草稿对附件的引用，不删除内容仓库中的不可变文件。

### 8.5 预览与下载

```text
GET /api/handover-email-drafts/{draft_id}/attachments/{attachment_id}/preview
GET /api/handover-email-drafts/{draft_id}/attachments/{attachment_id}/download
```

预览使用 `Content-Disposition: inline`，下载使用 `attachment`。浏览器不能原生预览的 Office 或 ZIP 文件仍会由浏览器下载，服务端不做格式转换。

## 9. 响应与草稿状态

草稿详情和预览响应增加：

```json
{
  "attachments": [],
  "attachment_summary": {
    "count": 0,
    "total_size_bytes": 0,
    "max_total_size_bytes": 52428800
  }
}
```

添加或删除附件时必须提供 `expected_revision`。版本不一致返回 409；成功后草稿 `revision` 加一并回到 `draft` 状态。响应返回更新后的完整草稿及附件清单，供后续前端发送确认页直接展示。

## 10. 错误行为

- 草稿或附件不存在：404。
- 版本冲突、同名附件：409。
- 非法文件名、扩展名、路径、ZIP 成员、超限文件或总量超限：400。
- 受控文件缺失、大小或 SHA-256 与数据库不一致：409，禁止预览、下载和后续发送。
- PDF 或 XLSX 生成失败：500，并且不创建附件数据库记录。

文件先写入临时文件，校验并计算哈希后原子移动到内容寻址路径。数据库提交失败时清理本次临时文件；已经存在的相同哈希文件可以复用。

## 11. ZIP 解压安全整改

当前审核管道的 `archive_handler.extract_and_filter()` 将 ZIP 成员名称直接拼接到临时目录。本 Step 同时为该入口增加与附件原始材料一致的路径穿越和符号链接检查，确保恶意 ZIP 在审核阶段也不能写出临时根目录。

## 12. 测试与验收映射

自动化测试覆盖：

1. 审核 PDF、联系人表、团队表和原始 ZIP 成员可以添加。
2. 人工附件可以上传。
3. 草稿详情返回附件清单和总大小。
4. 附件可以删除、内联预览和下载。
5. 旧 `expected_revision` 被拒绝。
6. 单文件超过 20 MB 被拒绝。
7. 草稿总大小超过 50 MB 被拒绝。
8. 非白名单扩展名和危险双扩展名被拒绝。
9. ZIP 中的 `../`、绝对路径、盘符路径和符号链接被拒绝。
10. 伪造或越界的数据库 `source_path` 被拒绝。
11. 文件内容被篡改后，大小或 SHA-256 校验失败。
12. 现有审核 ZIP 解压器不再允许目录穿越。
13. 未关联规范化源包的历史审核明确返回原始材料不可用。

验收命令继续使用项目现有 unittest 方式：

```powershell
cd backend
python -m unittest discover -s tests -v
```

## 13. 后续衔接

Step 8 前端草稿编辑器消费本 Step 的来源、添加、删除、预览和下载 API，并在发送确认区域展示 `attachment_summary` 和完整附件名单。

Step 9 正式发送前必须重新调用附件内容校验，确认每个附件仍存在于受控根目录且大小和 SHA-256 未变化，再读取字节构造邮件发送快照。
