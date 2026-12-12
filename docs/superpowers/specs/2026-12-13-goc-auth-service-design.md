# GOC 鉴权独立服务设计（第一阶段基线）

状态：方案已冻结。本文档为第一阶段精炼可验收基线：只描述独立项目 `D:/All/xinju/AI/10-goc-auth-service` 的 GOC snc-token 校验服务，实现与测试以下述口径为准。涉及真实 GOC 的字段细节现场待核实（见文末），不阻塞本阶段验收。实现发生在独立项目中，本仓库只保留本设计文档，不改产品代码。

## 背景与目标

第一阶段开始前，本地预审平台使用本地 admin 密码登录，尚未接入 GOC。本次计划通过独立服务调用 GOC 的 `findUserByToken` 接口获取用户信息。集成参考为 Gitee 提交 `217b5be` 的 `backend/services/auth/goc_validator.py`——`GET <GOC 地址>?token=<urlencoded snc_token>`、`msgCode` 业务码及 `data.userInfo`/`data.certification` 响应结构均出自该参考实现。多用户与字段级行为以现场核实为准。把这段逻辑抽成独立服务后，调用方凭自身密钥把 snc-token 交给本服务，本服务代为请求 GOC 并只回传登录判定所需的最小字段。目标是：

- 调用方不再各自持有 GOC 接口地址、超时和解析规则，GOC 交互收敛到一处。
- snc-token、调用方密钥、GOC 响应内容等敏感值不出现在任何日志或错误回显中。
- 服务无状态、无数据库，单容器部署在内网，故障域独立于预审平台。
- 真实 GOC 环境当前不可用，本阶段冻结接口契约与验收标准。

## 范围与冻结文件

| 项 | 约定 |
| --- | --- |
| 项目位置 | 相邻独立 Git 仓库 `D:/All/xinju/AI/10-goc-auth-service`，不并入本仓库 |
| 技术栈 | Python 3.12、FastAPI（含 Pydantic）、httpx；测试用 `unittest` + `fastapi.testclient` |
| 状态 | 无状态：不建数据库、不落本地文件、不做 token 缓存或会话，每次请求实时转发 GOC，避免失效 token 复用 |
| 部署 | 独立 Linux Docker 镜像（`python:3.12-slim-bookworm`），单容器，非 root 运行（`USER 10001`），uvicorn 监听 `0.0.0.0:8000`（`--no-access-log --no-proxy-headers`）；容器 HEALTHCHECK 即探测 `/health/ready`（httpx 直连 `127.0.0.1`，`trust_env=False` 绕过代理环境变量） |
| 网络 | 仅内网可达，不对外网暴露；出站仅允许 `GOC_VERIFY_URL` 指向的 GOC 服务 |
| 生产加固 | `openapi_url=None`（`/docs`、`/redoc`、`/openapi.json` 均关闭），`redirect_slashes=False`（尾斜杠不重定向）；应用文件与 `requirements.txt` 在镜像内 `chmod a-w` 只读；并发上限由容器/反代层负责，非本阶段验收项 |

冻结文件清单（不设其他模块）：

```
10-goc-auth-service/
├── app/
│   ├── __init__.py      # 包标记
│   ├── main.py          # 应用工厂 create_app、路由、调用方认证、统一错误处理
│   ├── config.py        # 环境变量解析与有效性判定
│   └── goc.py           # 出站调用、响应解析与异常分层
├── requirements.txt     # fastapi==0.168.0、httpx==0.29.0、uvicorn==0.56.0（版本固定）
├── tests/
│   └── test_service.py  # unittest 全量契约测试，经 transport 注入 httpx.MockTransport 模拟上游
└── Dockerfile           # 端口 8000
```

应用以工厂形式创建：`create_app(env=None, *, transport=None)`。`env` 为环境变量映射（缺省读 `os.environ`），在工厂内一次性解析为不可变配置；`transport` 供测试注入 `httpx.MockTransport`，不依赖真实 GOC。模块级 `app = create_app()` 作为 uvicorn 入口（`app.main:app`）。

