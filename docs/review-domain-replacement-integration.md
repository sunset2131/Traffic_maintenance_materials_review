# 重新完整审核：更新、新增域材料与切换域接口

日期：2026-10-26。仅后端变更；本次没有修改前端。

## 1. 操作区别和生效时机

系统身份始终使用 `system_id`。材料域使用 `B`、`M`、`S`、`S-OS`；B/M 共用模板，但登记域由上传选择决定，不能从目录结构区分 B 和 M。S-OS 的业务域为 S，类型为 OS 纳管。

| `material_domain_action` | 适用情况 | 基准参数 | 结果 |
| --- | --- | --- | --- |
| `update_domain` | 目标域已经存在 | 该目标域最新 `base_run_id` | 追加完整审核，保留该域历史 |
| `add_domain` | 目标域尚不存在 | 不传 `base_run_id` | 增加一个域，保留其他域 |
| `switch_domain` | 源域存在，目标域尚不存在 | `source_review_domain`、源域最新 `source_base_run_id`；不传 `base_run_id` | 目标审核保存后，删除指定源域的记录 |

三个新增参数只能在 `task_type=existing_full` 使用。切换不是系统改名，也不是修改已有轮次的域字段。

**切换在审核任务保存成功时生效，不要求审核结论通过。**

- 上传、ZIP 校验、目录校验、审核执行、清单准备或保存异常：任务失败，原域保留。
- `task.status=succeeded` 且 `domain_switch_applied=true`：切换已生效，即使 `review_status=failed`。
- 资产概述、索引、台账同步或邮件等后续任务失败：不撤销已经保存的切换。
- 源域正在发送邮件或有待对账的交维邮件：切换失败并保留原域，处理后需重新提交。

例如系统原有 M 域和 S 域材料，系统最新全局轮次为第 5 轮；切换 M → B 后，新 B 域是系统全局第 6 轮、B 域第 1 轮；删除 M 域历史，S 域不变。全局编号不重排。

## 2. 前端获取基准

先调用：

```http
GET /api/systems
GET /api/systems/12/runs?review_domain=all
```

系统资源中的 `review_domains` 为当前域集合，`latest_runs_by_domain` 为各域最新轮次 ID。例如：

```json
{
  "id": 12,
  "review_domains": ["M", "S"],
  "latest_runs_by_domain": {"M": 123, "S": 130}
}
```

选择已有目标域时执行更新，不提供切换选项。选择不存在的目标域时，可提供“新增域材料”和“切换域”两种意图；切换还需明确被替换的源域，不能把“全部域”当成源域。

`base_run_id` 永远是**目标域**基准，不能用来提交源域轮次。也不要使用系统全局 `latest_run_id` 代替所选域的最新 ID。

## 3. 异步上传接口

### 3.1 创建会话

```http
POST /api/review-uploads
Content-Type: application/json
```

M → B 切换：

```json
{
  "task_type": "existing_full",
  "system_id": 12,
  "domain": "B",
  "material_domain_action": "switch_domain",
  "source_review_domain": "M",
  "source_base_run_id": 123,
  "file_name": "完整材料.zip",
  "file_size": 43418586
}
```

返回 `201`，结构仍为 `{ "upload": { ... } }`。上传资源增加：

```json
{
  "material_domain_action": "switch_domain",
  "source_review_domain": "M",
  "source_base_run_id": 123,
  "base_run_id": null,
  "requested_review_domain": "B"
}
```

更新 M 域则传 `domain=M`、`material_domain_action=update_domain`、`base_run_id=123`，不传源域参数。

新增 B 域则传 `domain=B`、`material_domain_action=add_domain`，不传任何基准或源域参数。

### 3.2 上传、取消和查询

继续复用现有接口，不添加额外的“执行切换”请求：

```http
PUT /api/review-uploads/{upload_id}/content
Content-Type: application/zip

GET /api/review-uploads/{upload_id}
DELETE /api/review-uploads/{upload_id}
GET /api/review-tasks/{task_id}
```

PUT 使用 ZIP 原始字节，不是 multipart。校验通过自动入队并返回 `202`。创建会话、入队、执行和保存时均校验基准，因此会话创建成功不代表永远允许切换。上传可取消阶段与原接口一致；进入审核队列后，不能用取消上传接口撤销任务。

### 3.3 任务和轮次返回

任务资源保留现有字段，并返回：

```json
{
  "id": 200,
  "task_type": "existing_full",
  "status": "succeeded",
  "system_id": 12,
  "material_domain_action": "switch_domain",
  "source_review_domain": "M",
  "source_base_run_id": 123,
  "requested_review_domain": "B",
  "base_run_id": null,
  "domain_switch_applied": true,
  "review_run_id": 131,
  "run_no": 6,
  "domain_run_no": 1,
  "review_status": "failed",
  "review_scope": "full",
  "expected_item_count": 10,
  "completed_item_count": 10
}
```

