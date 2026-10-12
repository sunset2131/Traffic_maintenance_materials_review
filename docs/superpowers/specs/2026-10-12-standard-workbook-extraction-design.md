# 标准清单信息提取设计

日期：2026-10-12

## 目标与边界

本功能仅针对 BM 域、S 域 V2.1 模板的接口清单和系统资产表，为前端提供结构化 Sheet 数据、逐审核轮次历史和 Sheet 级变更摘要。它不恢复旧的全材料实体提取，不参与审核、评分或通过判定，不修改前端。表格用 `openpyxl` 确定性解析，不调用 AI 做数据提取、分类、去重或行级匹配；重复记录原样保留。AI 只生成资产清单的单段系统概述。

## 文件匹配

域以审核轮次的 domain 字段为准。ZIP 内相对路径按大小写不敏感、斜杠统一后精确匹配；不在全 ZIP 内模糊搜索：

| 域 | 类型 | 路径 |
| --- | --- | --- |
| BM | 接口清单 | `1.统一服务台/1.2与其他系统的接口列表.xlsx` |
| BM | 系统资产表 | `8.资产配置管理/8.1 系统资产表.xlsx` |
| S | 接口清单 | `2.系统故障处理服务/2.4 与其他系统的接口列表.xlsx` |
| S | 系统资产表 | `5.资产配置管理/5.1 系统资产表.xlsx` |

拒绝绝对路径、盘符路径、`..` 路径、加密成员、重复匹配目标和超过限制的文件；不将成员解压到磁盘。资源边界包括 ZIP 成员数、单文件/总解压大小、Sheet 数、行列数和单元格总数。

## 解析与摘要

常规 Sheet 第一行是有序 headers，后续非空行按原始顺序返回，带 Excel `row_number` 和有序 `values` 数组。空单元格为 null；重复表头、重复数据保留。日期时间、布尔和数字转为 JSON 原生类型。公式优先读缓存值，无缓存则返回公式文本并标注公式状态。Sheet 名称与顺序保留。

资产表 `系统信息` 不作为普通 Sheet 返回：AI 输入读取其第 1 行表头/第 2 行数据，以及第 4 行表头/第 5 行起的分层信息。其他资产 Sheet（包括 `填写说明`）返回给前端；`填写说明`、空行和示例行不进入 AI 摘要。摘要输入由系统信息和资产 Sheet 结构化数据组成，设置行数/字节上限，超限按 Sheet 顺序截断并标记 `input_truncated`。摘要只陈述材料支持的信息。AI 失败不影响结构化表格和审核，可独立重试。

## 轮次、继承与变化

每个审核轮次独立保存快照，不覆盖历史。完整审核及复审均扫描本轮完整 ZIP，不受复审只重跑未通过项目的筛选影响。

- 本轮工作簿成功解析：保存新快照，和上一份有效快照按 Sheet 名及行内容多重集合比较。仅返回新增/删除/修改的 Sheet 名；行排序不算变化，重复行数量变化算变化。不返回单元格旧值/新值。
- 工作簿未提交：将最近有效快照和摘要复制为本轮不可变记录，标明 `source_run_id` 与 `inherited`；首轮则 `missing`。继承状态的 API 同样返回来源快照的完整 Sheet 数据。
- 损坏、超限、格式错误或路径冲突：标记 `failed`/`ambiguous`。存在历史数据时保留并返回历史值，状态标为 `stale`，附本轮错误与来源轮次；绝不解释成清空。
- Force-pass 等无新上传文件的轮次继承来源审核轮次数据。
- 新资产快照成功后异步生成该轮摘要；摘要失败不改变表格，可按轮次重试。未更新资产表时继承摘要及来源轮次。
- 首份有效快照的变化状态为 `baseline`；只比较最近有效快照，错误或继承不形成删除记录。

提取在审核任务计算阶段从 ZIP 读取，解析错误不得导致原审核失败。快照与审核轮次在同一持久化事务保存；AI 调用不能在 SQLite 写事务中。摘要队列采用独立后台 worker、租约恢复和有限重试，并报告健康状态。敏感表格值只存入授权前端读取的提取快照，不写入普通日志。新增 ORM 表并兼容迁移既有 SQLite，不清理旧记录。