## 对外接口

### POST /v1/auth/verify

处理顺序固定，任一步失败立即返回，后续步骤与出站调用一概不执行：

**① 配置检查 → ② 调用方认证 → ③ 请求体校验 → ④ 出站转发。**

**① 配置检查。** 配置在进程启动时读取；配置无效时进程仍然存活（`/health/live` 恒 200），`/health/ready` 与本接口均返回 503 `SERVICE_NOT_CONFIGURED`，直至修正配置并重启。判定规则见"配置项清单"。本步与健康检查不请求 GOC，不产生出站流量。

**② 调用方认证。** 请求头 `Authorization: Bearer <调用方密钥>`。密钥是独立于 GOC 的服务自身凭证；每个调用方一枚唯一密钥：≥32 字节、仅含可见 ASCII 字符（无空白与控制字符）。配置项 `GOC_CLIENT_TOKENS` 为 `{"调用方名": "密钥"}` JSON 映射，各调用方密钥互不相同；密钥经环境变量注入，不写入镜像或代码库，本设计不示例真实密钥值。比对使用 `hmac.compare_digest`，不区分"密钥不存在"与"密钥错误"。缺失、非 Bearer 格式（scheme 大小写不敏感）、重复 Authorization 头或不匹配 → 401 `CLIENT_UNAUTHORIZED`。

**③ 请求体校验。** 读取原始 Request 流（不走框架自动 JSON 解析），边读边执行 16KiB 上限：

- `Content-Type` 主值必须为 `application/json`（允许参数如 `; charset=utf-8`，忽略大小写），否则 415 `INVALID_CONTENT_TYPE`。
- 请求体超过 16KiB → 413 `REQUEST_TOO_LARGE`。
- 严格 JSON：须为 UTF-8 文本且顶层为对象、键不得重复；仅允许一个字段 `snc_token`，多余字段 → 400 `INVALID_REQUEST`。
- `snc_token` 必须为字符串、UTF-8 编码 1~8192 字节（含端点）、不含任何空白或控制字符（空串、纯空白、含换行等一律拒绝）→ 违规 400 `INVALID_REQUEST`。

### 成功响应（200）

GOC 返回 HTTP 200 且业务码为整数 200、`data.userInfo` 为对象时，响应体恰好三个字段（`user_id` 可为 `null`，其余恒为非空字符串）：

```json
{ "user_id": "…", "username": "…", "display_name": "…" }
```

- `username`：`userInfo.username` 与 `userInfo.userName` 均为来源，缺失或空串视同无值，候选须为去除首尾空白后非空的可打印字符串；归并后必须恰得一个值——仅其一或两者同值 → 取之；两者皆缺、候选为空白或非字符串，或两者并存且不同值（冲突）→ 502 `GOC_BAD_RESPONSE`。
- `display_name`：按 `alias` → `nickname` → `username` 依次取首个非缺失且非空串者；命中的候选须为去除首尾空白后非空的可打印字符串，否则 502 `GOC_BAD_RESPONSE`（不继续向后兜底）；`alias`、`nickname` 均缺失或为空串时兜底取 `username`，故 `display_name` 恒为字符串，不再为 `null`。
- `user_id`：`userId` 缺失或为 `null` → `null`；为整数（`bool` 不算）时转十进制字符串；为字符串时须为去除首尾空白后非空的可打印字符串（空串、空白、含控制字符 → 502 `GOC_BAD_RESPONSE`）；布尔、浮点、数组等其他类型 → 502 `GOC_BAD_RESPONSE`。
- 绝不回传 GOC 的 `certification.token`、`groups` 等其余字段，最小化暴露面。
- 字段名、大小写与取值以现场核实为准（见文末）。

### 错误响应

verify 与健康检查的业务错误响应体固定为：

```json
{ "detail": { "code": "<错误码>" } }
```

