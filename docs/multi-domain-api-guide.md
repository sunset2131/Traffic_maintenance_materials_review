# 同一系统多域材料对接指南

更新时间：2026-10-16。本次仅更新后端；前端自行实现。请求路径均使用同源 `/api`。

## 模型与展示口径

一个稳定的 `system_id` 可同时有 B、M、S、S-OS 材料。B/M 共用模板，由上传选择区分；S-OS 业务域为 S、类型为 OS纳管。上传其他域改为“新增该域材料”，不删除原域、不改系统名称、别名及负责人。同域再次提交完整材料为该域新一轮；复审只更新该域未通过项并保留该域其他结果。

`run_no` 为系统全局轮次，`domain_run_no` 为域内轮次。例如 B1、S1、B2 的全局轮次分别为 1、2、3。历史报告仍属于单个域。系统对象新增：

```json
{
  "id": 8,
  "display_name": "订单系统",
  "review_domains": ["B", "S", "S-OS"],
  "business_domains": ["B", "S"],
  "system_types": ["OS纳管", "应用系统"],
  "latest_runs_by_domain": {"B": 25, "S": 28, "S-OS": 30},
  "overall_status": "failed",
  "overall_score": 82.5,
  "overall_total": 20,
  "overall_passed": 16,
  "overall_failed": 4,
  "overall_warning_count": 2,
  "overall_coverage_rate": 0.9
}
```

系统胶囊用集合字段；列表、概览用 `overall_*`。`domain/review_domain/system_type/latest_run_id/latest_status/latest_score` 保留最近单轮兼容口径，不代表系统只有一个域。系统筛选按所属域集合匹配；域和类型条件各自匹配集合后取交集。

## 上传与复审

1. 新系统：`new_full + system_name + domain + contacts`，沿用原异步上传流程。
2. 已有系统先读取 `GET /systems/{id}/runs?review_domain=all`，取得 `system.latest_runs_by_domain`。同名查询候选也返回这些字段。
3. 新增未存在域：`existing_full + system_id + domain`，不传其他域的 `base_run_id`。
4. 更新已有域：`existing_full + system_id + domain + base_run_id`，基准取该域最新 ID。
5. 同域复审：`recheck + system_id + base_run_id + domain`。省略 domain 时从基准推导；复审不能新增域。

```ts
type MaterialDomain = "B" | "M" | "S" | "S-OS";

const history = await apiJson<any>(`/systems/${systemId}/runs?review_domain=all`);
const baseline = history.system.latest_runs_by_domain[chosenDomain];
const created = await apiJson<any>("/review-uploads", {
  method: "POST",
  body: JSON.stringify({
    task_type: "existing_full",
    system_id: systemId,
    domain: chosenDomain,
    base_run_id: baseline ?? undefined,
    file_name: file.name,
    file_size: file.size,
  }),
});
```

之后 PUT 原始 ZIP 到 `/review-uploads/{id}/content`，收到 202 后轮询任务。每次只能上传一个域的完整 ZIP，目录结构按选择的域验证；新增域也必须完整审核。更新已有域缺基准为 `400 REVIEW_BASE_RUN_REQUIRED`；基准属于其他域为 `409 REVIEW_BASE_RUN_DOMAIN_MISMATCH`；基准过期为 409。其他域新轮次不会使本域基准过期。同一系统仍只允许一个活动上传/审核，冲突返回 409；不同系统共享原有上传并发、队列及单审核消费者，未增加无界并行。

Task 新增 `domain_run_no` 和 `material_domain_action`：`new_system`、`add_domain`、`update_domain`（旧无法确定时 `unknown`）；`material_domain_exists/material_domain_latest_run_id` 表示提交时该域基准，新增域任务成功后 action 仍为 `add_domain`。历史 changed 字段保留兼容，新流程不再表达域切换。

## 报告与检查项

人工确认通过仍用 `POST /api/systems/{id}/force-pass?review_domain=B`，只确认所选域的最新轮次并追加该域轮次；不传域兼容最近单轮，不支持 `all` 批量确认。只有各域均通过才整体通过，其他域未通过结论不会被一并覆盖。

全部域页面使用：

```text
GET /api/systems/8/review-summary?review_domain=all
GET /api/systems/8/review-items?review_domain=all&offset=0&limit=100
GET /api/systems/8/runs?review_domain=all
```

`review-summary` 只统计每域最新轮次：`domains` 为 Run 数组；顶层含 `total/passed/failed/warning_count/average_score/coverage_rate/status/review_types/review_domains`。总分及覆盖率按各轮检查项数量加权；不改变单轮评分规则。所有最新域通过才整体通过，预警数单独返回。全部域审核类型显示 `review_types`，单域则可展示对应 Run 的 `review_type`。

`review-items` 返回 `{system_id,review_domain,total,offset,limit,items}`；每项含原检查项字段及 `review_domain/domain/system_type/run_no/domain_run_no`。`status=passed|warning|failed` 可与域筛选组合，省略为全部，limit 最大 200。检查项按域区分，同名项不合并。证据、整改跳转使用该项 `run_id/id`。选历史轮次时继续用 `/review-runs/{id}`，避免把当前域汇总当作历史报告。

