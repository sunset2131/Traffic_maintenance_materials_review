# 预审平台第三阶段：GOC 单点登录接入（2026-12-13）

> 状态：方案。本文只写第三阶段的目标、方案、风险与验收条件，不在此宣告任何完成情况；实施与验收以工作区代码、测试与回归记录为准。第一阶段服务契约见本库 `docs/superpowers/specs/2026-12-13-goc-auth-service-design.md`（已冻结，本阶段不改契约），第二阶段 Mock 环境见独立仓库 `10-goc-auth-service/docs/superpowers/plans/2026-12-13-mock-goc.md`。

## 一、背景与目标

平台现有登录为本地 admin 密码（`/api/auth/login`、`/api/auth/password` 与 `backend/scripts/manage_admin.py`）。第三阶段把登录方式整体切换为 GOC 门户单点登录：从 SMC 门户菜单进入 `/smc/` 回调，平台用 snc-token 换取身份并建立会话；密码登录全部退场。目标：

1. **唯一登录路径**：GOC 门户 → `/smc/?isAddShsncToken=true&snc-token=…` → 前端立即净化地址并发起 `POST /smc_api/auth/goc`；无 token 时凭既有会话恢复（`GET /smc_api/auth/session`）；两者皆失败不回退到任何本地登录。退出只退出本平台。
2. **GOC 交互收敛**：Linux Compose 引入独立 `goc-auth-service:1.0.0` 容器，走专用 `goc` 桥接网络与 backend 互通、不设宿主端口（非 `internal: true`，保留出站访问现场 GOC 的能力）；backend 固定 `POST /v1/auth/verify` 交给它校验，snc-token、调用方密钥、GOC 响应内容不扩散到其他组件。
3. **公共前缀与外置入口**：对外只暴露 `/smc/`（静态界面）与 `/smc_api/`（API）两个前缀，由外置 Nginx 转发；前端 Python 代理把 `/smc_api` 转内部 `/api`，原上传准入、证据预览、设置、内部机器鉴权能力原样保留。
4. **会话与数据**：新增 PostgreSQL `platform_auth.goc_sessions`（digest、username、display_name、user_id、expires_at），会话时长沿用 8 小时；换人先撤旧会话；Cookie HttpOnly、SameSite=Lax、Path=/smc_api，HTTPS 部署下加 Secure。
5. **身份简化**：所有 GOC 人员同权，无角色、无本地账号；原密码路由、管理脚本与本地 admin 身份从代码路径移除；历史数据不动。
6. **边界**：真实 GOC 联调待现场；AIOS 不在本阶段。

## 二、总体链路

```
SMC 门户
  │ 303 → https://<入口>/smc/?isAddShsncToken=true&snc-token=…
  ▼
外置 Nginx（唯一对外入口，TLS 终结，日志无查询串；Host/Origin 校验在前端代理与 backend）
  ├── /smc/      → 前端容器：静态 SPA（base /smc/）
  └── /smc_api/  → 前端容器：Python 代理改写为内部 /api → backend:8000
                        │ POST http://goc-auth:8000/v1/auth/verify（Bearer 平台密钥）
                        ▼
                  goc-auth 容器（goc-auth-service:1.0.0，专用 goc 桥接网络，无宿主端口）
                        │ GET <GOC_VERIFY_URL>?token=…
                        ▼
                  真实 GOC（现场联调阶段接入）
```

## 三、实施方案

### 3.1 Compose 与 goc-auth 服务（专用 goc 桥接，无宿主端口）

- `deploy/compose.yaml` 新增 `goc-auth` 服务：镜像 `goc-auth-service:1.0.0` 由独立仓库 `10-goc-auth-service` 离线构建或导入（平台不构建、不复制源码），沿用其内置 HEALTHCHECK（`/health/ready`）与非 root 运行；不设 `ports`，仅加入与 backend 互通的专用 `goc` 桥接网络（compose 定义 `goc: {}`，非 `internal: true`——出站访问现场 GOC 依赖该网络的 NAT 通路），不进 ingress；复用平台 `read_only`/`cap_drop`/`no-new-privileges` 基线。
- 服务侧环境：`GOC_CLIENT_TOKENS` 仅登记平台一名调用方（`review`）；`GOC_VERIFY_URL` 为完整 GOC findUserByToken 校验地址（compose 必填，env 模板留空待现场填写，本阶段验收指向第二阶段 Mock）；`GOC_VERIFY_TIMEOUT` 固定 5 秒。
- backend 注入 `GOC_AUTH_SERVICE_URL=http://goc-auth:8000` 与 `GOC_AUTH_CLIENT_KEY`（与服务端同一密钥值；前端、文档服务等不得获得）。`deploy/init_env.py` 与 env 模板补齐新参数，密钥首次安装时随机生成、写入私有 env 文件（0600），不进代码库、不写日志。