无 message、不回显请求内容或上游响应片段。未知路径 404、方法不匹配 405 等框架级响应体仍为框架默认格式（不在错误码契约内），但统一响应头同样生效：`Cache-Control: no-store` 与服务端重新生成的 `X-Request-ID`（忽略调用方传入值）。

| HTTP | code | 触发条件 |
| --- | --- | --- |
| 503 | `SERVICE_NOT_CONFIGURED` | 配置无效（进程存活；`/health/ready` 同状态） |
| 401 | `CLIENT_UNAUTHORIZED` | Authorization 缺失、非 Bearer 格式、密钥不匹配 |
| 400 | `INVALID_REQUEST` | 非 JSON、非对象、非 UTF-8、JSON 键重复、多余字段、`snc_token` 缺失/类型错误/含空白或控制字符/超 8192 字节 |
| 413 | `REQUEST_TOO_LARGE` | 请求体超过 16KiB |
| 415 | `INVALID_CONTENT_TYPE` | `Content-Type` 非 `application/json` |
| 403 | `GOC_TOKEN_INVALID` | 上游 HTTP 401/403，或业务码为整数 401/403 |
| 502 | `GOC_UNAVAILABLE` | 网络错误（连接、DNS 等），上游 HTTP 429 或 5xx |
| 502 | `GOC_BAD_RESPONSE` | 其余一切上游异常：其他 HTTP 状态（含重定向）、压缩响应（`Content-Encoding` 非 `identity`）、非 JSON、超 256KiB、业务码非整数 200、未知业务码、矛盾码、`userInfo` 缺失或字段非法等 |
| 504 | `GOC_TIMEOUT` | 超过出站总时限 |
| 500 | `INTERNAL_ERROR` | 未捕获异常兜底；不回显异常细节，日志不落异常文本 |

### 响应头（成功与失败一律）

- `Cache-Control: no-store`。
- `X-Request-ID`：由服务生成（UUID v4 的 32 位十六进制，每个请求唯一，不回显调用方传入值）；服务所有日志条目携带同一 request_id，实现跨服务关联排查。

### GET /health/live、GET /health/ready

| 路由 | 语义 | 判定 |
| --- | --- | --- |
| `/health/live` | 进程存活 | 应用启动后即 200 |
| `/health/ready` | 配置就绪，可接流量 | 配置全部有效 200；任一无效 503 |

两探针响应体均为 `{"status":"ok"}`，带统一响应头。

## 出站 GOC 调用（goc.py）

- **地址固定单一**：`GET <GOC_VERIFY_URL>?token=<urlencoded snc_token>`，查询参数由服务统一追加（httpx `params={"token": snc_token}`，保持参考实现 `217b5be` 的 `GET ?token=` 形态）；不支持调用方指定或覆盖目标地址。
- **单次新建客户端**：每次请求新建 `httpx.AsyncClient` 并在结束时关闭；上游 `Set-Cookie` 不影响任何后续请求（Cookie 天然隔离）。
- **单次尝试**：无重试；一次对外请求至多一次出站调用。
- **严格总时限**：`GOC_VERIFY_TIMEOUT`（默认 5 秒）约束整个上游交互（连接+发送+接收；实现为 `asyncio.timeout` 总闸并同值设为 httpx 客户端超时）；超时 → 504 `GOC_TIMEOUT`。
- **禁止重定向**：`follow_redirects=False`；出现重定向不跟随 → 502 `GOC_BAD_RESPONSE`，且不产生第二次上游调用（修正旧实现 urllib 跟随重定向的行为）。
- **禁用环境代理**：`trust_env=False`，不读 `HTTP_PROXY`/`HTTPS_PROXY` 等环境变量，出站只走配置的固定地址。
- **不带调用方上下文**：不携带 Authorization、Cookie 等调用方请求头；`Accept: application/json`、`Accept-Encoding: identity`（明确不接收压缩响应）；另附 `Cache-Control: no-cache, no-store` 与 `Pragma: no-cache`，禁上游缓存。
- **响应体上限**：上游响应体最大 256KiB，按未压缩原始字节流边收边计，超限即中断 → 502 `GOC_BAD_RESPONSE`；响应头 `Content-Encoding` 非 `identity`（即压缩响应）同样 502 `GOC_BAD_RESPONSE`。