## API

### `GET /api/systems/{system_id}/extractions?run_id={run_id}`

`run_id` 可选，缺省为最新审核轮次。系统或轮次不存在分别返回 `404 SYSTEM_NOT_FOUND`、`404 REVIEW_RUN_NOT_FOUND`；轮次不属于该系统时也按 `404 REVIEW_RUN_NOT_FOUND` 处理，不泄露其他系统数据。返回两个工作簿类型、数据状态、来源轮次、Sheet、变化摘要和错误。`inherited` 与 `stale` 均返回最近有效 Sheet 数据；资产的 `系统信息` 不出现在 sheets 中。

```json
{
  "system_id": 12,
  "review_run_id": 45,
  "run_no": 3,
  "workbooks": {
    "interfaces": {
      "status": "ready",
      "source_run_id": 45,
      "source_file": "1.统一服务台/1.2与其他系统的接口列表.xlsx",
      "sheets": [{"name": "接口信息", "headers": ["序号", "接口名称", "接口类型"], "rows": [{"row_number": 2, "values": [1, "用户查询", "HTTP"]}]}],
      "changes": {"status": "changed", "from_run_id": 31, "added": [], "removed": [], "changed": ["接口信息"]},
      "error": null
    },
    "assets": {
      "status": "inherited",
      "source_run_id": 31,
      "source_file": "8.资产配置管理/8.1 系统资产表.xlsx",
      "sheets": [{"name": "中间件清单", "headers": ["中间件名称", "版本"], "rows": [{"row_number": 2, "values": ["Nginx", "1.24"]}]}],
      "changes": {"status": "unchanged", "from_run_id": 31, "added": [], "removed": [], "changed": []},
      "error": null,
      "summary": {"status": "ready", "text": "系统部署了……", "source_run_id": 31, "input_truncated": false, "error": null}
    }
  }
}
```

状态：`ready`、`inherited`、`stale`、`missing`、`failed`、`ambiguous`。变化状态：`baseline`、`unchanged`、`changed`、`unavailable`。`inherited`/`stale` 均携带可用的来源 `sheets`；失败但无历史数据或首轮缺失时 sheets 为空。`stale` 的 error 使用 `{code, message}` 描述本轮解析失败，来源轮次仍指向返回数据的有效快照。

### `POST /api/systems/{system_id}/runs/{run_id}/extractions/assets-summary/retry`

无请求体；仅对已保存资产快照重新排队摘要，不解析文件、不重审、不改表格。成功 `202` 返回 `{"status":"pending","system_id":12,"review_run_id":45}`；不存在资源返回 `404`，没有资产数据返回 `409 ASSET_EXTRACTION_UNAVAILABLE`，后台不可用返回 `503`。重复请求在排队/生成时幂等返回当前状态。前端通过 GET 轮询 `pending`、`generating`、`ready`、`failed`。

## 兼容与验收

不改动前端、审核结论、评分标准、通知邮件或既有报告格式。旧的全材料 AI 实体抽取接口不恢复。API 清单同步更新。

测试覆盖模板路径/错误域、重复记录、空值/日期/公式、系统信息双区域和普通返回排除规则、填写说明排除摘要、行排序及重复数量 diff、缺失继承、解析失败 stale、跨轮留档、force-pass 继承、摘要重试、ZIP 安全/大小限制及 API 状态码。回归确认旧审核和既有接口结构不变。

## 自审

- 匹配范围精确，不会恢复任意文档全文提取。
- 有序数组防止重复表头覆盖，重复记录也保留。
- 审核隔离、摘要异步，AI 不在数据库写事务内运行。
- 缺项、失败、复审、force-pass 和历史来源状态均有定义。
- diff 范围限制为 Sheet 级，不承诺不稳定行级实体匹配。
- AI 输入有上限且显式标记截断；原始快照不依赖 AI。
- 原始数据不写普通日志。

## 待确认

请确认设计后进入实现阶段：实现后端接口、数据库快照与迁移、摘要队列、测试和 API 文档；不改前端，也不自动提交或推送 GitHub/Gitee。
