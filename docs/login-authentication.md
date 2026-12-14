# GOC 单点登录运维

> **版本边界（R3 开发态）**：本页描述 R3 行为。R3 目前只在本地隔离环境用双模拟（模拟 GOC 门户、模拟 AIOS）验证软件行为；真实 GOC、真实 AIOS、现场 Nginx 与 PostgreSQL 均未验收，本地结果不构成正式交付，不宣称真实现场通过。真实 GOC 的回调参数、响应字段与业务码以现场联调为准。部署与升级操作见 [R3 部署指南](../deploy/README.md) 与 [容器运维](../deploy/operations.md)；已交付的 R2 旧包按其随包手册维护，不按本页操作。

平台登录统一走 GOC 门户单点：从 GOC 菜单进入平台，用门户附带的 snc-token 换取 8 小时平台会话。平台不提供本地密码登录，也不维护本地账号和角色；账号与权限以 GOC 为准，所有 GOC 用户在本平台拥有相同权限。R3 起，验票成功后按登录名自动建立或复用长期用户档案，同一登录名再次登录沿用原档案。

## 登录流程

1. **菜单进入。** 在 GOC 门户把平台应用地址登记为 `{PUBLIC_ORIGIN}/smc/?isAddShsncToken=true`。用户点击菜单时，门户把 snc-token 追加到该网址，平台同时识别 `snc-token` 与 `snc_token` 两种参数名。门户侧的实际追加方式与字段以现场联调为准，联调前按独立验证服务的 Mock 门户约定核对。
2. **地址净化。** 入口令牌会短暂出现在浏览器地址栏。页面脚本在任何业务请求发出前读取网址中的 token，随即用 `history.replaceState` 移除 `snc-token`、`snc_token`、`isAddShsncToken`，保留其余参数和 hash；清理失败时页面停在受阻提示，不拿该 token 换登，并结束当前平台会话。入口声明 `no-referrer`，token 不写入本地存储或平台日志；浏览器历史是否留有旧地址取决于浏览器行为，不承诺绝对无痕。
3. **验票并建档换会话。** 前端把 token 放进 `POST /smc_api/auth/goc` 请求体（token 只在请求体中，不拼网址）。后端先在独立事务里撤销旧会话（换取失败不得恢复旧身份），再用专用调用密钥向 goc-auth-service 发起校验；校验成功后在同一个数据库事务里按登录名自动建档或复用档案，并签发随机的平台会话 Cookie：`HttpOnly`、`SameSite=Lax`、路径 `/smc_api`，HTTPS 入口加 `Secure`，有效期 8 小时。数据库 `platform_auth.goc_sessions` 只保存该会话 Cookie 的 SHA-256 摘要、`user_id`、`username`、`display_name` 三个身份字段、到期时间和非认证上传恢复标识，从不保存 GOC snc-token 或其摘要；日志不记录 token。签发与会话查询成功的响应带 `X-Upload-Session-Tag` 请求头。
4. **会话恢复。** 无 token 打开平台时，凭既有会话恢复登录（`GET /smc_api/auth/session`）。token 与会话都失败时，页面提示「请从 GOC 菜单重新进入本平台」，不出现任何密码输入界面，也没有本地兜底登录。

## 自动建档与身份冲突

- 档案表 `platform_auth.goc_users` 只保存登录名（去首尾空白后精确匹配、唯一）、可空且唯一的上游 `userId`、显示名、建档与最近登录时间；不建密码、角色或票据列。同一登录名再次登录复用原档案；档案尚未绑定 ID 且本次带来未占用的 `userId` 时补绑，并撤销该档案补绑前建立的会话。数据库为本地用户分配稳定主键，平台会话通过非空外键关联档案。
- 同名但上游 ID 与已绑定值不同、或不同名撞上已被占用的 ID 时，验票后拒绝登录并返回 `409 GOC_IDENTITY_CONFLICT`，提示联系现场核实账号；不暴露另一用户资料，也不按显示名自动合并档案。历史 `admin` 账号经 GOC 验票后只获得普通平台权限，没有额外角色。
- 若现场 GOC 始终不返回 `userId`，系统只按登录名识别人员；用户名是否稳定、会不会重新分配须由现场核实，规则确认前不放宽限制。
- 换登流程保持先撤销旧会话再验票。验票成功才在短事务中建档并写会话；写入失败回滚本次档案和会话，返回安全错误，先前撤销不回滚。身份冲突只影响本次登录，不影响其他用户会话。

