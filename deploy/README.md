# 在一台 Linux 服务器上部署纳管平台

**新装只需输入数据库连接串和服务器 IP。** 本机使用时，IP 直接回车，启动后访问 <http://127.0.0.1:8080>。文档服务自动接入，无需复制 Token 或准备 TLS 证书。

| 你的场景 | 从哪里开始 |
| --- | --- |
| 第一次安装，三个容器在同一台机器 | 从第 1 步开始 |
| 办公电脑访问内网服务器 | 第 2 步输入服务器的内网 IP，放通对应的访问端口 |
| 要用 HTTPS，或外部程序要用台账专用凭证 | 第 2 步按 [HTTPS 设置](#启用-https)准备证书 |
| 已有平台数据或旧版 HTTPS 部署 | 看[已有部署升级](operations.md#已有部署升级)，跳过空库初始化 |
| 服务器不能联网 | 先[离线导入镜像](operations.md#离线交付)，再按数据库是否为空选择安装或升级 |

## 1. 准备环境

服务器需要 Docker、Docker Compose、Python 3（初始化配置时使用）、一个**可从容器访问的 PostgreSQL 空库**和文档服务镜像。前端和后端从本仓库构建。PostgreSQL 可运行在宿主机或独立数据库服务器上。

从项目根目录进入 `deploy`，下文命令都在这个目录执行。

```bash
cd deploy
docker compose version
docker image inspect document-processing-service:offline-review-aa57d2e90b5c --format '{{.Id}}'
```

如果显示 `No such image`，先[导入文档服务镜像](operations.md#准备镜像)。本仓库不包含文档服务源码。

## 2. 生成配置

在服务器交互终端执行一次：

```bash
python3 init_env.py
```

| 提示 | 输入内容 |
| --- | --- |
| PostgreSQL 连接串 | `postgresql+psycopg://用户名:编码后的密码@数据库主机:5432/库名`。输入时屏幕不显示字符。数据库主机填容器能访问的地址，不能填 `127.0.0.1`。 |
| 服务器 IPv4 | 只在本机使用时直接回车。局域网访问时填写服务器 IP，例如 `192.168.1.100`。 |

脚本会显示访问网址，在 `~/.config/regulatory-review/review.env` 保存配置，并生成设置加密密钥和文档服务 Token。**请妥善备份这个文件。** 再次执行不会覆盖已有文件。旧部署请继续使用原配置，勿重新生成密钥。

默认使用 HTTP 8080，适用于本机或可信内网。若需要 [HTTPS](#启用-https)，请在下一步之前调整入口。

## 3. 构建并启动

请使用没有导出同名配置变量的终端，以免覆盖私有文件里的值。在 `deploy` 目录定义以下命令，换终端时重新执行这一行。

```bash
review_compose() { docker compose --env-file "$HOME/.config/regulatory-review/review.env" "$@"; }
```

逐条执行，出现错误先停下来查看提示。已有三个镜像时可跳过 `build`。提示缺少 buildx 时，使用[备用构建命令](operations.md#无-buildx-的构建机)。

```bash
review_compose config --quiet
review_compose build frontend backend
review_compose run --no-deps --rm backend python scripts/manage_database.py upgrade
review_compose run --no-deps --rm backend python scripts/manage_database.py check
review_compose run --no-deps --rm backend python scripts/manage_admin.py init
review_compose up --no-build -d --wait
review_compose ps
```

看到 `frontend`、`backend`、`document-service` 都为 `healthy` 后，在服务器终端完成首次改密。初始账号与密码见[登录说明](../docs/login-authentication.md)。请勿把密码写在命令行里。

```bash
review_compose exec backend python scripts/manage_admin.py activate
```

## 4. 登录并试一次预审

1. 浏览器打开 `PUBLIC_ORIGIN` 对应的网址，用 `admin` 和新密码登录。
2. 打开「系统设置 → 通用文档解析服务」，确认地址为 `http://document-service:8000`，Token 显示已配置。
3. 直接测试「已保存设置」，应返回 `ok`。如需改用其他服务，在网页填写新地址和配套 Token，测试「当前草稿」后保存。
4. 在「审核 AI」填好模型地址、模型名和 API Key。保存后上传一份脱敏材料，检查报告和证据预览。

到这里，本机安装已经完成。以下设置按需选用。

## 可选设置

### 网页部署参数能改什么

网页保存到后端持久卷的 `/app/settings/.env`。设置接口返回部署模式 `deployment_mode`：本项目 Compose 部署下，进程注入、前端容器与镜像构建参数管理的字段只读，网页提交修改被整体拒绝；未被注入的数据库池与超时参数可修改，保存后重启后端生效。详见[参数生效方式](operations.md#网页部署参数在容器中何时生效)。

### 材料阅读与下载

新版默认允许已完成改密的管理员查看普通材料并下载 Markdown。升级后新报告直接显示姓名、联系方式和 IP。旧材料脱敏开关失效，请在开放局域网访问前确认管理员范围。

升级本版时需同时更新前后端镜像。使用原配置和原数据卷，按[升级步骤](operations.md)检查数据库。无需修改现有文档服务的地址和 Token。自选文档服务镜像须支持 `includeMarkdown=true`。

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
| 初始密码登录被拒 | 先在服务器终端执行第 3 步的 `activate`，再用新密码登录。 |
| 文档服务无法连接或鉴权失败 | 新装无需手填 Token。检查是否有旧的网页覆盖、显式部署锁定，或启动终端的同名变量。参见[自动接入与换密](operations.md#自动接入与换密)。 |

更多操作见[运维手册](operations.md)，包括镜像构建、证书权限、备份和回退。
