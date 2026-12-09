# 纳管审核数据只读集成接口

适用于需要从纳管平台主动读取系统审核评分、历史轮次和正式资产台账的受信任后端服务。平台不会向调用方回调；本接口不提供审核、人工操作或台账写入能力。

## 1. 当前公网暴露情况

业务 `/api` 默认受管理员登录保护，公开例外只有 `GET /api/health`，只返回运行/数据库可用状态。此前根路径 `/` 会展示 worker、队列数和转换器状态，现已收敛为 `{"status":"ok"}`。`/docs`、`/redoc`、`/openapi.json` 现在需要管理员会话。未认证访问这些页面/接口不应得到审核业务数据。

外部数据接口采用与管理员会话、`AUTH_ASSET_LEDGER_TOKEN` 不同的独立只读 Bearer 凭证。即使开启，本接口也只读取已配置系统 ID、材料域范围内的数据。

## 2. 启用及凭证交付

以下变量写入服务器项目根目录 `.env`。缺少任意必需变量、格式错误或凭证不足 32 字符时，外部凭证入口保持不可用。`AUTH_REVIEW_READ_TOKENS` 可逗号分隔配置短期并行的新旧凭证；所有凭证共享相同系统、域和来源网段范围。

```dotenv
AUTH_REVIEW_READ_TOKENS=替换为至少32字符的高熵随机凭证
AUTH_REVIEW_READ_SYSTEM_IDS=12,15
AUTH_REVIEW_READ_DOMAINS=B,M
AUTH_REVIEW_READ_CIDRS=192.168.70.35/32
```

生成随机凭证示例（Windows PowerShell）：

```powershell
$bytes = [byte[]]::new(32)
[System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
[Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
```

配置含义：

| 变量 | 必填 | 说明 |
|---|---|---|
| `AUTH_REVIEW_READ_TOKENS` | 是 | 32 字符以上高熵 Bearer 凭证；不要放进 URL、浏览器或代码仓库。 |
| `AUTH_REVIEW_READ_SYSTEM_IDS` | 是 | 允许访问的系统 ID，逗号分隔正整数；配置 `*` 表示允许访问所有系统。 |
| `AUTH_REVIEW_READ_DOMAINS` | 是 | 允许访问的材料域，逗号分隔：`B`、`M`、`S`、`S-OS`。 |
| `AUTH_REVIEW_READ_CIDRS` | 是 | 对方固定出口地址或 CIDR；来源地址由后端直连地址或可信代理头解析。 |

更改 `.env` 后重启后端。按实际入口正确设置 `SETTINGS_TRUSTED_PROXY_CIDRS`，代理必须覆盖而不是保留客户端提供的转发头。建议网关也对调用方出口 IP 做白名单、限流和最大响应限制。后端不得直接向公网开放未受控的 HTTP 服务端口。

交给对方的接入信息只包括：平台基础地址（HTTP 或 HTTPS）、专用 Bearer 凭证、允许的 `system_id` 和材料域、已登记的对方来源出口 IP、本文档。凭证应存放在对方服务端的秘密管理设施中。轮换时先并行配置两把凭证，验证新凭证后移除旧值并重启。

内网 HTTP 可以调用本接口，不会因协议为 HTTP 被拒绝。但 HTTP 会以明文传输 Bearer 凭证和响应数据，仅应在可信内网或受保护的专网中使用；网络路径若可能被监听，应使用 HTTPS 或 VPN。来源 IP/CIDR 校验和独立凭证仍然生效。

## 3. 通用约定

- 请求头：`Authorization: Bearer <只读凭证>`、`Accept: application/json`。
- 仅允许 `GET`。本接口接受 HTTP 和 HTTPS；HTTP 仅建议用于可信内网/专网，凭证与响应不会被 HTTP 加密。
- 接口版本前缀：`/api/integration/v1`。所有成功响应含 `schema_version: 1`，并设置 `Cache-Control: no-store`。
- 所有列表支持 `offset`（默认 0，最大 1,000,000）和 `limit`（默认 100，最大 200）。系统按 ID、审核轮次按 `run_no desc, id desc`、检查项按 ID、资产记录按 ID 稳定排序。
- 不授权的系统、材料域或不属于路径系统/域的轮次统一返回 `404 INTEGRATION_RESOURCE_NOT_FOUND`，避免通过 ID 枚举探测数据。
- 请求凭证按“凭证指纹 + 来源 IP”限流，超过 120 次/分钟返回 `429 AUTH_RATE_LIMITED` 和 `Retry-After: 60`。
- 服务凭证只影响新集成路由，不会授权现有 `/api/systems`、报告、设置、上传、台账写入等接口。
- 集成路由必须使用专用 Bearer 凭证；即使浏览器管理员会话有效，也不能用会话替代专用凭证访问该接口。

PowerShell 调用示例：

```powershell
$base = 'https://平台内网域名'
$headers = @{ Authorization = "Bearer $env:REVIEW_READ_TOKEN"; Accept = 'application/json' }
Invoke-RestMethod "$base/api/integration/v1/systems" -Headers $headers
```

不要将真实凭证直接粘贴到命令行历史、聊天、工单或日志中。

## 4. 接口目录

### 4.1 可见系统

`GET /api/integration/v1/systems?offset=0&limit=100[&review_domain=B]`

只列出凭证授权的系统。响应条目：