## 会话行为

- **时长。** 会话有效期 8 小时，到期或失效后接口返回 401，页面提示从 GOC 菜单重新进入。
- **换登撤旧。** 已登录时再次从 GOC 菜单进入（同一人重进或换了人），平台先撤销当前会话，再换取新会话。换取失败不会恢复旧会话或旧身份，必须重新从菜单进入。
- **退出仅本平台。** 工作台右上角「退出本平台」只删除当前平台会话和 Cookie，不影响 GOC 门户的登录状态；再次使用从 GOC 菜单进入。退出和换登不取消已入队的审核任务。
- **上传恢复标识。** 登录与会话查询成功时返回随平台会话生成的随机非认证标识 `X-Upload-Session-Tag`，存入会话行，只用于配对上传恢复记录，不参与认证。发起上传、内容流式上传、补查、确认与取消可携带非认证请求头 `X-Expected-Upload-Session`，值为记录创建时冻结的会话标识；服务端把头内全部值与当前会话标识核对，会话无标识、头重复、头值为空或值不一致一律拒绝为 `409 UPLOAD_SESSION_CHANGED`。该 409 只终止上传相关请求，不撤销现有登录，会话查询等其余接口不受影响。换人或换登失败广播失效后，旧标签页只终止本地传输并清除旧记录，不再查询、确认或取消原会话的上传。
- **全员同权。** 会话只保存最小身份字段，无角色或本地账号；档案与会话分离，档案不授权。用户的停用与权限控制都在 GOC 侧完成；原 `/api/auth/login`、`/api/auth/password` 路由和密码重置脚本已随本版移除。

## 密钥与账号边界

平台各服务凭证相互独立，互不复用，不随会话分发：

| 凭证 | 用途 |
| --- | --- |
| `GOC_AUTH_CLIENT_KEY` | 平台调用 goc-auth-service 的专用密钥，与服务端 `GOC_CLIENT_TOKENS` 登记同值。前端容器、文档服务、AIOS 适配器和其他调用方不得获得。 |
| `AIOS_CLIENT_KEY` | 平台后端调用 aios-adapter 的内部服务密钥，与 GOC、数据库、文档服务和设置加密密钥相互独立。适配器以此核对调用方。 |
| `AIOS_SDK_API_KEY` | 现场签发给适配器访问 AIOS 的 SDK 密钥，只保存在适配器容器，不出现在平台后端、网页或日志。 |
| `DOCUMENT_SERVICE_DEFAULT_TOKEN` | 平台调用通用文档解析服务的凭证。 |
| `SETTINGS_ENCRYPTION_KEY` | 加密网页保存的 API Key、Token 和邮件密码。 |
| `AUTH_ASSET_LEDGER_TOKEN`、`AUTH_REVIEW_READ_TOKENS` | 外部程序调用台账与只读集成接口的机器凭证，与 GOC 会话无关。 |

GOC 用户账号不是服务凭证。外部程序不得借用 GOC 会话或平台 Cookie；集成接入按各接口的机器凭证办理，见[纳管审核数据只读集成接口](review-data-integration.md)。

R3 安装器生成设置加密、文档服务、GOC 调用、AIOS 内部调用四把相互独立的内部密钥；升级沿用原值。密钥由安装器写入包外私有配置，不出现在日志、反馈、网页或安装输出中。

## 探针、限流与日志

