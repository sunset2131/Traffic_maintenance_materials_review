# 纳管审核数据只读接口表

本文档供需要读取纳管系统审核评分和正式资产台账的外部系统使用。平台不向调用方回调；调用方按需主动请求本接口。

## 1. 接入约定

| 项目 | 约定 |
|---|---|
| 接口基础路径 | `/api/integration/v1` |
| 请求方法 | 仅允许 `GET`，请求不带 Body |
| 网络协议 | HTTP、HTTPS 均可；HTTP 不加密凭证和响应，仅建议在可信内网/专网使用 |
| 身份认证 | `Authorization: Bearer <只读凭证>`；凭证由平台管理员单独交付，不得放入 URL、代码仓库或日志 |
| 内容类型 | 请求头 `Accept: application/json`；成功响应为 JSON |
| 数据范围 | 由平台配置的系统 ID、材料域及调用来源 IP/CIDR 限定；`AUTH_REVIEW_READ_SYSTEM_IDS=*` 表示允许访问全部系统 |
| 材料域 | `B`、`M`、`S`、`S-OS` |
| 分页 | 列表接口支持 `offset`（默认 `0`，最大 `1,000,000`）及 `limit`（默认 `100`，范围 `1–200`） |
| 限流 | 每个凭证与来源 IP 每分钟最多 120 次；超限返回 `429`，按 `Retry-After` 等待 |
| 版本与缓存 | 成功响应包含 `schema_version: 1`，并设置 `Cache-Control: no-store` |

## 2. 接口目录

| 序号 | 接口 | 方法 | 用途 | 参数 | 主要返回 |
|---:|---|---|---|---|---|
| 1 | `/systems` | GET | 分页列出授权范围内的系统，并附各域最新审核概况 | 查询参数：`offset`、`limit`；可选 `review_domain` | `system_id`、系统名称、可见材料域、各域最新轮次摘要 |
| 2 | `/systems/{system_id}` | GET | 获取单个系统详情及各域最新审核概况 | 路径参数：`system_id` | 系统 ID、系统名称、可见材料域、最新审核摘要 |
| 3 | `/systems/{system_id}/domains/{domain}/review-summary` | GET | 获取指定系统和材料域的最新审核结果 | 路径参数：`system_id`、`domain` | 状态、检查项总数/通过/失败/预警数、均分、通过率、覆盖率、最新轮次 |
| 4 | `/systems/{system_id}/domains/{domain}/review-runs` | GET | 分页查询指定系统和材料域的历史审核轮次 | 路径参数：`system_id`、`domain`；查询参数：`offset`、`limit` | 轮次 ID/编号、审核类型、状态、检查项数、分数、通过率、覆盖率、创建时间 |
| 5 | `/systems/{system_id}/domains/{domain}/review-runs/{run_id}` | GET | 查询一个历史轮次概要 | 路径参数：`system_id`、`domain`、`run_id` | 单轮审核概要；服务端会校验轮次归属 |
| 6 | `/systems/{system_id}/domains/{domain}/review-runs/{run_id}/items` | GET | 分页查询该轮各检查项评分 | 路径参数：`system_id`、`domain`、`run_id`；查询参数：`offset`、`limit` | 检查项 ID/名称、分数、通过阈值、是否通过、评分等级、审核状态 |
| 7 | `/systems/{system_id}/domains/{domain}/assets/tables` | GET | 查询指定系统和材料域可读取的正式资产清单目录 | 路径参数：`system_id`、`domain` | 清单代码/名称、记录数、同步状态、来源轮次、可读字段代码/标签 |
| 8 | `/systems/{system_id}/domains/{domain}/assets/tables/{table_code}/records` | GET | 分页读取指定资产清单记录 | 路径参数：`system_id`、`domain`、`table_code`；查询参数：`offset`、`limit`；可选 `keyword` | 记录 ID、版本、来源轮次、来源 Sheet/行号、更新时间及字段值 |

以上路径均需拼接接口基础路径。例如，完整的系统清单接口为：

```text
http://<平台内网地址>:<端口>/api/integration/v1/systems
```

`review_domain` 和路径中的 `domain` 使用 `B`、`M`、`S` 或 `S-OS`。资产记录接口中的 `table_code` 应使用第 7 项接口返回的清单代码。关键词只匹配该清单允许对外读取的业务字段。

## 3. 调用示例

以下示例使用 PowerShell。将基础地址和端口替换为实际平台地址；调用电脑的来源 IP 必须位于平台授权的 CIDR 范围内。

