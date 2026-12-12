# GOC 单点登录运维

平台登录统一走 GOC 门户单点：从 GOC 菜单进入平台，用门户附带的 snc-token 换取 8 小时平台会话。平台不提供本地密码登录，也不维护本地账号和角色；账号与权限以 GOC 为准，所有 GOC 用户在本平台拥有相同权限。

## 登录流程

1. **菜单进入。** 在 GOC 门户把平台应用地址登记为 `{PUBLIC_ORIGIN}/smc/?isAddShsncToken=true`。用户点击菜单时，门户把 snc-token 追加到该网址，平台同时识别 `snc-token` 与 `snc_token` 两种参数名。门户侧的实际追加方式与字段以现场联调为准，联调前按独立验证服务的 Mock 门户约定核对。
2. **地址净化。** 入口令牌会短暂出现在浏览器地址栏。页面脚本在任何业务请求发出前读取网址中的 token，随即用 `history.replaceState` 移除 `snc-token`、`snc_token`、`isAddShsncToken`，保留其余参数和 hash；清理失败时页面停在受阻提示，不拿该 token 换登，并结束当前平台会话。入口声明 `no-referrer`，token 不写入本地存储或平台日志；浏览器历史是否留有旧地址取决于浏览器行为，不承诺绝对无痕。
3. **换取会话。** 前端把 token 放进 `POST /smc_api/auth/goc` 请求体（token 只在请求体中，不拼网址）。后端用专用调用密钥向 goc-auth-service 发起校验，成功后签发随机的平台会话 Cookie：`HttpOnly`、`SameSite=Lax`、路径 `/smc_api`，HTTPS 入口加 `Secure`，有效期 8 小时。数据库 `platform_auth.goc_sessions` 只保存该会话 Cookie 的 SHA-256 摘要、`user_id`、`username`、`display_name` 三个身份字段和到期时间，从不保存 GOC snc-token 或其摘要；日志不记录 token。
4. **会话恢复。** 无 token 打开平台时，凭既有会话恢复登录（`GET /smc_api/auth/session`）。token 与会话都失败时，页面提示「请从 GOC 菜单重新进入本平台」，不出现任何密码输入界面，也没有本地兜底登录。

## 会话行为

- **时长。** 会话有效期 8 小时，到期或失效后接口返回 401，页面提示从 GOC 菜单重新进入。
- **换登撤旧。** 已登录时再次从 GOC 菜单进入（同一人重进或换了人），平台先撤销当前会话，再换取新会话。换取失败不会恢复旧会话或旧身份，必须重新从菜单进入。
- **退出仅本平台。** 工作台右上角「退出本平台」只删除当前平台会话和 Cookie，不影响 GOC 门户的登录状态；再次使用从 GOC 菜单进入。退出和换登不取消已入队的审核任务。
- **全员同权。** 会话只保存 `user_id`、`username`、`display_name` 三个最小身份字段，无角色或本地账号。用户的停用与权限控制都在 GOC 侧完成；原 `/api/auth/login`、`/api/auth/password` 路由和密码重置脚本已随本版移除。

## 密钥与账号边界

平台各服务凭证相互独立，互不复用，不随会话分发：

| 凭证 | 用途 |
| --- | --- |
| `GOC_AUTH_CLIENT_KEY` | 平台调用 goc-auth-service 的专用密钥，与服务端 `GOC_CLIENT_TOKENS` 登记同值。前端容器、文档服务和其他调用方不得获得。 |
| `DOCUMENT_SERVICE_DEFAULT_TOKEN` | 平台调用通用文档解析服务的凭证。 |
| `SETTINGS_ENCRYPTION_KEY` | 加密网页保存的 API Key、Token 和邮件密码。 |
| `AUTH_ASSET_LEDGER_TOKEN`、`AUTH_REVIEW_READ_TOKENS` | 外部程序调用台账与只读集成接口的机器凭证，与 GOC 会话无关。 |

GOC 用户账号不是服务凭证。外部程序不得借用 GOC 会话或平台 Cookie；集成接入按各接口的机器凭证办理，见[纳管审核数据只读集成接口](review-data-integration.md)。

## 探针、限流与日志

- `GET /api/health` 无会话可用，供探针使用（经外部入口访问时为 `/smc_api/health`）。`/docs`、`/redoc`、`/openapi.json` 需平台会话，避免匿名探测接口结构。浏览器写请求须与页面同源。
- 换取会话接口 `/smc_api/auth/goc` 按来源地址限速，每分钟 120 次，超限返回 429 并带 `Retry-After`；批量刷新回调或门户重试时应留意该限制。
- 平台与 goc-auth-service 的日志均不记录 snc_token、调用密钥、Cookie 或上游响应内容；错误响应不回显请求内容。请求 ID 由各服务独立生成，端到端不保证同一个 ID；排查时按服务分别取各自的 `X-Request-ID` 关联，goc-auth-service 每个响应都返回它自己生成的该头。
- snc-token 随菜单回调进入 URL 查询串。外部 Nginx 必须按[外部 Nginx 统一入口](../deploy/operations.md#外部-nginx-统一入口)转发 `/smc/` 与 `/smc_api/`，并对这两个前缀关闭访问日志（`nginx-goc.conf` 已含 `access_log off`），避免查询串写入日志。goc-auth-service 对真实 GOC 的出站校验为 `GET <GOC_VERIFY_URL>?token=<URL 编码的 snc-token>`，真实 GOC 的端点形态与该出站链路上代理/APM 的日志脱敏需现场联调确认。

## 内网 HTTP 与代理

浏览器可直接使用平台的内网 HTTP 地址，HTTP 会话适合本机或可信内网。由外部 Nginx 统一入口并终结 TLS 时，平台保持 `TLS_ENABLED=false` 并设置 `FRONTEND_BEHIND_PROXY=true`；`NGINX_TRUSTED_CIDRS` 填外部 Nginx 实际出口地址的精确网段，不要填宽网段，否则伪造的 `X-Forwarded-For` 会影响来源判定与限速。`PUBLIC_ORIGIN` 填浏览器实际访问的来源，不带路径；Nginx 透传 `Host`（含端口），平台按 `PUBLIC_ORIGIN` 校验请求来源。具体配置见[外部 Nginx 统一入口](../deploy/operations.md#外部-nginx-统一入口)。

不使用外部 Nginx 时不要设置 `FRONTEND_BEHIND_PROXY`，直接使用部署配置里的 8080/8443 入口。

## 台账接口

浏览器台账操作使用平台会话。外部程序如需 HTTP 对接，可在服务器启动环境配置 `AUTH_ASSET_LEDGER_TOKEN`，使用至少 32 字符的随机值。配置缺省时关闭此入口。调用方通过 HTTPS 发送 `Authorization: Bearer <凭证>`。凭证仅用于台账目录、清单、记录、历史和同步状态查询，以及记录新增、修改和逻辑失效。轮换时更新该环境变量并重启服务。直接连接 PostgreSQL 的调用继续使用既有数据库角色。

如外部应用只需读取审核评分与资产数据，使用独立的 `AUTH_REVIEW_READ_*` 只读集成配置，按系统、材料域和调用来源 CIDR 限定；不得复用 GOC 平台会话或 `AUTH_ASSET_LEDGER_TOKEN`。具体配置及接口见[纳管审核数据只读集成接口](review-data-integration.md)。

开发和联调环境的浏览器也应通过同源 `/smc_api` 入口请求接口。服务启动、审核入队和现有文档工具的依赖检查按主项目流程执行。
