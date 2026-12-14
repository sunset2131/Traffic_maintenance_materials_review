# 纳管平台容器运维

> 当前源码为 R3 中间版本，只限隔离环境模拟测试：不作为现场升级指令，不允许试审、上传任何材料（含脱敏材料）或让审核直连旧模型。

首次安装见[快速部署](README.md)。以下命令在 `deploy` 目录执行。请将配置文件路径改成这套部署实际使用的位置。旧版可能使用 `/etc/regulatory-review/review.env`。

```bash
ENV_FILE="$HOME/.config/regulatory-review/review.env"
review_compose() { docker compose --env-file "$ENV_FILE" "$@"; }
review_compose config --quiet
```

使用干净的终端，避免同名环境变量覆盖文件配置。配置文件权限设为 `0600`。`config --quiet` 只校验编排，分享日志时不要附带完整配置或密钥。

## 准备镜像

平台只构建 `frontend` 和 `backend`。文档服务与 GOC 鉴权服务使用外部镜像：

- **文档服务**：从[独立文档服务](https://github.com/sunset2131/document-processing-service)的发布方获取镜像包。使用默认版本时，导入后核对 revision 是否为 `aa57d2e90b5ca59e0e9fdddeff802fe9744a1154`。
- **GOC 鉴权服务**：`goc-auth-service:1.0.0` 由独立相邻仓库 `D:/All/xinju/AI/10-goc-auth-service` 构建（`docker build -t goc-auth-service:1.0.0 .`），平台不包含其源码，也不在本仓库内构建。离线构建细节见该仓库 README。

```bash
docker load -i /path/to/document-service.tar
docker image inspect document-processing-service:offline-review-aa57d2e90b5c \
  --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'
docker image inspect goc-auth-service:1.0.0 --format '{{.Id}}'
```

可通过 `PLATFORM_FRONTEND_IMAGE`、`PLATFORM_BACKEND_IMAGE`、`DOCUMENT_SERVICE_IMAGE`、`GOC_AUTH_IMAGE` 指定独立镜像标签。构建前后端时保持 `ENTITY_INFORMATION_ENABLED` 一致。

构建默认从 `https://registry.npmjs.org/` 下载锁文件指定版本，并校验完整性。内网构建机可以在私有 env 文件设置 `NPM_REGISTRY=https://npm.example.com/`，两个目标会共用此构建参数。请使用可从构建网络访问的地址，不在 URL 中放凭证。下面的备用命令需要手工给两条 `docker build` 传入相同的 `--build-arg NPM_REGISTRY=https://npm.example.com/` 才能使用自选仓库。

### 无 buildx 的构建机

优先使用 `review_compose build frontend backend`。若 Docker 仅提供旧构建器，可在 `deploy` 目录执行以下命令。示例使用默认镜像名及功能开关。

```bash
DOCKER_BUILDKIT=0 docker build -f Dockerfile --target frontend -t regulatory-review-frontend:local ..
DOCKER_BUILDKIT=0 docker build -f Dockerfile --target backend -t regulatory-review-backend:local ..
```

构建需要访问 npm、PyPI、Debian 软件源。若网络受限，在可联网的构建机完成构建后离线交付。

### 离线交付

两台机器的 CPU 架构须匹配。构建机导出四个镜像，记录镜像 ID 和文件摘要。

```bash
docker image save -o review-images.tar regulatory-review-frontend:local \
  regulatory-review-backend:local document-processing-service:offline-review-aa57d2e90b5c \
  goc-auth-service:1.0.0
sha256sum review-images.tar > review-images.tar.sha256
```

| 镜像 | 来源 |
| --- | --- |
| `regulatory-review-frontend:local` | 本仓库构建 |
| `regulatory-review-backend:local` | 本仓库构建 |
| `document-processing-service:offline-review-aa57d2e90b5c` | 独立文档服务仓库 |
| `goc-auth-service:1.0.0` | 独立相邻仓库 `D:/All/xinju/AI/10-goc-auth-service` |

把归档和校验文件、同版本 `deploy` 目录一并交付。保留 `compose.yaml`、`listeners.yaml`、`init_env.py` 和 `.env.example`。凭证、数据库、私钥和业务材料单独保管。

```bash
sha256sum -c review-images.tar.sha256 && docker load -i review-images.tar
```

目标机跳过构建。已有数据按下文升级，空库按[首次安装](README.md)初始化。

## 入口和凭证

| 配置项 | 作用 |
| --- | --- |
| `TLS_ENABLED=false` | 前端 HTTP，默认 8080。不会挂载证书目录。 |
| `TLS_ENABLED=true` 或未设置 | 前端 HTTPS，默认 8443。证书缺失时启动失败，不自动降级。 |
| `PUBLIC_ORIGIN` | 浏览器实际访问的完整来源，只写协议、主机和非默认端口。80 或 443 为对应协议的默认端口时省略。 |
| `PUBLISH_ADDRESS`、`PUBLISH_PORT` | 宿主机绑定地址和端口，默认仅本机。修改后同步修改 `PUBLIC_ORIGIN`。 |
| `SETTINGS_ALLOWED_CLIENT_CIDRS` | 允许打开设置页的客户端网段，默认包含回环和私有网段。 |
| `INGRESS_PREFIX` | 默认 `172.30.249`。前端使用该 /29 网段的 .6，后端只信任此代理地址。 |

平台的浏览器入口、后端访问文档服务和 GOC 鉴权服务的 URL、外部台账 API 的凭证要求相互独立。浏览器使用 HTTP 时，外部台账专用 Bearer 凭证仍须通过 HTTPS 调用。

## 外部 Nginx 统一入口

对接 GOC 门户时，用外部 Nginx 作为统一入口并终结 TLS，平台保持 HTTP 监听。在 GOC 站点的 `server` 块内 include 交付的 `nginx-goc.conf`，该配置只保留 `/smc/` 与 `/smc_api/` 两个前缀并转发到平台发布端口：

```nginx
include /path/to/nginx-goc.conf;   # proxy_pass http://127.0.0.1:8080
```

平台侧（私有 env 文件）需要同步设置：

```dotenv
TLS_ENABLED=false
FRONTEND_BEHIND_PROXY=true
NGINX_TRUSTED_CIDRS=192.0.2.10/32   # 外部 Nginx 实际出口地址的精确网段；同机 Nginx 通常为 ingress 网关，如 172.30.249.1/32
PUBLIC_ORIGIN=https://review.example.internal   # 浏览器实际访问的来源，无路径
PUBLISH_ADDRESS=127.0.0.1           # 保持单 IP 绑定，供本机 Nginx 转发
PUBLISH_PORT=8080                   # 保持端口，与 nginx-goc.conf 的 proxy_pass 一致
```

| 要点 | 说明 |
| --- | --- |
| `TLS_ENABLED=false` + `FRONTEND_BEHIND_PROXY=true` | TLS 在外部 Nginx 终结；两者必须同时设置，缺 `NGINX_TRUSTED_CIDRS` 时前端拒绝启动。不使用外部 Nginx 时不要设置 `FRONTEND_BEHIND_PROXY`。 |
| `NGINX_TRUSTED_CIDRS` | 填前端容器实际看到的 Nginx 出口地址（同机 Nginx 经宿主端口转发时通常为 ingress 网段网关，如 `172.30.249.1/32`；独立 Nginx 主机填该机地址加 `/32`）。只有该来源允许设置 `X-Forwarded-For` 和 `X-Forwarded-Proto`；填宽网段会让伪造头生效，影响限速与来源判定。 |
| `PUBLIC_ORIGIN` | 浏览器实际访问的完整来源，只写协议、主机和非默认端口，不带路径。`nginx-goc.conf` 透传 `Host`（含端口），平台要求请求的 Host 与 `PUBLIC_ORIGIN` 一致，不一致返回 400。 |
| 两个前缀 | `/smc/` 为页面与静态资源，`/smc_api/` 为接口。不要改动 `nginx-goc.conf` 保留的两个前缀；内部 `/api` 前缀不对外暴露。 |
| 单 IP 与保留端口 | `PUBLISH_ADDRESS` 保持单一绑定地址（默认 `127.0.0.1`，即仅本机 Nginx 可达），`PUBLISH_PORT` 保持 8080 与 `proxy_pass` 对应。Nginx 透传 `Host $http_host`，浏览器来源才与 `PUBLIC_ORIGIN` 匹配。 |
| 日志 | `nginx-goc.conf` 对这两个前缀关闭 `access_log` 并静默 `error_log`：GOC 菜单回调网址的查询串含 snc-token，任何含查询串的日志都会落 token。不要为这两个前缀重新开启记录完整 `$request` 的访问日志。 |

修改配置后执行 `review_compose up --no-build -d --wait` 重建相关容器。

**证书权限（直接 HTTPS 入口，`TLS_ENABLED=true`）。** 前端以 UID/GID 10001 运行。若使用专门为平台准备的证书副本，可按下例授权。不要改变其他系统共用的私钥权限。

```bash
TLS_DIR=/etc/regulatory-review/tls
sudo chown root:10001 "$TLS_DIR" "$TLS_DIR/server.crt" "$TLS_DIR/server.key"
sudo chmod 750 "$TLS_DIR"
sudo chmod 644 "$TLS_DIR/server.crt"
sudo chmod 640 "$TLS_DIR/server.key"
```

## 自动接入与换密

新装运行 `python3 init_env.py`。如需单独指定新配置路径，可用 `python3 init_env.py --output /私有目录/review.env`，并将本页开头的 `ENV_FILE` 改成该路径。配置保存在支持硬链接的本地文件系统，文件权限为 `0600`。重复执行不会覆盖原文件，也不会连接数据库。

**配置项及用途**

| 参数 | 由谁使用 |
| --- | --- |
| `SETTINGS_ENCRYPTION_KEY` | 后端加密网页保存的凭证。与数据库一起备份，请勿重新生成或当作文档 Token 使用。 |
| `DOCUMENT_SERVICE_DEFAULT_TOKEN` | 自动生成的单个调用方凭证。平台只把它用于 `http://document-service:8000`。 |
| `DOCUMENT_CLIENT_TOKENS` | 文档服务端的调用方映射。模板通过变量引用复用上述平台凭证。保留引用和定义顺序，不要给整个 JSON 再套单引号，否则引用不会展开。 |
| `DOCUMENT_SERVICE_URL` 与 `DOCUMENT_SERVICE_TOKEN` | 手动部署锁定。一般保留注释。进程环境里即使是空字符串也会锁定对应字段。 |
| `GOC_AUTH_CLIENT_KEY` | 平台调用 goc-auth-service 的专用密钥，编排会把同值登记到服务端 `GOC_CLIENT_TOKENS`。缺失时 Compose 在变量插值阶段即拒绝。升级旧部署时单独生成，勿复用其他密钥。 |
| `GOC_VERIFY_URL` | goc-auth-service 转发校验的 GOC `findUserByToken` 完整地址，现场提供，不带凭据、查询参数或片段。新装由 `init_env.py` 第三项输入写入。缺失时 Compose 在变量插值阶段即拒绝；非空但格式非法时 `goc-auth` 就绪探针 503 `SERVICE_NOT_CONFIGURED`。 |
| `REVIEW_ENVIRONMENT_ID` | 新装自动生成的环境标识，与项目名、GOC 来源指纹共同绑定数据库归属。 |
| `REVIEW_GOC_SOURCE_SHA256` | `GOC_VERIFY_URL` 的 SHA-256 来源指纹，新装自动生成。`goc-auth` 启动即核对地址与指纹，不一致退出 `GOC source fingerprint mismatch`。 |

Compose 还把实际项目名以 `REVIEW_PROJECT_NAME` 传给后端（默认 `regulatory-review`）。数据库首次执行 `upgrade` 时记录这组环境绑定；此后环境标识、项目名与 GOC 来源指纹三项任一与原值不一致，后端拒绝启动或升级并保留原绑定。后端只比对这三项，不直接看到校验地址；只改校验地址未改指纹时，是 `goc-auth` 启动即退出（`GOC source fingerprint mismatch`）。出现不一致时先按[开发只读观察](#开发只读观察)核对原配置，恢复原值重试；禁止直接修改数据库中的绑定，也不要改指纹迁就已改动的地址。

**如何修改和恢复**

- 默认显示为「文件配置」。若想使用另一套服务，在网页同时提交新地址和匹配的新 Token。网页操作不会改写文档服务的授权表。保留 PostgreSQL 和原加密密钥时，重建容器后网页覆盖仍然生效。
- 要回到同机服务，在网页选择成对恢复文件配置，保存后测试「已保存设置」。若进程或 `/app/settings/.env` 已显式设置任一服务字段，自动配对会停用，先核对原有配置来源。
- 同机换密前排空任务。使用模板引用时，只更新私有配置的 `DOCUMENT_SERVICE_DEFAULT_TOKEN`，使用新的 32 字节随机十六进制值。执行 `review_compose up --no-build -d --wait` 重建相关容器，检查是否仍有网页覆盖并测试连接。手动管理 JSON 映射时须同步更新服务端授权。
- 旧版独立映射仍有效。未设置自动变量时，平台继续读取原来的网页或部署配置。升级已有系统无需运行初始化命令。

## 日常操作

| 目的 | 命令 |
| --- | --- |
| 查看状态 | `review_compose ps` |
| 查看日志 | `review_compose logs --tail=100 frontend backend goc-auth document-service` |
| 停止服务 | `review_compose stop` |
| 启动或应用配置 | `review_compose up --no-build -d --wait` |

切换 HTTP 与 HTTPS 会改变来源配置，需等在途任务结束后重新执行 `up`。只执行 `restart` 不会加载新的编排配置。

- 同一数据库只运行一个协调器。多套环境应分开项目名、网段、端口、数据库和私有配置。保持原部署的 Compose 项目名以复用卷，默认名为 `regulatory-review`。
- PostgreSQL 保存审核结果、台账、网页凭证密文和平台会话记录（`platform_auth.goc_sessions`，仅会话 Cookie 摘要、身份字段与到期时间）。保留 `uploads`、`outputs`、`logs`、`data`、`settings` 五个卷。网页部署设置位于 `/app/settings/.env`，文件日志位于 `/app/logs`。升级不要使用 `down -v`。
- 文档服务默认 2 vCPU、2 GiB，单文件 40 MiB，PDF 300 页。服务故障时历史报告和原 PDF 仍可查看，Office 预览可能返回 503。服务恢复、连接测试通过后再提交失败的审核。

## 开发只读观察

排障先做只读观察，不改配置、不改数据库：

```bash
review_compose ps -a   # 列出含已退出在内的全部容器
review_compose logs --tail=50 backend goc-auth
```

按服务区分环境绑定类退出：

| 服务 | 现象 | 含义 |
| --- | --- | --- |
| backend | 报「数据库与当前部署环境不匹配」或「部署环境标识不完整」 | 环境绑定错误：环境标识、项目名或 GOC 来源与数据库已记录的原值不一致 |
| goc-auth | 启动即退出，日志含 `GOC source fingerprint mismatch` | `GOC_VERIFY_URL` 与来源指纹不一致，按初始化时的原地址恢复 |

禁止把明文配置（`review.env`、`config` 输出、密钥、连接串）写进日志、工单或对话；分享日志只保留最后一条相关报错并以 `***` 代替敏感字段。恢复原值后重试；绑定不一致不许直接改库。

## 网页部署参数在容器中何时生效

设置接口在响应顶层返回部署模式 `deployment_mode`：`compose`（项目 `compose.yaml` 后端固定注入）、`container`（后端镜像预置，或存在 `/.dockerenv`、`/run/.containerenv` 时兜底识别）或 `native`。仅容器模式下的「部署参数」分组应用只读边界，其他分组与原生部署不受影响。网页保存仍写入后端 settings 卷的 `/app/settings/.env`，它与宿主机传给 Compose 的 `--env-file` 是两个文件，网页不会改写编排或重建容器。

| 归属（`managed_by`） | 涉及字段 | 修改方式 |
| --- | --- | --- |
| `environment`（进程注入） | Compose 注入的数据库地址、Markdown 开关、后端监听与挂载目录等；任何数据库池参数若被注入同样锁定 | 修改宿主机私有配置或编排及挂载，执行 `review_compose up -d --force-recreate backend`。数据库与目录变更需先迁移数据 |
| `frontend`（前端容器） | `FRONTEND_HOST`、`FRONTEND_PORT`、`VITE_API_PROXY_TARGET`、`PROXY_READ_TIMEOUT`，页面提示「请在前端容器查看」 | 前端不读取后端 settings 卷。在私有配置或前端服务环境中修改并重建前端容器，更改来源时同步核对后端允许来源 |
| `build`（镜像构建） | `ENTITY_INFORMATION_ENABLED`，页面显示后端镜像内 `settings-build.json` 的记录值，缺失或格式不符时显示「未知」 | 修改构建参数，用同一参数重新构建并更新前后端两个镜像 |

默认 Compose 未注入的数据库池与超时 5 项（连接池容量、额外连接数、连接超时、等待超时、锁超时）仍可在网页保存，写入 `/app/settings/.env` 后执行 `review_compose restart backend`，再核对生效值。未启用的参数维持原有状态，当前没有运行效果。

容器模式下提交含被管理字段的保存或恢复（含混合批次）会被整体拒绝，返回 `422` 及各字段的维护提示，文件与历史不变；原生部署保留原语义，进程注入字段在网页保存备用值。复用旧卷升级时，`.env` 中的历史备用值保留但不展示、不被改写。

**权限边界。** 平台会话登录只覆盖网页可编辑字段；进程环境、编排文件、镜像构建参数与前端容器配置属于服务器运维，须在部署端修改。设置接口的登录、内网网段与同源校验不变。

### 改动后核对

- `GET /api/settings` 顶层 `deployment_mode` 与实际部署一致；网页 `.env` 中的同名变量或请求参数不改变识别结果。
- 容器模式：默认 Compose 的 8 个注入字段、4 个前端字段与 1 个构建开关只读，前端字段值为空，`DATABASE_URL` 只显示凭证是否已配置；混合批次返回 `422` 且文件、历史不变。
- 仅未注入池参数的批次保存成功，重启后端后核对生效值。
- 原生模式保存进程注入字段仍写入备用值；其余分组行为不变。

## 已有部署升级

> **适用范围（历史 R2 操作说明）**：本节为 R2 交付包旧部署保留的升级说明，仅适用于 R2 四容器旧版；当前 R3 中间源码只限隔离模拟测试，不提供现场升级路径。

1. 留存旧镜像、私有配置、设置加密密钥与证书。本版新增 `goc-auth` 容器和 `/smc/`、`/smc_api/` 前缀，须同时更新前后端镜像、导入 `goc-auth-service:1.0.0`。旧 HTTPS 配置可以沿用。新版 `compose.yaml` 要求 `GOC_AUTH_CLIENT_KEY` 与 `GOC_VERIFY_URL` 必填，先按第 2、3 步用旧配置停旧、备份并补齐变量，之后才换用新版编排文件。
2. 暂停新提交，等待任务结束。用旧版编排文件和原配置执行 `review_compose stop frontend backend`，备份同一时点的 PostgreSQL 和持久卷。若从旧 Windows 部署迁入，先用 `project.bat --stop` 停旧服务（其流程见 main 分支），恢复原上传目录的相对路径。
3. 确认 `DATABASE_URL`、`SETTINGS_ENCRYPTION_KEY`、项目名和卷指向原部署。原密钥全部保留：`SETTINGS_ENCRYPTION_KEY`、`DOCUMENT_SERVICE_DEFAULT_TOKEN` 沿用原值；新增 `GOC_AUTH_CLIENT_KEY` 时**单独生成**32 字节随机十六进制值（勿复用其他密钥），并填写现场提供的 `GOC_VERIFY_URL`。补齐后换用新版 `compose.yaml` 和 `listeners.yaml`，先执行 `review_compose config --quiet` 确认插值通过。已有账号无需初始化，单独执行下列命令。发生错误先停止操作。

```bash
review_compose run --no-deps --rm backend python scripts/manage_database.py upgrade
review_compose run --no-deps --rm backend python scripts/manage_database.py check
review_compose up --no-build -d --wait
```

4. 从浏览器核对 `{PUBLIC_ORIGIN}/smc_api/health`（内部容器探针仍为 `/api/health`）、GOC 登录（菜单进入、换登、退出）、设置保存、文档服务探针、历史轮次、原件下载、报告、台账同步和修改历史。当前迁移 `20261213_01` 在 `platform_auth` 模式新建 `goc_sessions` 表，只保存平台会话 Cookie 的 SHA-256 摘要、三个身份字段和到期时间，不保存 GOC snc-token 或其摘要；旧账号数据不动。**回滚需先备份**：回退数据库须恢复升级前备份，仅回退程序不能还原会话行为。上一迁移 `20261212_03` 删除内部资产检索的五张派生缓存表及投影队列，并移除审计触发器中的投影入队语句；正式台账、审计、历史报告与原始文件保留。运行中遇到升级锁占用时，应先确认旧协调器已停止。

**回退。** 停止新协调器，单独保留升级后新增数据，恢复同一时间点的程序、编排文件、数据库、卷和凭证。核对增量任务、原件和通知后再开放入口。回退至 `2c572ee` 时，旧版还要求在部署层显式授权相同的文档服务 HTTP 基址。单独回退数据库迁移不能还原已清除的本机路径。

旧版 HTTPS 隔离演练记录见[任务四验收](../docs/superpowers/plans/2026-12-12-document-service-linux-cutover.md)。