## 提取与监控

以下接口都可添加 `review_domain=all|B|M|S|S-OS`：

| 路径（系统前缀 `/api/systems/{id}`） | 用法 |
| --- | --- |
| `/extractions/metadata` | 首次进入提取标签，读取表头及行数 |
| `/extractions/rows?workbook_type=assets&sheet_name=物理主机清单&offset=0&limit=100&q=` | 当前工作表分页与检索，limit 最大 200 |
| `/extractions` | 完整快照，外部应用按需使用 |
| `/extractions/assets-summary` | 资产概述及各域概述状态 |
| `/monitor-commands` | 六类命令，含来源域，不执行命令 |
| `/extractions.xlsx` | 提取内容导出 |
| `/monitor-commands.xlsx` | 监控表导出 |

`all` 不带 run_id 合并每域最新快照；单域不带 run_id 读取该域最新；指定 run_id 读取该历史轮次，额外指定冲突域返回 404。为兼容旧调用，均不传时仍取全局最近单轮，新的详情页必须明确传 `review_domain=all`。

`/extractions/rows` 另支持 `source_review_domain=all|B|M|S|S-OS`，省略等价 all。它筛选已选快照中的来源域，不改变合并后的表头；先按来源域及 `q` 检索，再按 offset/limit 分页。`row_count` 是未筛选的工作表总行数，`total` 是筛选后总行数，响应回显 `source_review_domain`。切换来源域或搜索条件应回到第一页，不可只过滤浏览器已加载的一页；单轮快照指定其他来源域返回空行而不是其他轮次数据。非法域返回 400。

汇总检查项同时返回 `id` 与等值的 `review_item_id`；证据及预览请求使用该项的 `run_id` 和 `review_item_id`，不要使用页面当前选中轮次替代来源轮次。

同一工作簿类型内，同名 Sheet 合并，列按“表头及重复出现次序”并集对齐，缺列补 null，不去重；不同 Sheet 新增。不同工作簿类型仍分开，OS 设备不会与应用系统资产强行混表。每行增加 `source_review_domain/source_run_id/source_extraction_status`；原 `row_number` 是原 Excel 行号，不能作为合并后的唯一键。合并响应：

```json
{
  "system_id": 8,
  "review_run_id": null,
  "run_no": null,
  "domain": null,
  "review_domain": "all",
  "system_type": null,
  "review_domains": ["B", "S"],
  "business_domains": ["B", "S"],
  "system_types": ["应用系统"],
  "source_runs": [{"review_domain":"B","review_run_id":25,"run_no":3,"domain_run_no":2}],
  "workbooks": {}
}
```

完整响应的 `workbooks[kind].sources` 保留各域 `status/error/source_run_id/source_file/changes/review_run_id`，不能仅凭合并 status 判断各域成功。部分失败而有可用行、或历史 stale 时合并为 stale；没有可用行则保留失败/缺失状态。监控每行根据来源状态给出 stale 预警，`item_id` 纳入域及来源轮次，禁止作为跨轮资产主键。

资产概述保留原 AI 分段文本，按 `[B]`、`[S]` 分段组合，`domain_summaries` 给各域状态、文本及 source_run_id。状态优先级为 generating、pending、failed、unavailable、ready；仍有 pending/generating 才轮询该轻量接口。重试必须逐个来源轮次调用原 `POST /systems/{id}/runs/{run_id}/extractions/assets-summary/retry`，不批量触发 AI。

账号密码仍剔除；缺失的可选容器表不新增。导出继续只含提取内容和概述，不加后台来源列，保留边框和固定行高。

## 交维进度与负责人

`GET /systems/{id}/milestones?review_domain=all&limit=50&offset=0` 返回所有域的历史事件；事件含 review_domain 和 domain_run_no。新增 `current_by_domain`，键是材料域、值为该域最新事件；`summary_text` 将各域当前 AI 说明分段合并，不发起额外 AI 请求。原 `current` 只是最新单个事件，整体页不要仅显示它。单域筛选仅返回该域；全局 `/milestones` 同样可筛域。负责人接口保持系统级。

## 请求与部署

标签按需加载，先 summary/metadata 后分页行；不要同时请求完整台账、元数据和所有分页。切域取消旧 GET，响应到达时校验当前选择；繁忙 GET 按 Retry-After 延迟，禁止立即无限重试。新汇总、检查项和提取合并在受限工作线程中执行；合并查询只加载各域最新轮次，不加载所有历史报告。

无新增依赖。停服后备份生产 SQLite（含 WAL 时先正常停服），更新 backend/docs 并重启。启动自动补系统域集合、各域最新指针、域内轮次与整体摘要缓存及索引，保留历史 JSON；域内已分配轮次号不重排。生产数据库不要用开发库覆盖。