示例中的 10 来自当前 BM 规则族，不是接口约定的永久固定值。等待和失败状态下 `domain_switch_applied=false`；只有数据库提交成功后才为 true。轮次资源和原始报告响应的外层也返回操作、源域、源基准、生效标志及范围统计。

`previous_review_domain` 等旧字段仍表示目标域的原基准，不改为切换源域。切换判断必须使用新增字段，不能只看旧的 `domain_changed`。

源轮次 ID 作为切换操作的来源标识保留，不建立指向已删除源轮次的外键。成功后用源 ID 查询旧报告会得到 404，这是预期行为。

## 4. multipart 兼容入口

```http
POST /api/systems/12/review/full
Content-Type: multipart/form-data
```

字段：`file`、`domain`、`base_run_id`，以及同名新增表单字段 `material_domain_action`、`source_review_domain`、`source_base_run_id`。组合规则与 JSON 会话一致；仍返回 `202` 和 `{ "task": { ... } }`，然后查询任务。

```javascript
const form = new FormData()
form.append('file', zipFile)
form.append('domain', 'B')
form.append('material_domain_action', 'switch_domain')
form.append('source_review_domain', 'M')
form.append('source_base_run_id', String(latestRunsByDomain.M))
const response = await fetch('/api/systems/12/review/full', { method: 'POST', body: form })
```

浏览器负责生成 multipart boundary，不要手动写 `Content-Type`。新系统审核和“复审未通过项”不允许提交域操作字段。

## 5. 前端状态处理

1. 切换前提示：原域审核历史、提取数据、台账及本地邮件记录将删除；其他域、系统名称、负责人和资产修改历史保留；已发送邮件不能撤回。
2. 确认后上传**目标域完整材料**。上传和审核进行中继续显示原域，不提前改页面状态。
3. 轮询任务；`succeeded` 表示处理成功，不是所有检查项通过。
4. 生效后重取系统、域集合、轮次、审核汇总、检查项、提取数据、监控参考和交维进度。清空被删除源域的选择与旧轮次缓存，选中新目标域/新轮次。
5. 任务失败显示 `error_code/error_message`，不要从页面移除原域。基准冲突应刷新后让用户重新确认，不能静默改源域或变成新增。
6. 新域索引、台账和摘要可能仍在后台处理中，展示各自状态，不把这些状态当成切换失败。

旧调用省略 `material_domain_action` 时维持原行为，**绝不会自动切换**。显式 domain、不带 base 的 existing_full 只能新增不存在的域；已有域必须传该域基准。同时不传 domain/base 的旧调用仍按系统最新域完整审核。

## 6. 错误处理

延用 `detail={code,message,context}`；FastAPI 表单类型校验等可能返回 422 的 `detail` 数组，前端同时兼容。

| code | HTTP / 出现位置 | 处理 |
| --- | --- | --- |
| `REVIEW_DOMAIN_ACTION_INVALID` | 400，提交 | action 不合法、缺少明确目标域，或任务类型不允许 |
| `REVIEW_DOMAIN_SOURCE_INVALID` | 400，提交 | 缺源域/源基准、源目标相同、切换误传目标 base，或非切换传源参数 |
| `REVIEW_DOMAIN_ALREADY_EXISTS` | 409，提交 | 新增或切换的目标域已经存在，不能自动合并 |
| `REVIEW_SOURCE_BASE_RUN_STALE` | 409，提交/入队；或任务 error_code | 源域不存在、源基准不属于该系统/源域，或源域已有新轮次 |
| `REVIEW_BASE_RUN_REQUIRED` | 400，旧式提交 | 已有目标域缺少最新基准 |
| `REVIEW_BASE_RUN_STALE` / `REVIEW_BASE_RUN_DOMAIN_MISMATCH` | 409，提交/入队；或任务 error_code | 目标基准过期/错域 |
| `REVIEW_TASK_ALREADY_ACTIVE` / `REVIEW_UPLOAD_ALREADY_ACTIVE` | 409，提交 | 同系统有进行中的任务或上传 |
| `REVIEW_DOMAIN_EMAIL_BUSY` | 任务 error_code | 在途通知或 pending 交维邮件阻止删除，处理后重新提交 |
| `EXTRACTION_FAILED` / `EXTRACTION_PERSIST_FAILED` | 任务 error_code | 切换路径不降级吞掉清单准备/持久化异常，原域保留 |
| `REVIEW_DOMAIN_CLEANUP_FAILED` / `REVIEW_PERSIST_FAILED` | 任务 error_code | 事务回滚，原域保留 |
| `REVIEW_FULL_*` | 任务 error_code | 完整审核报告的范围、规则快照、域、检查项或统计不一致，不保存残缺报告 |