### 解析与业务判定

仅上游 HTTP 200 进入解析；其余状态先按 HTTP 状态映射：401/403 → 403 `GOC_TOKEN_INVALID`；429/5xx → 502 `GOC_UNAVAILABLE`；3xx（禁止跟随）及其他状态 → 502 `GOC_BAD_RESPONSE`；网络错误与超时见上表。

HTTP 200 响应体必须为未压缩、无重复键的 JSON 对象且携带业务码（违反一律 502 `GOC_BAD_RESPONSE`）：

- 业务码取 `msgCode` 与 `code`：至少其一存在，且均为整数（`bool`、浮点、字符串一律不算）；两者并存必须一致，不一致按矛盾码处理。
- 业务码为整数 200 → 成功路径，再校验 `data.userInfo`（见成功响应）。
- 业务码为整数 401/403 → 403 `GOC_TOKEN_INVALID`。
- 其余（两者皆缺、非整数、未知整数码）→ 502 `GOC_BAD_RESPONSE`。
- `data`/`userInfo` 缺失或非对象、`username`/`userName` 冲突或均无效、`userId` 类型非法 → 502 `GOC_BAD_RESPONSE`。

## 配置项清单

全部经环境变量注入，无配置文件：

| 变量 | 必填 | 默认 | 有效性规则 |
| --- | --- | --- | --- |
| `GOC_VERIFY_URL` | 是 | 无 | 仅 http(s)；须含有效主机名（httpx 可解析），端口不得为 0；不含 userinfo、查询串（`?`）、片段（`#`）、空白、反斜杠或控制字符（token 参数由服务统一追加） |
| `GOC_CLIENT_TOKENS` | 是 | 无 | JSON 对象可解析且键不重复；≥1 条；每条调用方名非空、密钥 ≥32 字节可见 ASCII（码位 33–126，无空白与控制字符）；各调用方密钥互不相同 |
| `GOC_VERIFY_TIMEOUT` | 否 | `5` | 正有限数（拒绝 0、负数、nan 等） |

任一无效：进程不退出、仍然存活；`/health/ready` 503，`/v1/auth/verify` 503 `SERVICE_NOT_CONFIGURED`，直至修正配置并重启。启动与运行期不输出密钥值。

## 安全与日志要求

- **不落敏感日志**：每次响应仅记录 request_id、HTTP 状态码与业务/错误码（成功记 `OK`）等非敏感项，经 `uvicorn.error` logger 输出；`httpx`/`httpcore` logger 压至 WARNING，uvicorn 访问日志关闭。禁写 snc_token、Authorization 头、调用方密钥、GOC 响应内容（含字段值与 `certification.token`）；异常仅映射错误码，不落异常文本（httpx 异常消息可能内嵌带 token 的 URL）。
- **不回显**：错误响应与日志均不含请求体、请求头或上游响应片段。
- **最小响应**：成功响应固定三字段；不透传 GOC 其余 userInfo 字段。
- **实时转发**：不缓存校验结果，避免失效 token 复用。
- **URL 带 token 的既有形态**：`GET ?token=` 是 GOC 既有接口约定（参考 `217b5be`），token 会进入 GOC 侧访问日志，本服务无法单方改变；是否有头部替代方式列入现场待核实。

## 验收依据（第一阶段）

与 `tests/test_service.py` 一一对应，unittest 全量通过即视为第一阶段完成：