### 3.2 外置 Nginx 入口

- 外置入口即现场门户 Nginx：平台交付的是 `deploy/nginx-goc.conf` include 片段（并入外置 GOC server 块），compose 内不再另起 Nginx 服务；TLS 由外置 Nginx 终结。平台侧以 `TLS_ENABLED=false` 的 HTTP 监听运行并发布本机端口（`PUBLISH_ADDRESS` 默认仅 127.0.0.1），`FRONTEND_BEHIND_PROXY=true` 时前端校验强制要求 HTTP 监听，片段反代指向该端口。
- 前缀转发：片段只匹配 `^/smc(?:_api)?(?:/|$)`——`/smc/` → 前端静态、`/smc_api/` → 前端代理（内部改写为 `/api`）；其余路径不经此片段转发，内部 `/api` 前缀不对外暴露。片段按上传与流式语义关闭请求/响应缓冲、不限请求体大小、读超时 600 秒，并把 `Referer` 置空透传。
- 受信跳位「Nginx → 前端 → backend」：`NGINX_TRUSTED_CIDRS` 显式写入前端 `SETTINGS_TRUSTED_PROXY_CIDRS`（不依赖缺省回环），backend 侧由 compose 固定为前端容器地址（ingress 网段 .6/32）；`FRONTEND_BEHIND_PROXY=true` 时前端仅采纳受信入口的单跳 `X-Forwarded-For`/`X-Forwarded-Proto`，沿用 `proxy_client_address`/`proxy_authority` 的逐跳取值语义。来源网段放行（allow/deny）由现场入口自行配置，不在平台片段内。
- Host/Origin 校验在前端代理与 backend 承担：behind-proxy 时前端要求 authority 等于 `PUBLIC_ORIGIN` 且 `X-Forwarded-For` 为合法单地址（否则 400）；backend 对非安全方法及携带 Origin 的请求校验 Origin 匹配（403 `AUTH_ORIGIN_FORBIDDEN`），网段外集成调用 403 `AUTH_SERVICE_NETWORK`。
- 关闭查询日志：片段对该 location 直接 `access_log off`（错误日志仅 crit 级）；前端 Python 服务的访问日志只记 path、不含查询串。原因：snc-token 随回调进入 URL 查询串，任何含 `$request`/`$args` 的日志都会落 token。

### 3.3 前端 Python 代理与静态托管（backend/frontend_server.py）

- 新增 `/smc_api` 前缀路由：在代理入口一次性把 `/smc_api/…` 改写为内部 `/api/…` 后复用现有 `proxy_api` 实现，以下能力因此原样保留——大文件上传准入（`POST /api/upload-admissions`、`X-Upload-Admission` 请求头、完成后 `DELETE` 释放）、上传空闲超时与客户端断连语义（499 与错误码）、证据预览/对比/Markdown 的可取消流、文档工具测试可取消、`x-settings-client`/`x-settings-authority` 内部机器鉴权头与设置准入 CIDR 判定、`X-Request-ID` 生成与透传、超时/连接失败错误码与状态映射。
- `/smc/` 静态托管：vite 构建 base 为 `/smc/`，`check_frontend_build` 的入口资产校验按 `/smc/` 前缀解析；settings 页由 `/smc/settings` 提供（原 `/settings` 路由并存）；`/smc_api` 上游 `Location` 头由 `/api/…` 同步改写为 `/smc_api/…`。
- backend 对 `/api` 的全部路由、认证中间件与机器凭证（台账 Bearer、只读集成 Bearer + CIDR）不变，仍只在内部网络可达。