任务执行阶段的错误从 GET 任务资源读取；查询接口自身通常仍返回 200，不能把任务错误当成该 GET 的 HTTP 409。

## 7. 完整审核只有一个检查项如何排查

完整审核不传 `target_item_names`，按执行时加载的规则集合校验所有检查项：缺项、重复项、错误规则族或错误域均拒绝保存。不是按硬编码的 10/6/11 检查。

- `review_scope=full`：整域完整审核，成功时 expected/completed 相同。
- `review_scope=partial`：仅重审目标项；轮次的 expected 为合并后该域总项数，completed 为本次目标项数。
- 任务未完成时统计可能为 null；执行中的 `total_items/completed_items` 仍是原有进度，不代表整系统全部域总项数。
- 人工确认通过的轮次标记 `manual`，不是重新执行 AI 审核。

排查接口：

```http
GET /api/review-tasks/{task_id}
GET /api/review-runs/{run_id}
GET /api/review-runs/{run_id}/raw
GET /api/systems/{system_id}/review-items?review_domain=B&offset=0&limit=200
```

最后一个接口取该域最新合并检查项，**不传 status** 才是全部项；`status=failed` 的 total 是筛选后数量。查看旧轮次请使用指定 run_id 的报告，不用最新域接口代替。切换轮次后也要检查前端是否保留了“未通过”筛选。

2026-10-26 对当前连接数据库的只读核查：“测试系统B域”任务 34 为 existing_full、10/10 项，保存为轮次 27；任务 35 为 recheck、1/1 项，只重审“统一服务台”，轮次 28 的原始结果 1 项、合并结果 10 项。这个样本不是完整审核漏掉 9 项，不能据此推断其他服务器记录；应以实际 task/run 为准。

## 8. 部署与数据边界

增量同步 `backend/` 和本次 `docs/` 文档即可；本次不改前端、资源模板或 Python 依赖。不要覆盖服务器 `.env`、上传文件或业务数据库。

PostgreSQL 新增 revision `20261026_01`，上一个为 `20261023_01`。备份 PostgreSQL 后停止服务，更新代码，再执行：

```powershell
.\localinstall\runtime\python\python.exe -B -X utf8 .\backend\scripts\manage_database.py upgrade
.\localinstall\runtime\python\python.exe -B -X utf8 .\backend\scripts\manage_database.py check
```

然后启动 `project.bat`。不升级结构直接启动会被 schema 检查阻止；此次迁移只补操作字段，不主动切换、删除、重审或回填现有业务数据。SQLite 旧部署在启动时补兼容字段；正式资产台账使用 PostgreSQL。邮件互斥在 PostgreSQL 使用会话/事务 advisory lock，SQLite 使用本机进程间锁并在保存事务结束时释放，不支持多台主机共享 SQLite 文件进行部署。

源域审核记录、索引及正式台账业务行在同一事务内删除，资产字段修改历史保留并记录真实删除审计。共享聊天答案保留，但其删除来源应显示失效。后台同步/投影/索引在同域锁内重新检查来源，迟到结果不得恢复已删除源域。

正式台账 HTTP 写入口同样参与域锁：对于已有审核记录的系统，若所写域已不存在，返回 `409 ASSET_REVIEW_DOMAIN_INACTIVE`，前端刷新域列表后重新选择；不把旧请求隐式当作“新增域材料”。从未审核的系统仍保留原有手工录入兼容行为。通知因域锁忙而暂缓时，摘要保持待派送，后台会重试，不永久跳过。

旧 ZIP 只在提交后且没有保留任务/上传引用时删除；邮件内容对象只回收没有附件/图片关联的对象。物理文件清理失败记录日志，不把已提交切换改回任务失败；异常遗留文件可由运维后续核查处理。

## 9. 验证范围

2026-10-26 最终运行 281 项相关自动化测试，全部通过。覆盖临时 SQLite 和真实隔离 PostgreSQL：旧表迁移、三种操作与旧调用兼容、源基准变化、失败回滚、未通过结论仍完成切换、其他域/联系人/审计/聊天保留、邮件依赖和在途互斥、迟到台账/索引/投影/API 写入保护、完整审核范围校验、复审合并、上传和清单提取回归。

语法、OpenAPI 表单契约与 `git diff --check` 同时通过。未对真实业务库执行迁移、域切换或删除，未发送测试邮件；审核管道使用测试报告，不等同于服务器上传真实材料的 AI 端到端验收。