1. **配置无效矩阵**：空映射、短密钥、两调用方同密钥、JSON 重复键、URL 带 userinfo、URL 带查询串、URL 主机无效、URL 端口为 0、timeout 为 `0`/`nan` —— 各场景 `/health/live` 200、`/health/ready` 503、verify 503 `SERVICE_NOT_CONFIGURED`，且无出站调用；配置有效时 `/health/ready` 200。
2. **成功归一化**：响应体三字段精确匹配；整数 `userId=42` → `"42"`；`alias` → `display_name`；查询参数按原值正确编码传递；上游请求为 GET 且不带 Authorization；出站带 `Cache-Control: no-cache, no-store` 与 `Pragma: no-cache`。
3. **框架错误兜底**：未知路径（含已关闭的 `/docs`）404 与方法不匹配 405 响应带统一响应头（`Cache-Control: no-store`、服务端重新生成的 `X-Request-ID`，忽略调用方传入值）；未捕获异常统一 500 `INTERNAL_ERROR`，异常文本不出现在响应或日志。
4. **兜底与隔离**：`userName` 作为 username 来源、`nickname` 作为 display_name 来源、`alias`/`nickname` 均缺失时兜底 `username` 均生效；仅 `code:200`（无 `msgCode`）的成功响应同样接受；`userId` 缺失 → `null`；不同调用方的请求 Cookie 隔离（上游 `Set-Cookie` 不外带）。
5. **前置失败不出站**：错误密钥或重复 Authorization 头 → 401 `CLIENT_UNAUTHORIZED`；Content-Type 非 `application/json` → 415 `INVALID_CONTENT_TYPE`；空 token、纯空白、非字符串（数字/数组）、含换行、8193 字节 → 400 `INVALID_REQUEST`（8192 字节恰可接受）；非 JSON、JSON 键重复、多余字段 → 400；20000 字节 token（体超 16KiB）→ 413 `REQUEST_TOO_LARGE`；以上均无出站调用。
6. **上游失败矩阵**：业务码 `msgCode=401`、上游 HTTP 401/403 → 403 `GOC_TOKEN_INVALID`；上游 HTTP 429/500、连接失败 → 502 `GOC_UNAVAILABLE`；数组响应、`{"code":200}`（无 `msgCode` 且缺 `data`）、空白或非字符串 `username`、`username`/`userName` 冲突、布尔/数组 `userId`、非整数业务码（浮点/字符串）、`msgCode=200` 且 `code=401` 矛盾码、非字符串 `alias`、300KB 字段（超 256KiB）→ 502 `GOC_BAD_RESPONSE`。
7. **重定向与超时**：上游 302 → 502 `GOC_BAD_RESPONSE` 且仅一次上游调用；响应体慢速到达时按 `GOC_VERIFY_TIMEOUT` 判 504 `GOC_TIMEOUT`。
8. **统一错误体与响应头**：所有错误响应体精确为 `{"detail":{"code":…}}`，带 `Cache-Control: no-store` 与非空且每次请求不同的 `X-Request-ID`。
9. **日志审计**：token、调用方密钥、上游响应内敏感值（如 `certification.token`）、异常消息原文均不出现在日志。
10. **部署**：Dockerfile 构建成功、容器监听 8000。

## 现场待核实（不阻塞本阶段验收）

1. `username`/`userName` 的确切字段名与稳定性；两者并存且不一致是否可能出现（当前按冲突拒绝，502）；`username` 是否可能为空。
2. `alias`/`nickname` 是否真实存在；`display_name` 兜底到 `username` 是否符合现场语义；是否有更合适的显示名字段。
3. `msgCode` 成功值是否恒为整数 200；除整数 401/403 外是否还有"token 无效"语义的业务码；未知业务码归 403 还是 502 的边界。
4. `userId` 的类型与取值范围（样例为数字）；字符串化是否可接受。
5. 失败时 GOC 的 HTTP 状态码分布（恒 200 还是会出现 4xx/5xx）。
6. `GET ?token=` 是否支持 POST 或请求头替代，减少 GOC 侧访问日志暴露。
7. 现场访问要求：IP 白名单、证书信任、限流与建议超时；联调环境地址与有效/无效测试 token。

## 后续阶段边界

以下为本设计之后的工作，本文不展开：Mock GOC 门户与端到端验证、预审平台（本仓库产品侧）接入改造、现场联调与真实 GOC 切换。
