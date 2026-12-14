# 在一台 Linux 服务器上安装纳管平台（R3 离线安装器）

> **版本边界（R3 开发态）**：R3 目前只在本地隔离环境用双模拟（模拟 GOC 门户、模拟 AIOS）完成软件验证；真实 GOC、真实 AIOS、现场 Nginx 与 PostgreSQL 均未验收，本地结果不构成正式交付，不宣称真实现场通过。R3 交付包尚未对外发布；本页描述随包 `install.py` 的目标流程。已交付的 R2 四容器旧包按其随包手册维护，不要用本页流程操作 R2；R2 向 R3 的受控升级见[容器运维](operations.md#r2-向-r3-受控升级)。

**新装只需编辑一份 `site.ini`，填 9 项必填值，然后在解压目录运行两条命令。** 浏览器经现场同机 Nginx 以 HTTPS 访问，Nginx 以 HTTP 转发到平台固定的回环发布口 `127.0.0.1:8080`；数据库与 GOC、AIOS 上游均为现场自备的外部依赖。交付包内含五个运行镜像（前端、后端、GOC 鉴权、文档解析、AIOS 适配器），安装全程不联网下载、不构建源码。

| 你的场景 | 从哪里开始 |
| --- | --- |
| 全新服务器安装 | 从[五步新装](#五步新装)开始 |
| 只想核对本机条件，不安装 | `python3 install.py --check`，见[只读预检](#重跑与配置变更) |
| 服务器上已有 R2 四容器部署 | [R2 向 R3 受控升级](operations.md#r2-向-r3-受控升级) |
| 接入同机 HTTPS Nginx | [同机 Nginx HTTPS 入口](#同机-nginx-https-入口) |
| 安装后观察与排障 | [安装后核验](#安装后核验) 与 [容器运维](operations.md) |

## 交付前先确认环境

| 条件 | 要求 |
| --- | --- |
| 主机 | Linux，x86_64（amd64）架构。安装器在其他平台直接拒绝。 |
| Python | 3.11 或更新（安装器与打包校验使用，仅标准库）。 |
| Docker | 24 或更新，本机 Docker 服务可用；仅支持本机 Docker（`DOCKER_HOST` 须为 unix socket）。 |
| Compose 插件 | 2.24 或更新（依赖 `--wait` 与 `--pull never`）。 |
| 数据库 | 现场自备的 PostgreSQL 空库，主机地址须能从本机容器访问（不能填 `127.0.0.1`/`localhost`），具备建表权限。数据库不随包交付，与平台、上游相互独立。 |
| 入口 | 现场同机 Nginx 站点已配 TLS 证书与监听，能 include 随包片段；平台端口固定回环 8080，须保持空闲。 |
| 现场凭据 | GOC `findUserByToken` 完整地址；AIOS 服务源地址、SDK API Key、专用助手 ID、服务调用身份；私有 CA 证书文件（如需）。这些值在现场填写，不回传给交付方。 |
| 磁盘 | 镜像导入目标（Docker 根目录）剩余空间大于 4 GiB 且大于镜像归档体积的 3 倍；解压目录另需归档本体的空间。 |

## 交付包里有什么

ZIP 共 11 个成员，均带 SHA-256 清单（`manifest.json` 记录除自身外 10 项，外层 `.zip.sha256` 覆盖整包）：

| 成员 | 说明 |
| --- | --- |
| `install.py` | 唯一安装入口：`--init` / 默认新装 / `--check` / `--upgrade` / `--activate` / `--reconfigure`。 |
| `site.ini.example` | 只读配置样例（9 项必填值留空）。参与包内摘要校验，不得改动。 |
| `review-images.tar`、`review-images.tar.sha256` | 五个运行镜像的 docker 归档及校验文件。 |
| `manifest.json` | 平台/架构、五镜像 ID 与 config 摘要、成员 SHA-256。 |
| `GOC-HANDOFF.md`、`goc-topology.svg` | [R3 现场安装手册](GOC-HANDOFF.md)与[五服务拓扑图](goc-topology.svg)。 |
| `deploy/compose.yaml`、`deploy/listeners.yaml`、`deploy/nginx-goc.conf` | 生产编排、监听形态选择器、外置 Nginx include 片段。 |
| `deploy/init_env.py` | 仅作为安装器的内部校验模块随包分发，**不再单独运行**，也不再用它生成配置。 |

包内不含：数据库及其镜像、Nginx 及其镜像、模拟服务、源码、证书、任何密钥或现场配置、样本材料。安装器会在解压目录核对 `manifest.json` 并逐文件校验 SHA-256，改过任何一个成员都会拒绝安装。

## 五步新装

以下命令都在解压目录执行，配置固定读写包外私有目录 `~/.config/regulatory-review/`。

### 1. 校验并解压

先把 ZIP 与旁车 `.zip.sha256` 放同一目录，依次执行（ZIP 所在目录）：

```bash
sha256sum -c GOC-Linux-amd64-R3-doc1.zip.sha256
unzip -q GOC-Linux-amd64-R3-doc1.zip -d goc-r3
cd goc-r3
```

解压后不要改动包内文件；填写现场值一律在包外 `site.ini` 中进行。

### 2. 生成配置模板

```bash
python3 install.py --init
```

脚本把 `site.ini.example` 复制为包外 `~/.config/regulatory-review/site.ini`（目录 `0700`、文件 `0600`），不动镜像、数据库或现有配置，已有文件不会覆盖。也可用 `--config /现场私有目录/site.ini` 指定其他包外私有路径，一次安装只读一份输入，后续每条 `install.py` 命令（重跑、`--reconfigure` 等）都须带同一 `--config`；不同环境必须使用各自独立的私有目录。

### 3. 填写 site.ini（9 项必填）

| 分组 | 必填 | 填什么 |
| --- | --- | --- |
| `[site]` | `ENVIRONMENT_ID` | 本部署长期使用的唯一环境标识。首次绑定数据库后不可更改。 |
| `[site]` | `PUBLIC_ORIGIN` | 浏览器实际访问的 HTTPS 源（协议 + 主机 + 非默认端口），不带路径、不带末尾斜杠。必须与 Nginx 站点地址和 GOC 菜单登记地址完全一致。 |
| `[site]` | `NGINX_TRUSTED_CIDRS` | 前端容器实际看到的同机 Nginx 出口网段，只填精确网段。同机 Nginx 经宿主端口转发时通常为编排 ingress 网段网关，默认编排示例为 `172.30.249.1/32`；填宽网段会让伪造转发头生效。 |
| `[postgresql]` | `DATABASE_URL` | `postgresql+psycopg://用户名:编码后密码@数据库主机:5432/库名`，特殊字符按 URL 规则编码（如 `@` → `%40`）。主机须从后端容器可达，禁止本机回环地址。 |
| `[goc]` | `GOC_VERIFY_URL` | 现场 GOC `findUserByToken` 完整地址，不附令牌、查询参数或片段。菜单地址由安装器拼出：`{PUBLIC_ORIGIN}/smc/?isAddShsncToken=true`。 |
| `[aios]` | `AIOS_HOST` | 现场 AIOS 服务源地址，仅 HTTPS 源，不含凭据、查询串或片段。 |
| `[aios]` | `AIOS_SDK_API_KEY` | 现场 SDK 密钥，按原值填写（可含 `$`、`#`、引号等），无需 URL 编码。只保存在适配器容器。 |
| `[aios]` | `AIOS_ASSISTANT_ID` | 为本环境登记的专用助手 ID，禁止自动选择。 |
| `[aios]` | `AIOS_EXTERNAL_USER_ID` | 现场为该环境配置的服务调用身份，固定使用，禁止浏览器指定。 |

可选值按下需调整，均留空即用默认或关闭：

| 分组 | 选项 | 说明 |
| --- | --- | --- |
| `[site]` | `PROJECT_NAME`、`INGRESS_PREFIX`、`SETTINGS_ALLOWED_CLIENT_CIDRS` | Compose 项目名（默认 `regulatory-review`）、ingress 网段前缀（默认 `172.30.249`）、允许打开设置页的来源网段。多套部署分开项目名、网段与私有目录。首次绑定后项目名、网段与环境标识不可更改。 |
| `[aios]` | `AIOS_CA_FILE` | 私有 CA 证书的宿主机绝对路径，只读挂载给适配器；填写后须为可读的 CA 文件。 |
| `[aios]` | `AIOS_TOKEN_TTL_SECONDS`、`AIOS_TIMEOUT_SECONDS`、`AIOS_MAX_CONCURRENCY`、`AIOS_HANDOVER_ENABLED` | 票据时效（默认 3600）、单次调用超时（默认 120）、跨进程并发上限（默认 1，须与适配器一致）、交接数据发送许可（默认 `false`，未获现场批准前不得开启）。 |
| `[integration]` | `AUTH_ASSET_LEDGER_TOKEN` 与 `AUTH_REVIEW_READ_*` 四项 | 台账令牌独立；启用只读集成时其余四项成组填写（令牌、系统 ID、材料域 `B/M/S/S-OS`、来源网段）。新装留空不启用。 |
| `[upgrade]` | `PREVIOUS_ENV_FILE`、`PREVIOUS_COMPOSE_FILE`、`BACKUP_REFERENCE` | 仅升级使用，见[容器运维](operations.md#r2-向-r3-受控升级)；新装必须留空。 |

错误提示只列字段名与修正方法，不回显值。占位符、未知键、重复键、不完整范围和非法格式都会在安装前被拒绝。

### 4. 安装

```bash
python3 install.py
```

安装器自动完成并逐步打印：

1. **校验交付物**：`manifest.json`、架构与逐文件摘要，缺失或改动即停止。
2. **静态预检**：平台、Docker/Compose 版本、回环端口 8080、ingress 子网冲突、项目与卷归属。
3. **导入镜像**：把 `review-images.tar` 的五个镜像导入本机 Docker，并逐标签核对架构与摘要；本地已有同名标签但内容不符时拒绝覆盖。
4. **只读核库**：用包内后端镜像对目标库做只读检查；**新装要求空库**，发现未知表即停止。
5. **迁移**：把数据库升级到当前结构版本 `20261214_02`，并写入环境、项目与 GOC 来源三项绑定。
6. **启动**：按包内编排启动五个容器（禁构建、禁在线拉取），等五项健康检查通过。
7. **自检**：回环探测 `/smc_api/health`；新装（active 模式）再核对匿名会话接口。安装进度与密钥指纹写入同目录 `install.json`，派生运行配置写入同目录 `review.env`（两者均 `0600`，属安装器私有文件，勿编辑、勿外传）。

全程不向真实 GOC 或 AIOS 发起请求，不触发任何推理。

### 5. 查看安装结果

安装输出分三态展示，分别确认、分别记录：

- **应用已安装**：五个服务 `healthy`，数据库版本 `20261214_02`，回环探测通过。
- **外部 HTTPS 入口**：`已验证`（安装器经 `PUBLIC_ORIGIN` 的 HTTPS 探测通过）或 `待配置或核验`——检查现场 Nginx include、DNS 与证书后再确认；入口未配置不影响应用状态。
- **现场联调**：输出末行明示「现场 GOC 与 AIOS 联调待验证。未触发推理。」并给出菜单地址 `{PUBLIC_ORIGIN}/smc/?isAddShsncToken=true`，交现场登记菜单。此态始终待现场签收，不能由本机结果替代。

失败时安装器保留状态与脱敏诊断，不删除数据库、卷或旧镜像；按报错修正后重新运行同一条命令即可续作。

## 同机 Nginx HTTPS 入口

平台固定 `TLS_ENABLED=false`、`FRONTEND_BEHIND_PROXY=true`、`PUBLISH_ADDRESS=127.0.0.1`、发布端口 8080，由安装器写入派生配置，不需要现场再调。TLS 终结在现场入口 Nginx：在 GOC 站点 `server` 块内 include 随包片段：

```nginx
include /现场路径/nginx-goc.conf;   # proxy_pass http://127.0.0.1:8080
```

片段行为与现场职责：

| 要点 | 说明 |
| --- | --- |
| 两个前缀 | 只匹配 `^/smc(?:_api)?(?:/|$)`：`/smc/` 为页面与静态资源，`/smc_api/` 为接口。平台内部 `/api` 前缀不对外暴露，现场不要增删前缀。 |
| `NGINX_TRUSTED_CIDRS` | 填前端容器实际看到的 Nginx 出口精确网段（同机 Nginx 经宿主端口转发通常为 ingress 网段网关，默认编排示例 `172.30.249.1/32`；可用 `docker network inspect <项目名>_ingress` 核对）。只有该来源允许设置 `X-Forwarded-For`/`X-Forwarded-Proto`；填错会让经入口的请求全部 400，填宽网段会让伪造头生效。 |
| `Host` 一致 | 片段透传浏览器 `Host`（含端口），平台要求其与 `PUBLIC_ORIGIN` 完全一致，否则返回 400。固定一种访问形式（域名或 IP）并同步菜单登记。 |
| 日志 | 片段对两个前缀关闭 `access_log` 并静默 `error_log`：菜单回调查询串含 snc-token，任何记录完整请求的日志都会落 token。不要为这两个前缀重新开启访问日志。 |
| TLS | 使用现场入口既有证书，覆盖浏览器访问的域名/IP；自签内网证书需提前在用户终端信任。 |
| 来源限制 | 平台校验 Host、代理转发头和写请求的 Origin，设置页还受来源网段约束。所有 GOC 用户同权，请在 Nginx 或防火墙限制两个前缀的来源网段，并保持 8080 仅本机可达。 |
| 出站管控 | 入口限制只管浏览器入站：平台容器经 ingress 网络仍可访问外部数据库等现场资源，放行范围须现场在宿主机防火墙或 ACL 配置，安装器不代配。后端不得直连 AIOS 或模型：AIOS 与模型出站仅限适配器容器，GOC 验票出站仅限 goc-auth。 |

## 安装后核验

以下只做本机观察，不触发现场 GOC/AIOS 链路，也不上传任何材料（含脱敏材料）或试审：

1. 容器状态：五个服务均为 `Up` 且 `healthy`（命令与只读边界见[容器运维](operations.md#健康与脱敏日志)）。
2. 健康探针：`curl -H 'Host: <PUBLIC_ORIGIN 主机[:端口]>' -H 'X-Forwarded-Proto: https' -H 'X-Forwarded-For: 127.0.0.1' http://127.0.0.1:8080/smc_api/health` 返回 200 `{"service":"regulatory-review","status":"ok"}`；受限模式额外带 `"mode":"restricted"`。三个头须同时给：只配 `Host` 会因缺少转发头被判非法代理来源而 400。
3. 匿名会话：浏览器无会话打开 `{PUBLIC_ORIGIN}/smc/` 显示「当前未登录本平台」；`/smc_api/auth/session` 返回 `{"state":"anonymous"}`。真实登录须待现场 GOC 联调。
4. 文档服务：设置页「通用文档解析服务」测试「已保存设置」返回 `ok`（安装器已自动配对，无需手填 Token）。这只验证文档服务连通，不涉及审核调用。
5. 日志脱敏：外发任何日志前按[容器运维](operations.md#健康与脱敏日志)自检，不出现 snc-token、密钥、Cookie、连接串或材料正文。

无历史报告时如实记录「未验证」；不发起任何审核。正式合成审核须待接入真实 AIOS 并经现场验收后进行。

## 重跑与配置变更

- **`--check`**：只读预检（清单、版本、端口、子网、镜像与磁盘），不导入镜像、不建容器、不连接数据库；未导入镜像时不声称已验证容器内连通性。
- **同版本重跑**：直接再运行 `python3 install.py`，只补未完成步骤并复核健康；已安装且健康时不会重复迁移、清会话、重建服务或重置密钥。同项目互斥，并发第二个安装进程会明确退出。
- **`--reconfigure`**：改动 `site.ini` 后重跑，安装器会列出变化字段名并要求显式 `--reconfigure` 才应用。可变更项仅限入口来源网段、访问限制、AIOS 参数、集成范围等；`ENVIRONMENT_ID`、`PROJECT_NAME`、`DATABASE_URL`、`GOC_VERIFY_URL`、`INGRESS_PREFIX` 与升级组为不可变项，拒绝通过重配更换身份域。
- **私有配置纪律**：`site.ini`、`review.env`、`install.json` 均为包外私有文件（0600），不进入交付包、日志、反馈或对话；不要用环境变量覆盖它们，也不要在同一台机器上让两套部署共用私有目录。

## 常见安装问题

| 现象 | 处理 |
| --- | --- |
| `请使用 Linux 与 Python 3.11+` / `需要 Docker 24` / `需要 Compose 2.24` | 在满足要求的 Linux amd64 主机上执行。 |
| `缺少原始 manifest.json` 或任一文件校验失败 | 交付包不完整或被改动，停止安装并按可信渠道重新获取，不要导入镜像。 |
| `请填写或修正 site.ini 字段 …` | 只列字段名：按上表补齐 9 项必填或修正格式；不回显值。 |
| `回环端口 8080 被占用` | 释放或迁走占用者。平台发布端口固定 8080，不提供改口选项；入口 Nginx 的 `proxy_pass` 与之一致。 |
| `入口子网冲突，请核对 INGRESS_PREFIX` | 该 /29 网段被其他 Docker 网络占用。多套部署使用互不重叠的 `INGRESS_PREFIX`。 |
| `数据库状态与安装记录不符` | 新装要求空库；确认目标库、账号与版本，勿指向已建表的历史库。升级场景见[容器运维](operations.md#r2-向-r3-受控升级)。 |
| `请为镜像导入预留磁盘空间` | 清理或扩容 Docker 根目录所在磁盘后重跑。 |
| `拒绝覆盖不匹配的镜像` / `镜像架构错误` | 本机已有同名但内容不符或非 amd64 的标签；确认来源后再处理，安装器不会静默覆盖。 |
| `goc-auth` 启动即退出（`GOC source fingerprint mismatch`） | `GOC_VERIFY_URL` 与库内来源指纹不一致。恢复原校验地址后重跑；不要改指纹迁就地址，也不要直接改库。 |
| 后端报「数据库与当前部署环境不匹配」或「部署环境标识不完整」 | 环境绑定三项（环境标识、项目名、GOC 来源指纹）与数据库已记录值不一致或缺失。恢复原值重跑；禁止直接改库。 |
| 外部 HTTPS 探测返回 400 `Invalid proxy origin` / `Invalid request host` | `NGINX_TRUSTED_CIDRS` 与实际来源不符，或 `Host` 与 `PUBLIC_ORIGIN` 不一致；逐项核对上文 Nginx 要点。回环探针 400 则多为只配 `Host`、未同时带两条 `X-Forwarded-*` 转发头，按[安装后核验](#安装后核验)命令补齐。 |
| 浏览器登录报 `409 GOC_IDENTITY_CONFLICT` | 同名但上游 ID 与档案绑定不一致，见[登录运维](../docs/login-authentication.md#自动建档与身份冲突)，转现场核实账号，勿重试压测。 |

更多运维内容（受限升级、激活、日志脱敏、回退）见[容器运维手册](operations.md)。