### 3.4 前端 SPA 登录流（frontend/）

- **早期提取**：在应用挂载与任何网络请求之前（入口 HTML 内联脚本或最前模块）解析 URL 中的 `snc-token` 或 `snc_token`（两种参数名都识别，兼容 Mock 与现场差异）；解析到后立即 `history.replaceState` 清理地址栏，不留可分享、可入浏览器历史的带 token URL。
- **no-referrer**：入口 HTML 声明 `Referrer-Policy: no-referrer`，防止带 token 的 URL 经 Referer 外泄；页面内子资源与后续跳转不携带来源。
- **不入存储**：token 不写 cookie/localStorage/sessionStorage，不进任何前端日志，也不发往平台接口以外的地址。
- **登录时序**：有 token 优先——`POST /smc_api/auth/goc`，请求体恰为 `{"snc_token": …}`；token 缺失时 `GET /smc_api/auth/session` 恢复既有会话；两者都失败即呈现「请从 GOC 菜单重新进入」，不回退到密码登录，不做任何本地兜底。
- **退出**：`POST /smc_api/auth/logout` 仅清除本平台会话（服务端 digest 行与本平台 Cookie），不触碰 SMC 门户状态（平台本就不持有门户会话）。

### 3.5 后端会话、数据与移除项

- `POST /api/auth/goc`：请求体严格校验（仅一个 `snc_token` 字段、16KiB 上限、UTF-8 ≤8192 字节、可打印且无空白，违规分别 415/413/400）；处理顺序为**先撤旧会话再校验**——把当前 Cookie 对应会话（如有）删除并独立提交，换人时旧身份立即失效、校验失败也不会复活；随后按地址限速并调用 `verify_snc_token`；成功签发 8 小时会话并写 Cookie；失败按错误映射返回，且同时写 Cookie 清理头。
- `verify_snc_token`（`backend/services/authentication.py`）：固定 `POST <GOC_AUTH_SERVICE_URL>/v1/auth/verify`，`Authorization: Bearer <平台密钥>`；总时限 8 秒、单次尝试、不跟随重定向、`trust_env=False`、响应体 ≤256KiB 且未压缩；只接受恰好 `user_id`/`username`/`display_name` 三字段（`user_id` 可为 null）。错误映射：服务 401/503 → 平台 503 `AUTH_UNAVAILABLE`；服务 403 `GOC_TOKEN_INVALID` → 平台 401；502/504/解析异常分别归 `GOC_UNAVAILABLE`/`GOC_TIMEOUT`/`GOC_BAD_RESPONSE`；任何一步不回显 token、密钥或上游响应内容。
- 新表 `platform_auth.goc_sessions`：`digest`（token 的 SHA-256，主键）、`username`、`display_name`、`user_id`（可空）、`expires_at`（时区时间戳），迁移 `backend/migrations/versions/20261213_01_goc_sessions.py`；过期行在签发时清理；会话时长沿用 8 小时。会话只存上述最小身份字段，所有 GOC 人员同权，无角色字段。
- 会话 Cookie：`goc_review_session`，属性 HttpOnly、SameSite=Lax、Path=/smc_api，HTTPS 部署下加 Secure；`GET /api/auth/session` 返回 `{state, username, display_name, user_id}` 供界面显示，匿名返回 `{"state":"anonymous"}`。
- **移除项**：`/api/auth/login`、`/api/auth/password` 路由与密码校验/改密逻辑、`backend/scripts/manage_admin.py`、本地 admin 账户与初始密码、`must_change_password` 受限会话路径及 `AUTH_PASSWORD_CHANGE_REQUIRED` 语义；相关测试矩阵同步重写。**历史数据不动**：既有账号与旧会话表数据不迁移、不清理、不删除数据库对象，仅代码不再读写。
- 登录相关文档同步：`docs/login-authentication.md`、`deploy/README.md`、`deploy/operations.md` 中的密码初始化/改密/activate 流程替换为门户进入说明。

### 3.6 配置与部署要点

