# 资产检索与索引

平台管理员登录后，在「资产检索」按 IP、系统或登记名称查找材料记录。检索读取已保存的索引，不调用模型。正式台账以[资产台账接口](asset-ledger-integration.md)为准。外部助手使用独立的[纳管审核数据只读集成接口](review-data-integration.md)，其 Bearer 凭证、授权范围和响应格式均保持不变。

## 开启检索

- `ASSET_QA_ENABLED` 控制检索与索引更新。原生运行默认关闭，Compose 默认开启，变更后重启后端。
- `ASSET_QA_PAGE_ENABLED` 仅控制页面入口，默认开启，在系统设置中即时生效。入口需两个开关均开启。
- 以上键名、设置组键 `asset_qa`、`/api/features` 的 `asset_qa_visible` 及检索错误码沿用已有契约。内置问答、对话 API、模型探针及后台问答队列已经移除。历史会话及密文未删除，升级后不再加载问答模型密钥。

## 按条件查询

`GET /api/asset-search?query=10.252.10.11&kind=middleware&offset=0&limit=50`

| 参数 | 用法 |
| --- | --- |
| query | IP 精确匹配；也支持登记名称、系统原名/展示名精确查询；最长 255 字符 |
| system_id | 可选，限定系统；系统详情中建议传入 |
| review_domain | all（默认）/B/M/S/S-OS，S-OS 表示 S 域 OS纳管 |
| run_id | 可选历史轮次，必须同时指定 system_id，不能与 review_domain 冲突 |
| kind | host/middleware/database/disk/interface/container/asset/owner/user/system，可不传；owner 是系统级运维层级登记，user 是非敏感账号登记，system 是系统基本信息 |
| offset/limit | 默认 0/50，limit 最大 200 |

响应包含 `items`、`total`、`offset`、`limit`、`warnings` 与 `index_state`。每条记录提供 `system_id`、`system_name`、`review_domain`、`review_run_id`、`index_id`、`id`、`name`、`kind`、`values` 和 `source`。轮次记录 ID 用于查询，不能当作展示轮号。IP 查询会尝试关联同系统中的主机名，候选超限或同名冲突时请核对告警。结果有 `truncated=true` 时应缩小范围。

## 索引状态和重建

`GET /api/systems/{system_id}/asset-index` 返回 `system_id` 和 `indexes`。分别检查 `assets_status` 与 `documents_status`。状态包括 `pending`、`ready`、`partial`、`failed`。缺少记录时先核对系统、材料域、轮次和覆盖情况。文档索引部分可用不影响已就绪的结构化资产检索。

在仓库根目录运行以下命令。第一条预检，第二条只重排指定系统下的失败项。将 123 换成目标系统 ID，也可用 `--run-id` 限定轮次。

```sh
python backend/scripts/backfill_asset_indexes.py --system-id 123
python backend/scripts/backfill_asset_indexes.py --system-id 123 --apply --retry-failed
```

重建失败保留上一份可读快照。`coverage.documents` 反映已发布覆盖范围，`coverage.documents_attempt` 记录失败尝试。每轮文档词项上限为 200,000，截断时应检查覆盖提示。详见[运行设置](runtime-settings.md)和[容器运维](../deploy/operations.md)。
