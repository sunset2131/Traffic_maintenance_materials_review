# GOC 交付与验收报告

- 日期：2026-12-13
- 分工：各阶段先由子代理质询方案，主代理负责技术决策、后端实现、容器部署和复核。DeepSeek V4.1 Flash 承担前端，Max 档参与独立评审，GLM 5.3 Flash Max 编写交付文档。
- 对象：纳管材料预审平台 GOC 接入（Linux amd64 交付）

## 一、验收结论

平台 `GOC` 分支基于 `6eb0c3e`，平台 `main` 未变。提交 `ef1f8b0` 和 `45f9039` 记录接口规格，`3336333` 完成平台接入。鉴权服务位于独立相邻仓库 `10-goc-auth-service`，其 `main` 分支包含 `6ddd884`、`f50b41a`、`dfea675`、`7431f58`。以下验证使用模拟 GOC，真实门户仍待现场验收。

1. 阶段1 鉴权服务宿主/容器实测各 10/10 通过，支持断网构建；
2. 阶段2 Mock 门户八场景、错密钥、TCP/DNS 恢复与日志检查通过；
3. 阶段3 平台侧 Linux PostgreSQL 相关分批 91+122+1+113 共 327 通过，npm test 8/8，四套模拟 E2E 及真实平台+真实鉴权+TLS 补充演练通过；独立评审在本机另得 667 passed/114 skipped，与上述 327 不可相加；
4. 第四阶段部署测试 12/12 通过，包含独立审查后新增的纯 OCI 归档测试。同机 Nginx 经网关 /32 转发、数据库迁移与版本检查、临时 ZIP 导入演练通过。

第四阶段打包工具已提交至 `cc17ec9`。DeepSeek V4.1 Flash Max 复审确认两个阻断项已解除。直接执行测试文件现在会运行 5 项用例，归档中只有 OCI 索引时也能验证四个镜像。主代理用四个实际导出的镜像复核，带 Docker 清单和仅保留 OCI 索引的两种归档给出了相同的配置摘要。平台和独立服务均只在本地提交，未推送、未上线。

## 二、交付清单

- 对外联调只需提供 `outputs/GOC-Linux-amd64-20261213-r2.zip` 和 `outputs/GOC-Linux-amd64-20261213-r2.zip.sha256`。包内已有[现场手册](../deploy/GOC-HANDOFF.md)与[部署拓扑图](../deploy/goc-topology.svg)。本报告供项目内部验收。
- ZIP 根目录包含手册、拓扑图、`manifest.json`、`review-images.tar` 及其校验文件，另有 `deploy/` 下五个部署文件。
- 镜像：前后端统一 :goc 标签；goc-auth-service:1.0.0；document-processing-service:offline-review-aa57d2e90b5c。
- 端口：仅前端回环端口；现场要求同机 HTTPS Nginx 与外接 PostgreSQL。
- 范围外：Windows 不交付；AIOS 未改；Mock 门户不入正式包。

### 正式包实测记录

R2 补充同机反向代理配置速查和独立拓扑图。已核对四个镜像的 ID、配置摘要和五个部署文件的 SHA-256，均与原包一致。下表中的容器启动与登录演练沿用原包结果。R2 共 468,092,289 字节，Linux 和 Windows 计算的 SHA-256 一致。

```text
e7452ad71cc204108d10d59aecce15b80ad5b0da50a7675e5f7cfc53c7cc2e7e
```

| 验收项 | 2026-12-13 本地结果 |
| --- | --- |
| 下载后校验步骤 | 已从 R2 解压 10 个成员，执行随包手册的两段 Python 校验脚本。外层校验文件、镜像归档及清单记录的 9 个成员全部通过。临时副本中改动拓扑图后，校验脚本准确指出文件名并以非零状态退出。 |
| 镜像与启动配置 | 已在构建机用 `docker load` 重新导入四个镜像，逐一核对 Linux/amd64 和 ID。未覆盖镜像变量时，包内 Compose 默认选择四个交付标签，无构建段，仅前端发布 `127.0.0.1:8080`。 |
| 从解压目录演练 | 在包外增加一次性测试编排，提供 PostgreSQL 15.9、Nginx、测试证书与模拟 GOC。四个交付服务禁用构建和拉取，迁移、版本检查、TLS、菜单换登、会话恢复、失效拒绝、异常恢复、退出和日志检查均通过。测试环境已清理。 |
| 仍需现场验收 | 真实 GOC、现场数据库和入口证书尚未接入。未在全新离线服务器上安装，也未对生产数据执行升级或回滚。 |

## 三、阶段变化与关键决策