| 参数 | 位置 | 说明 |
| --- | --- | --- |
| `GOC_AUTH_SERVICE_URL` / `GOC_AUTH_CLIENT_KEY` | backend env | 固定服务地址与平台调用方密钥 |
| `GOC_CLIENT_TOKENS` / `GOC_VERIFY_URL` / `GOC_VERIFY_TIMEOUT` | goc-auth env | 服务侧配置；`GOC_VERIFY_URL` 现场提供 |
| `PUBLIC_ORIGIN` / `PUBLISH_ADDRESS` / `TLS_ENABLED` | env 模板 | 入口地址与监听形态；外置 Nginx 模式下 `TLS_ENABLED=false`，证书归现场入口 |
| `FRONTEND_BEHIND_PROXY` / `NGINX_TRUSTED_CIDRS` | env 模板 | 外置入口开关与受信网段（写入前端 `SETTINGS_TRUSTED_PROXY_CIDRS`） |
| `SETTINGS_TRUSTED_PROXY_CIDRS` | 前端、backend env | 前端侧取 `NGINX_TRUSTED_CIDRS`，backend 侧由 compose 固定为前端容器地址（ingress 网段 .6/32） |
| `SETTINGS_ALLOWED_ORIGINS`、`SETTINGS_ALLOWED_CLIENT_CIDRS`、台账/集成凭证 | 维持现有语义 | 不因接入改变 |

部署顺序沿用「迁移 → 启动 → 探针 → 脚本回归」：`manage_database.py upgrade` 建 `goc_sessions`；`up --wait` 等 backend 与 goc-auth healthy；`deploy/check_goc_stack.py` 在一次性 Compose 项目内回归完整 HTTP 流程（见验收 2）；不再有 admin 初始化与 activate 步骤。

## 四、风险与对策

| 风险 | 影响 | 对策 |
| --- | --- | --- |
| 门户回调参数形态与 Mock 不一致（参数名、大小写、`isAddShsncToken` 语义） | 登录失败 | 前端同时识别 `snc-token`/`snc_token`；现场出入仅调提取与映射，不改第一阶段契约；字段级疑问按 spec「现场待核实」清单核对 |
| snc-token 泄漏面：URL 查询串、浏览器历史、Referer、各层访问日志 | 令牌被第三方在有效窗口内复用 | 立即 replaceState、no-referrer、不入存储；Nginx 与 Python 服务关闭查询日志；GOC 侧 `GET ?token=` 的日志暴露无法单方消除（已列入现场待核实） |
| 受信跳位切换后来源判定失真（伪造 XFF、CIDR 配错） | 限速、设置准入、内部机器鉴权被绕过或误伤 | trusted CIDRs 全部显式赋值；验收覆盖伪造 XFF、非受信来源与受信链逐跳取值 |
| `/smc_api` 改写遗漏破坏上传准入、证据流 | 原能力退化 | 改写只在代理入口做一次，其余复用现有实现；按现有代理用例全量回归（含断连、超时、admission 释放） |
| Cookie Path 与站点路径调整不同步 | 会话丢失或 Cookie 外溢 | Cookie Path 固定 `/smc_api` 并列入验收断言；路径调整必须同步 `COOKIE_PATH` |
| 非 Compose 形态（Windows 原生启动器）没有 goc-auth 服务 | 本机形态无法登录 | 本阶段按 Linux Compose 验收；其他形态显式声明为不受支持，不做伪装兼容 |
| goc-auth 或 GOC 故障 | 新登录与会话校验失败 | 会话读取不出站，已有会话不受影响；错误分层文案明确；服务无状态，故障恢复后无需数据修复 |
| 门户批量进入或反复刷新回调 | 登录限速误伤 | 登录按地址限速并保留 Retry-After；回调 token 一次性，刷新无 token 时走 session 恢复 |

## 五、验收条件

