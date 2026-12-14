# 在一台 Linux 服务器上部署纳管平台

> 当前源码为 R3 中间版本，只限隔离环境模拟测试：不作为现场升级指令，不允许试审、上传任何材料（含脱敏材料）或让审核直连旧模型。不要用 R2 手册升级本版源码，也不要将 R2 用于正式审核：R2 未接 AIOS，不能试审、不能调用旧模型；R2 交付包及随包手册仅适用于 R2 四容器旧部署的维护。

**新装只需输入数据库连接串、服务器 IP 和 GOC 校验地址。** 本机使用时，IP 直接回车。登录统一从 GOC 菜单进入平台入口 `{PUBLIC_ORIGIN}/smc/`，校验地址与自动生成的环境标识由初始化脚本一并写入私有配置。文档服务自动接入，无需复制 Token 或准备 TLS 证书。

| 你的场景 | 从哪里开始 |
| --- | --- |
| 第一次安装，四个容器在同一台机器 | 从第 1 步开始 |
| 办公电脑访问内网服务器 | 第 2 步输入服务器的内网 IP，放通对应的访问端口 |
| 经外部 Nginx 统一入口对接 GOC 门户 | 第 2 步后按[外部 Nginx 统一入口](operations.md#外部-nginx-统一入口)调整平台配置 |
| 要用 HTTPS，或外部程序要用台账专用凭证 | 第 2 步按 [HTTPS 设置](#启用-https)准备证书 |
| 已有平台数据或旧版 HTTPS 部署 | [已有部署升级](operations.md#已有部署升级)为历史 R2 说明，仅适用于 R2 四容器旧版；当前源码不提供现场升级路径 |
| 服务器不能联网 | 先[离线导入镜像](operations.md#离线交付)，再按数据库是否为空选择安装或升级 |

## 1. 准备环境

服务器需要 Docker、Docker Compose、Python 3（初始化配置时使用）、一个**可从容器访问的 PostgreSQL 空库**，以及文档服务与 GOC 鉴权服务两个外部镜像。前端和后端从本仓库构建。PostgreSQL 可运行在宿主机或独立数据库服务器上。

从项目根目录进入 `deploy`，下文命令都在这个目录执行。

```bash
cd deploy
docker compose version
docker image inspect document-processing-service:offline-review-aa57d2e90b5c --format '{{.Id}}'
docker image inspect goc-auth-service:1.0.0 --format '{{.Id}}'
```

如果显示 `No such image`，先[导入镜像](operations.md#准备镜像)。本仓库不包含文档服务源码，GOC 鉴权服务由独立相邻仓库 `D:/All/xinju/AI/10-goc-auth-service` 构建并交付 `goc-auth-service:1.0.0`。

## 2. 生成配置

在服务器交互终端执行一次：

```bash
python3 init_env.py
```

| 提示 | 输入内容 |
| --- | --- |
| PostgreSQL 连接串 | `postgresql+psycopg://用户名:编码后的密码@数据库主机:5432/库名`。输入时屏幕不显示字符。数据库主机填容器能访问的地址，不能填 `127.0.0.1`。 |
| 服务器 IPv4 | 只在本机使用时直接回车。局域网访问时填写服务器 IP，例如 `192.168.1.100`。 |
| GOC 校验地址 | 现场提供的 `findUserByToken` 完整地址（如 `http://<goc-host>/user/passport/findUserByToken`），不带凭据、查询参数或片段。 |

脚本会显示菜单地址，在 `~/.config/regulatory-review/review.env` 保存配置，并生成设置加密密钥、文档服务 Token、GOC 调用密钥 `GOC_AUTH_CLIENT_KEY`，以及环境标识 `REVIEW_ENVIRONMENT_ID` 和 GOC 来源指纹 `REVIEW_GOC_SOURCE_SHA256`。**请妥善备份这个文件，勿重新生成环境标识。** 再次执行不会覆盖已有文件。旧部署请继续使用原配置和原密钥；旧部署升级属 R2 交付包范围，按[已有部署升级](operations.md#已有部署升级)（历史 R2 说明）另行单独生成 `GOC_AUTH_CLIENT_KEY`。

**配置与环境绑定**：Compose 把 `REVIEW_ENVIRONMENT_ID`、`REVIEW_GOC_SOURCE_SHA256` 和 Compose 实际项目名（`REVIEW_PROJECT_NAME`，默认 `regulatory-review`）注入后端，数据库首次 `upgrade` 时记录这组绑定；此后环境标识、项目名与 GOC 来源指纹三项任一与原值不一致，后端拒绝启动或升级，不改写绑定，也不许直接改库。后端只比对这三项，不直接看到校验地址；只改校验地址未改指纹时，`goc-auth` 启动即退出（`GOC source fingerprint mismatch`）。私有配置缺失 `GOC_VERIFY_URL`、`GOC_AUTH_CLIENT_KEY` 或任一标识变量时，Compose 在变量插值阶段即拒绝，容器不会被创建；地址非空但格式非法时，`goc-auth` 就绪探针返回 503 `SERVICE_NOT_CONFIGURED`。

默认使用 HTTP 8080，适用于本机或可信内网。若需要 [HTTPS](#启用-https) 或外部 Nginx 统一入口，请在下一步之前调整入口。

## 3. 构建并启动

请使用没有导出同名配置变量的终端，以免覆盖私有文件里的值。在 `deploy` 目录定义以下命令，换终端时重新执行这一行。

```bash
review_compose() { docker compose --env-file "$HOME/.config/regulatory-review/review.env" "$@"; }
```

逐条执行，出现错误先停下来查看提示。四个镜像齐备时可跳过 `build`（文档服务与 GOC 鉴权镜像是外部导入，不参与 build）。提示缺少 buildx 时，使用[备用构建命令](operations.md#无-buildx-的构建机)。

```bash
review_compose config --quiet
review_compose build frontend backend
review_compose run --no-deps --rm backend python scripts/manage_database.py upgrade
review_compose run --no-deps --rm backend python scripts/manage_database.py check
review_compose up --no-build -d --wait
review_compose ps
```

看到 `frontend`、`backend`、`goc-auth`、`document-service` 都为 `healthy` 后，浏览器打开 `{PUBLIC_ORIGIN}/smc/`，应显示「当前未登录本平台」并提示从 GOC 菜单进入，说明前端与后端链路已通。

## 4. 隔离模拟环境登录与观察

本节只在隔离模拟环境观察链路与既有数据：不接真实 GOC，不做生产验收，不配置审核模型，不上传任何材料（含脱敏材料）试审，也不改动文档服务配置。正式合成审核只能在接入 AIOS 并验收后进行。登录流程细节见 [GOC 单点登录运维](../docs/login-authentication.md)。

1. 按独立验证服务的 Mock 门户约定登记应用地址 `{PUBLIC_ORIGIN}/smc/?isAddShsncToken=true`，从模拟菜单进入平台完成登录。浏览器直接打开 `{PUBLIC_ORIGIN}/smc/` 时，已有未过期的平台会话会直接恢复工作台，无会话才显示「当前未登录本平台」提示；本平台没有本地密码登录。
2. 观察退出与换人：工作台「退出本平台」只删除本平台会话，门户登录状态不受影响；另一标签页换人从菜单进入时，平台撤销旧会话并换取新会话，换取失败不会恢复旧身份，须重新从菜单进入。
3. 打开「系统设置 → 通用文档解析服务」，确认地址为 `http://document-service:8000`、Token 显示已配置，测试「已保存设置」应返回 `ok`。这仅验证文档服务连通，不涉及审核调用；不填写新地址或 Token，也不配置「审核 AI」。
4. 在禁止出站前提下打开既有报告与证据预览，核对历史报告和「源文件」预览正常打开；无历史报告时如实记录「未验证」，不发起任何审核。
5. 健康状态观察：`review_compose ps` 四个容器应为 `healthy`；`curl http://127.0.0.1:8080/smc_api/health`（`Host` 须与 `PUBLIC_ORIGIN` 一致）应返回 `{"service":"regulatory-review","status":"ok"}`；异常时查看 `review_compose logs --tail=50 <容器>`，参见[启动遇到问题](#启动遇到问题)，不要靠出站试调验证。

到这里，本机隔离模拟环境的安装与观察已完成。以下设置按需选用。

## 可选设置

### 网页部署参数能改什么

网页保存到后端持久卷的 `/app/settings/.env`。设置接口返回部署模式 `deployment_mode`：本项目 Compose 部署下，进程注入、前端容器与镜像构建参数管理的字段只读，网页提交修改被整体拒绝；未被注入的数据库池与超时参数可修改，保存后重启后端生效。详见[参数生效方式](operations.md#网页部署参数在容器中何时生效)。

### 材料阅读与下载

平台登录后，默认可以查看普通材料并下载 Markdown。升级后新报告直接显示姓名、联系方式和 IP。旧材料脱敏开关失效，请在开放局域网访问前确认可以进入平台的人员范围（以 GOC 为准）。

旧部署升级属 R2 交付包范围：需同时更新前后端镜像并导入 `goc-auth-service:1.0.0`，使用原配置和原数据卷，按[已有部署升级](operations.md#已有部署升级)（历史 R2 说明）检查数据库，无需修改现有文档服务的地址和 Token；自选文档服务镜像须支持 `includeMarkdown=true`。当前源码只限隔离模拟测试，不提供现场升级路径。

登录后点检查项的「源文件」，确认首份可预览材料自动打开。再切到「全部材料」，选择未引用的 DOCX，点击「md 格式展示」，检查加载动画、正文和「下载 Markdown」。复审中可用替换过的同路径文件验证「对比材料」。

如需关闭两份列表中的正文阅读、下载和复审对比，在私有 env 文件中设置 `EVIDENCE_MARKDOWN_ENABLED=false`，执行 `review_compose up -d --no-deps --no-build --force-recreate --wait backend` 并刷新页面。报告、原生格式展示和拓扑图仍可查看。恢复时改回 `true` 并重建 backend 容器。

### 局域网访问

第 2 步已填内网地址时，无需再改配置。如果从本机切换到局域网访问，例如服务器 IP 为 `192.168.1.100`，在 `review.env` 中改这两行，并只向需要的网段开放 8080 端口。

```dotenv
PUBLISH_ADDRESS=192.168.1.100
PUBLIC_ORIGIN=http://192.168.1.100:8080
```

HTTP 会明文传输登录凭据和材料。跨网络或正式使用建议开启 HTTPS。容器之间继续通过内部网络通信，无需开放后端和文档服务端口。

### 启用 HTTPS

将 `server.crt` 和 `server.key` 放在证书目录中，确保证书覆盖浏览器使用的主机名或 IP，容器用户 UID 10001 可读取。示例如下。

```dotenv
TLS_ENABLED=true
PUBLIC_ORIGIN=https://review.example.internal:8443
PUBLISH_ADDRESS=192.168.1.100
TLS_DIR=/etc/regulatory-review/tls
```

域名应解析到服务器地址。若手动设置过 `PUBLISH_PORT`，请一起改为 `8443` 或与网址相同的端口。旧配置省略 `TLS_ENABLED` 时仍使用 HTTPS。切换回 HTTP 要明确写 `TLS_ENABLED=false` 并修改网址。

**已经启动过平台？** 等任务结束后执行 `review_compose up --no-build -d --wait` 应用改动，重新登录。首次安装则回到第 3 步。

## 启动遇到问题

| 现象 | 处理方法 |
| --- | --- |
| 网页打不开 | 运行 `review_compose ps` 和 `review_compose logs --tail=50 frontend`。检查浏览器地址和 `PUBLIC_ORIGIN` 的协议、主机、端口是否一致，末尾不要加斜杠。 |
| 数据库连接失败 | 确认后端容器可访问目标数据库，并检查库名、权限及密码中的特殊字符是否已做 URL 编码。 |
| `review_compose config` 或 `up` 报缺少变量 | `GOC_VERIFY_URL`、`GOC_AUTH_CLIENT_KEY` 或环境标识未填写，Compose 在配置插值阶段即拒绝。新装先执行 `init_env.py`；旧配置请直接补齐缺失变量，原值不动（R2 四容器旧部署的维护见[已有部署升级](operations.md#已有部署升级)，历史 R2 说明）。 |
| `goc-auth` 一直未就绪（`unhealthy`） | `GOC_VERIFY_URL` 非空但格式非法（就绪探针 503 `SERVICE_NOT_CONFIGURED`）。核对为完整的 http/https 地址、不含查询串后重启。 |
| `goc-auth` 启动即退出（`GOC source fingerprint mismatch`） | `GOC_VERIFY_URL` 与初始化写入的来源指纹不一致。恢复原校验地址后重新 `up`；不要改 `REVIEW_GOC_SOURCE_SHA256` 迁就新地址。 |
| 后端拒绝启动或升级，提示「数据库与当前部署环境不匹配」 | 环境绑定错误：环境标识、项目名或 GOC 来源与数据库已记录的原值不一致。按[开发只读观察](operations.md#开发只读观察)核对后恢复原值重试，不要直接改库。 |
| 登录提示「请从 GOC 菜单重新进入」或换取会话失败 | 从 GOC 菜单重新进入；仍失败时核对 `GOC_AUTH_CLIENT_KEY` 是否与 goc-auth 服务端一致，检查 `review_compose logs --tail=100 goc-auth`。参见[登录说明](../docs/login-authentication.md)。 |
| 文档服务无法连接或鉴权失败 | 新装无需手填 Token。检查是否有旧的网页覆盖、显式部署锁定，或启动终端的同名变量。参见[自动接入与换密](operations.md#自动接入与换密)。 |

更多操作见[运维手册](operations.md)，包括镜像构建、证书权限、备份和回退。