- 阶段 1 将 GOC 返回格式适配集中在无状态的 Python 3.12、FastAPI 和 HTTPX 服务中。平台持 Bearer 服务密钥请求 `POST /v1/auth/verify`，JSON 仅含 `snc_token`。服务参考 `217b5be`，向固定的 `findUserByToken` 地址发送 GET，查询参数为 URL 编码的 `token`。禁止跟随重定向、读取环境代理及跨请求复用 Cookie。总时限 5 秒，成功仅回传 `user_id`、`username`、`display_name`。现场字段发生变化时，优先核对独立服务的 `app/goc.py`。
- 阶段 2 增加仅供本地联调的模拟门户。手动演示默认监听 `127.0.0.1:18081`，自动测试使用随机回环端口。两个测试账号同权，另覆盖 invalid、expired、missing、timeout、malformed、unavailable。模拟服务不入正式包。
- 阶段 3 将菜单入口切换到 `/smc/?isAddShsncToken=true`。页面提取 `snc-token` 或 `snc_token`，立即清理地址并禁止发送 Referer。换登请求 `POST /smc_api/auth/goc` 先撤销原会话，失败不回退。无令牌时仅尝试恢复已有会话。同一浏览器换人后其他标签重新获取身份并同步切换。退出只终止本平台会话。已移除本地密码入口，所有 GOC 用户同权，台账和只读机器接口仍独立鉴权。
- 数据库：迁移 20261213_01 建 platform_auth.goc_sessions，仅存平台随机 Cookie 摘要、身份与 8h 到期；Cookie 为 HttpOnly、SameSite=Lax、Path=/smc_api、HTTPS Secure；旧表不删。
- 部署：新装 init_env.py 并填 GOC_VERIFY_URL；升级先停写并备份旧镜像/env/卷/DB，保留项目名与旧密钥，新增 GOC_AUTH_CLIENT_KEY 与鉴权地址，执行迁移 upgrade/check，失败恢复配套旧环境。

## 四、可复验步骤与期望

| 场景 | 内网鉴权服务 | 浏览器访问平台接口 |
| --- | --- | --- |
| 换登成功 | 200，仅三个身份字段 | 200，建立平台会话 |
| 服务调用密钥错误 | 401 `CLIENT_UNAUTHORIZED` | 503 `AUTH_UNAVAILABLE` |
| GOC 以 HTTP 或业务码 401、403 明确拒绝令牌 | 403 `GOC_TOKEN_INVALID` | 401 `GOC_TOKEN_INVALID` |
| 上游响应异常、不可用或超时 | 502 或 504 | 502 或 504，不恢复原身份 |

1. 在独立鉴权库装好依赖后运行 `python3 -m unittest discover -s tests -v`，预期 10 项通过。
2. 在已构建 `goc-auth-service:1.0.0` 的 Linux Docker 主机，从独立鉴权库运行 `python3 tests/run_mock.py`。脚本自动验证八场景、错密钥、TCP/DNS 故障恢复和日志脱敏，随后清理临时环境。
3. 平台测试：Linux+PostgreSQL 分批执行相关用例（合计 327 通过）；npm test 8/8；构建出现 chunk 提示，不构成阻断。
4. E2E：Chromium+真实平台+真实鉴权+TLS+模拟 GOC 登录，验证刷新、多标签换人、退出与拒绝路径。
5. 在平台仓库执行 `python3 deploy/test_package_goc.py -v` 可单独运行 5 项打包测试。`python3 -m unittest discover -s deploy -v` 运行含这 5 项在内的 12 项部署测试，完整验证需 Linux Docker 和 Compose。准备好四个运行镜像、临时 PostgreSQL 15.9 和 Nginx 镜像及相邻鉴权仓库后，执行 `python3 deploy/check_goc_stack.py` 做 HTTP 回归。脚本会创建临时项目，跑迁移、版本检查、TLS、换人和日志检查，并清理临时环境。Chromium 演练单独完成。

## 五、风险与待现场核实

- 真实 GOC 行为需现场确认：菜单结构、token 中 + 是否按 %2B 编码、返回字段、业务码、TLS 与日志、会话表现；本地结论基于 Mock 与模拟环境。
- 镜像标识因 Docker 存储方式而异。按包内清单的完整标签比对 `images` 和 `config_ids`，任一镜像与两种摘要都不匹配时暂停迁移。外层 ZIP 校验文件需单独随包提供。
- 仅前端暴露回环端口，跨机访问依赖同机 HTTPS Nginx；外接 PostgreSQL 需现场可达。
- 所有能进入平台的 GOC 人员权限相同。现场须核对门户菜单授权范围，并通过入口 Nginx 或防火墙限制页面和接口的访问来源。机器凭证仅用于独立集成接口。

## 六、回滚

- 升级前先暂停写入，备份原编排、镜像、私有配置、证书、数据卷及 PostgreSQL 数据库，保留原项目名与密钥。
- 回滚前留存升级后新增的数据。已执行迁移时按现场手册恢复升级前一致的数据库和卷，再恢复旧镜像、编排、配置及入口。禁止执行 `down -v`，勿手工删除旧账号表。

## 七、周一询问清单

1. 现场 findUserByToken 对 token 中 + 的处理（%2B）实测结果。
2. 真实菜单、返回字段与业务码是否与规格一致。
3. 确认 `GOC_VERIFY_URL` 的地址格式、TLS 证书链和网络白名单。现场自行生成平台与鉴权服务共享的 `GOC_AUTH_CLIENT_KEY`，仅反馈配置是否一致，勿发送密钥、令牌、Cookie 或完整回调地址。
4. 同机 HTTPS Nginx 配置与外接 PostgreSQL 连通性。
5. 核对正式 ZIP 的 SHA-256、代理日志脱敏和平台 8 小时会话是否符合要求。门户注销后是否需要同步撤销本平台会话？

（完）