1. **部署与网络**：`docker compose config` 中 `goc-auth` 无 `ports`、仅加入专用 `goc` 网络（非 ingress、非 internal）；服务端口只发布到本机回环与容器网络，对外仅经外置 Nginx 入口；backend 与 goc-auth 探针 healthy。
2. **脚本化回归（`deploy/check_goc_stack.py`）**：在一次性 Linux Compose 项目（随机项目名与 ingress 网段，不继承宿主数据库 URL 与凭证）内完成——临时 PostgreSQL 15（tmpfs、随机口令）加 `manage_database.py upgrade` 迁移重放；自签 TLS 证书与 edge Nginx（共享前端网络命名空间，`listen 9443 ssl` 并 include `deploy/nginx-goc.conf`，另做 `nginx -t`）；构建第二阶段 Mock 并把 `MOCK_APP_URL` 指向平台 `/smc/` 回调（Mock 仅允许回环回调，全链路在同一宿主），`GOC_VERIFY_URL` 指向 Mock 校验端点。脚本 HTTP 客户端（CookieJar、禁随重定向）覆盖：`/smc_api/health` 等待；匿名会话与 `/smc_api/systems` 401；`/smc/settings` 页与 `/smc/assets/` 构建产物；alice/bob 登录且身份正确；换人登录旧 Cookie 立即 401；无 token 走会话恢复；`invalid`/`expired` → 401 `GOC_TOKEN_INVALID`、`malformed` → 502 `GOC_BAD_RESPONSE`、`unavailable` → 502 `GOC_UNAVAILABLE`、`timeout` → 504 `GOC_TIMEOUT`；`/smc_api/auth/login` 与 `/smc_api/auth/password` 返回 404；退出后回到匿名；Cookie 含 `Secure`/`HttpOnly`/`SameSite=Lax`/`Path=/smc_api`；响应头 `Referrer-Policy: no-referrer`；compose 日志无 snc-token、token 值与数据库口令。**该回归是脚本客户端对 Mock 的 HTTP 层模拟，不宣称浏览器交互验收，也不宣称真实 GOC 验收**——浏览器行为与真实 GOC 现场联调另行执行。
3. **前端行为**：入口脚本在挂载与任何业务请求前解析 `snc-token`/`snc_token` 并立即 `history.replaceState` 净化地址；token 不入 cookie/storage、不发往平台以外地址；无 token 且无会话时只呈现「请从 GOC 菜单重新进入」，无任何密码输入界面；`GET /smc_api/auth/session` 匿名返回 `{"state":"anonymous"}`。脚本回归覆盖服务端可观测部分（`Referrer-Policy: no-referrer`、无密码路由 404、匿名会话）；地址栏、storage 与 Referer 的浏览器行为现场人工核对。
4. **会话与数据**：Cookie 属性精确为 `HttpOnly; SameSite=Lax; Path=/smc_api`（HTTPS 下含 `Secure`），脚本已断言；会话 8 小时过期后返回 401；数据库仅新增 `platform_auth.goc_sessions` 表与过期索引，既有表数据升级前后比对不变，迁移 up/down 可重放——过期、数据比对与 down 属部署核对，不属脚本回归。
5. **安全与日志**：Nginx、前端、backend、goc-auth 各层日志无 snc_token、平台密钥、Set-Cookie 值（compose 日志列入脚本断言）；错误响应不回显请求内容；Origin 不符与网段外集成调用 403（前端 Host/authority 不符 400）；伪造 `X-Forwarded-For` 不改变来源判定。
6. **原能力保留**：上传准入与断连释放、证据预览/对比/Markdown、设置页与内部机器鉴权、台账与只读集成凭证全部回归通过；`/api` 原前缀不再对外暴露。
7. **移除项核查**：代码中无 `/api/auth/login`、`/api/auth/password` 与 `manage_admin.py` 的残留引用；部署文档不再出现 admin 初始化/改密步骤；相关测试更新并通过。
8. **边界确认**：`GOC_VERIFY_URL` 未指向真实 GOC（本阶段指向 Mock 或留空待填）；真实 GOC 现场联调按第一阶段 spec「现场待核实」清单另行执行；AIOS 不在本阶段。

## 六、边界与里程碑

- **顺序**：后端会话与迁移 → 前端代理与 SPA → Nginx 与 Compose → `check_goc_stack.py` 脚本回归 → 全量验收。每步完成情况以测试与回归记录为准，本文不承担完成宣告。
- **不做**：真实 GOC 联调与切换（现场）、AIOS、角色/权限模型、历史数据迁移、Windows 原生形态登录支持、第一阶段契约变更。
- **现场切换时**：仅需替换 `GOC_VERIFY_URL`、在门户登记平台回调地址、逐项核对 spec 中字段级待核实项；平台代码与契约不变。