### 3.1 安全输入凭证并查询系统

```powershell
$base = "http://<平台内网地址>:<端口>"

$secure = Read-Host "请输入平台提供的只读 Bearer 凭证" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $token = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
}

$headers = @{
    Authorization = "Bearer $token"
    Accept = "application/json"
}

$result = Invoke-RestMethod `
    -Method Get `
    -Uri "$base/api/integration/v1/systems?offset=0&limit=100" `
    -Headers $headers

$result.items | Select-Object system_id, system_name, review_domains
```

只查询 B 域系统时，在 URL 末尾增加 `&review_domain=B`：

```powershell
$result = Invoke-RestMethod `
    -Method Get `
    -Uri "$base/api/integration/v1/systems?offset=0&limit=100&review_domain=B" `
    -Headers $headers
```

### 3.2 查询指定系统最新评分

将 `12` 替换为系统清单返回的 `system_id`，并将 `B` 替换为要查询的材料域：

```powershell
$systemId = 12
$domain = "B"

$summary = Invoke-RestMethod `
    -Method Get `
    -Uri "$base/api/integration/v1/systems/$systemId/domains/$domain/review-summary" `
    -Headers $headers

$summary | Format-List
```

### 3.3 查询历史轮次及检查项

```powershell
$runs = Invoke-RestMethod `
    -Method Get `
    -Uri "$base/api/integration/v1/systems/$systemId/domains/$domain/review-runs?offset=0&limit=20" `
    -Headers $headers

$runs.items | Format-Table review_run_id, run_no, status, average_score, pass_rate, created_at
```

取一轮 ID 查询检查项：

```powershell
$runId = $runs.items[0].review_run_id
$items = Invoke-RestMethod `
    -Method Get `
    -Uri "$base/api/integration/v1/systems/$systemId/domains/$domain/review-runs/$runId/items?offset=0&limit=100" `
    -Headers $headers

$items.items | Format-Table item_name, score, pass_threshold, passed, score_level, review_status
```

### 3.4 查询资产清单和记录

先获取清单目录，再使用响应中的 `table_code` 查询记录：

```powershell
$tables = Invoke-RestMethod `
    -Method Get `
    -Uri "$base/api/integration/v1/systems/$systemId/domains/$domain/assets/tables" `
    -Headers $headers

$tables | ConvertTo-Json -Depth 8
```

```powershell
$tableCode = "<从清单目录响应中取得的 table_code>"
$records = Invoke-RestMethod `
    -Method Get `
    -Uri "$base/api/integration/v1/systems/$systemId/domains/$domain/assets/tables/$tableCode/records?offset=0&limit=100&keyword=Nginx" `
    -Headers $headers

$records | ConvertTo-Json -Depth 10
```

## 4. 错误处理

| HTTP 状态码 | 错误码示例 | 建议处理 |
|---:|---|---|
| 401 | `AUTH_REQUIRED` | 检查 Bearer 凭证是否正确，以及服务器是否已配置并重启。 |
| 403 | `AUTH_SERVICE_NETWORK`、`AUTH_SERVICE_SCOPE` | 检查来源 IP/CIDR；确认请求方法是 `GET`。 |
| 404 | `INTEGRATION_RESOURCE_NOT_FOUND` | 核对系统 ID、材料域和轮次 ID；接口也会用 404 隐藏未授权资源。 |
| 422 | `INTEGRATION_DOMAIN_INVALID` 或参数校验错误 | 修正材料域、分页参数或路径参数。 |
| 429 | `AUTH_RATE_LIMITED` | 等待 `Retry-After` 秒数后重试，并降低轮询频率。 |
| 503 | `ASSET_LEDGER_REQUIRES_POSTGRESQL`、`ASSET_LEDGER_SCHEMA_NOT_READY` | 资产台账服务未就绪；稍后重试或联系平台运维。 |

## 5. 数据范围与安全边界

- 仅可访问平台管理员配置的系统、材料域及调用来源网络。配置 `AUTH_REVIEW_READ_SYSTEM_IDS=*` 会开放所有系统，但不会绕过域、来源 IP/CIDR、Bearer 凭证、GET-only 或限流校验。
- 所有资源查询均执行范围校验；不应通过遍历系统 ID 或轮次 ID 探测未授权数据。
- 不通过本接口返回审核证据、材料原文、AI 理由/整改建议、联系人信息、主机账号、用户规划、数据库用户或证书私钥文件路径。
- 不要将真实凭证写入 URL、命令历史、代码仓库、工单或日志；HTTP 不加密凭证和响应数据。