```json
{
  "schema_version": 1,
  "items": [{
    "system_id": 12,
    "system_name": "示例系统",
    "display_name": "示例系统",
    "review_domains": ["B"],
    "latest_reviews": {
      "B": {
        "review_run_id": 53,
        "system_id": 12,
        "review_domain": "B",
        "run_no": 7,
        "domain_run_no": 4,
        "review_type": "full",
        "status": "passed",
        "total": 7,
        "passed": 7,
        "failed": 0,
        "pass_rate": 1.0,
        "average_score": 97.6,
        "min_score": 92.0,
        "max_score": 100.0,
        "coverage_rate": 1.0,
        "created_at": "2026-12-08T09:00:00"
      }
    }
  }],
  "total": 1,
  "offset": 0,
  "limit": 100
}
```

### 4.2 单系统详情

`GET /api/integration/v1/systems/{system_id}`

返回 `system_id`、登记名/显示名、已授权材料域及各域最新评分概要。不会返回 `system_key`、规范化内部名称、负责人联系方式或通讯录数据。

### 4.3 指定域最新评分

`GET /api/integration/v1/systems/{system_id}/domains/{domain}/review-summary`

`domain` 为 `B|M|S|S-OS`。包含 `status`、检查项总数/通过数/失败数/预警数、平均分、通过率、覆盖率和 `latest_review`。尚无轮次时评分和状态字段为 `null`，计数为 0。

### 4.4 历史轮次

`GET /api/integration/v1/systems/{system_id}/domains/{domain}/review-runs?offset=0&limit=100`

返回分页轮次概要。单轮字段为 `review_run_id`、系统 ID、材料域、全局 `run_no`、域内 `domain_run_no`、审核类型、结果状态、检查项数、通过/失败数、通过率、均分、最低/最高分、覆盖率和创建时间。不返回上传文件名/大小、任务内部错误或原始 JSON。

`GET /api/integration/v1/systems/{system_id}/domains/{domain}/review-runs/{run_id}`

返回同结构的单轮概要；系统 ID 和材料域均从路径提供，服务端会验证轮次归属。

### 4.5 分项评分

`GET /api/integration/v1/systems/{system_id}/domains/{domain}/review-runs/{run_id}/items?offset=0&limit=100`

每项返回 `review_item_id`、`item_name`、`score`、`pass_threshold`、`passed`、`score_level`、`review_status`。不返回证据、材料原文、字段快照、AI 理由或整改建议。历史数据未保存评分规则版本时不会猜测版本；接口自身结构版本由 `schema_version` 标识。

### 4.6 正式资产清单和记录

`GET /api/integration/v1/systems/{system_id}/domains/{domain}/assets/tables`

返回清单代码、名称、活动记录数、同步状态、来源轮次和可访问的字段代码/标签。

`GET /api/integration/v1/systems/{system_id}/domains/{domain}/assets/tables/{table_code}/records?offset=0&limit=100&keyword=Nginx`

只读 PostgreSQL 正式台账。记录包含 `record_id`、`version`、`source_run_id`、来源 Sheet/行号、更新时间和 `fields`。关键词仅在该表对外可见业务字段内匹配。字段中凭据样式内容会额外清理，但调用方仍须按敏感业务数据保护响应。

下列数据不会通过集成 API 返回：`os_host_account` 主机账号清单、`user_plan` 用户规划；证书文件/私钥文件路径；数据库用户、联系人/电话/邮箱、账号字段。实现中任何新增字段默认不得被视为已完成数据分级，须经安全评估更新对外策略后方可开放。

## 5. 错误与重试

| HTTP | 错误码 | 调用方处理 |
|---|---|---|
| 401 | `AUTH_REQUIRED` | 检查凭证是否缺失、错误或服务器未启用配置。 |
| 403 | `AUTH_SERVICE_NETWORK`、`AUTH_SERVICE_SCOPE` | 检查来源出口 IP/CIDR 和仅 GET 限制。 |
| 404 | `INTEGRATION_RESOURCE_NOT_FOUND` | 核对授权系统、材料域、轮次归属；不要枚举其他 ID。 |
| 422 | `INTEGRATION_DOMAIN_INVALID` 或 FastAPI 参数校验错误 | 修正域、分页或路径参数。 |
| 429 | `AUTH_RATE_LIMITED` | 按 `Retry-After` 等待并降低轮询频率。 |
| 503 | `ASSET_LEDGER_REQUIRES_POSTGRESQL`、`ASSET_LEDGER_SCHEMA_NOT_READY` | 资产库未就绪；稍后重试或联系平台运维。 |

所有错误信息不含凭证明文、SQL、栈或资产行值。评分及资产响应采用 `no-store`，调用方需自行在受控系统中按数据治理政策保存与更新。

## 6. 既有接口的处理边界

普通管理员页面 API 仍使用平台登录会话。现有 `AUTH_ASSET_LEDGER_TOKEN` 只按原台账授权规则使用，包含写入/失效能力，**不得交给只读集成调用方**。不将全局系统、运行状态、原始审核、证据、材料提取、监控命令、AI 对话、报告导出和任务操作接口开放给集成 Bearer。

## 7. 服务器与运维准备清单

1. 给对方登记实际调用出口 IP/CIDR，并确认平台入口可从该网络访问；若使用反向代理，正确配置可信代理和真实客户端地址传递。
2. 确认要授权的系统数字 ID 和域；仅将必要 ID/域写入 `.env`。仅在确实需要开放所有系统时将系统 ID 配置为 `*`。
3. 生成凭证并通过安全渠道交付；不要将凭证提交到 GitHub/Gitee 或发在普通聊天中。
4. 重启后端后，由对方从获准网络调用系统清单；核验只返回授权范围后再开放生产访问。
5. 记录凭证保管人、轮换时间和对接调用方；离场或泄露时删除对应 token 并重启后端。