- `GET /api/health` 无会话可用，供探针使用（经外部入口访问时为 `/smc_api/health`）。`/docs`、`/redoc`、`/openapi.json` 需平台会话，避免匿名探测接口结构。浏览器写请求须与页面同源。
- **升级受限模式。** 安装器 `--upgrade` 以 `REVIEW_ACTIVATION_MODE=restricted` 启动：除 `GET /` 与 `/api/health` 外一律返回 503 `UPGRADE_RESTRICTED`，健康响应带 `"mode":"restricted"`。该模式下任务恢复、过期清理、台账同步、摘要、通知和历史补算全部暂停，只开放健康检查与受控核验；核验完成后由同一安装器 `--activate` 显式开放业务，重新从 GOC 菜单登录。探针不触发真实 GOC 校验，也不触发任何 AIOS 推理。
- 换取会话接口 `/smc_api/auth/goc` 按来源地址限速，每分钟 120 次，超限返回 429 并带 `Retry-After`；批量刷新回调或门户重试时应留意该限制。
- 平台与 goc-auth-service 的日志均不记录 snc_token、调用密钥、Cookie 或上游响应内容；错误响应不回显请求内容。请求 ID 由各服务独立生成，端到端不保证同一个 ID；排查时按服务分别取各自的 `X-Request-ID` 关联，goc-auth-service 每个响应都返回它自己生成的该头。查看健康状态与日志的方法见[容器运维](../deploy/operations.md#健康与脱敏日志)。
- snc-token 随菜单回调进入 URL 查询串。外部 Nginx 必须转发 `/smc/` 与 `/smc_api/` 两个前缀，并对这两个前缀关闭访问日志（随包 `nginx-goc.conf` 已含 `access_log off`），避免查询串写入日志。goc-auth-service 对真实 GOC 的出站校验为 `GET <GOC_VERIFY_URL>?token=<URL 编码的 snc-token>`，真实 GOC 的端点形态与该出站链路上代理/APM 的日志脱敏需现场联调确认。

## 内网 HTTP 与代理

R3 交付形态下，浏览器经现场同机 Nginx 以 HTTPS 访问，Nginx 以 HTTP 转发到平台固定的回环发布口 `127.0.0.1:8080`；平台自身不出 TLS，也不对网开放。安装器固定写入 `TLS_ENABLED=false`、`FRONTEND_BEHIND_PROXY=true` 与 `PUBLISH_ADDRESS=127.0.0.1`。`NGINX_TRUSTED_CIDRS` 填前端容器实际看到的 Nginx 出口地址的精确网段：同机 Nginx 经宿主端口转发时通常为编排 ingress 网段网关（默认编排示例 `172.30.249.1/32`），独立 Nginx 主机填该机地址加 `/32`；填宽网段会让伪造的 `X-Forwarded-For` 生效，影响来源判定与限速。`PUBLIC_ORIGIN` 填浏览器实际访问的 HTTPS 源，不带路径；Nginx 透传 `Host`（含端口），平台按 `PUBLIC_ORIGIN` 校验请求来源。具体配置见[R3 部署指南](../deploy/README.md)。

本地开发不使用外部 Nginx 时，不要设置 `FRONTEND_BEHIND_PROXY`，直接使用部署配置里的 HTTP/HTTPS 入口。开发和联调环境的浏览器也应通过同源 `/smc_api` 入口请求接口；服务启动、审核入队和现有文档工具的依赖检查按主项目流程执行。

## 台账接口

浏览器台账操作使用平台会话。外部程序如需 HTTP 对接，可在服务器启动环境配置 `AUTH_ASSET_LEDGER_TOKEN`，使用至少 32 字符的随机值。配置缺省时关闭此入口。调用方通过 HTTPS 发送 `Authorization: Bearer <凭证>`。凭证仅用于台账目录、清单、记录、历史和同步状态查询，以及记录新增、修改和逻辑失效。轮换时更新该环境变量并重启服务。直接连接 PostgreSQL 的调用继续使用既有数据库角色。

如外部应用只需读取审核评分与资产数据，使用独立的 `AUTH_REVIEW_READ_*` 只读集成配置，按系统、材料域和调用来源 CIDR 限定；不得复用 GOC 平台会话或 `AUTH_ASSET_LEDGER_TOKEN`。具体配置及接口见[纳管审核数据只读集成接口](review-data-integration.md)。
