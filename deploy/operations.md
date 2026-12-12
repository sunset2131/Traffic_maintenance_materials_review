# 纳管平台容器运维

首次安装见[快速部署](README.md)。以下命令在 `deploy` 目录执行。请将配置文件路径改成这套部署实际使用的位置。旧版可能使用 `/etc/regulatory-review/review.env`。

```bash
ENV_FILE="$HOME/.config/regulatory-review/review.env"
review_compose() { docker compose --env-file "$ENV_FILE" "$@"; }
review_compose config --quiet
```

使用干净的终端，避免同名环境变量覆盖文件配置。配置文件权限设为 `0600`。`config --quiet` 只校验编排，分享日志时不要附带完整配置或密钥。

## 准备镜像

平台只构建 `frontend` 和 `backend`。从[独立文档服务](https://github.com/sunset2131/document-processing-service)的发布方获取镜像包。使用默认版本时，导入后核对 revision 是否为 `aa57d2e90b5ca59e0e9fdddeff802fe9744a1154`。

```bash
docker load -i /path/to/document-service.tar
docker image inspect document-processing-service:offline-review-aa57d2e90b5c \
  --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'
```

可通过 `PLATFORM_FRONTEND_IMAGE`、`PLATFORM_BACKEND_IMAGE`、`DOCUMENT_SERVICE_IMAGE` 指定独立镜像标签。构建前后端时保持 `ENTITY_INFORMATION_ENABLED` 一致。

构建默认从 `https://registry.npmjs.org/` 下载锁文件指定版本，并校验完整性。内网构建机可以在私有 env 文件设置 `NPM_REGISTRY=https://npm.example.com/`，两个目标会共用此构建参数。请使用可从构建网络访问的地址，不在 URL 中放凭证。下面的备用命令需要手工给两条 `docker build` 传入相同的 `--build-arg NPM_REGISTRY=https://npm.example.com/` 才能使用自选仓库。

### 无 buildx 的构建机

优先使用 `review_compose build frontend backend`。若 Docker 仅提供旧构建器，可在 `deploy` 目录执行以下命令。示例使用默认镜像名及功能开关。

```bash
DOCKER_BUILDKIT=0 docker build -f Dockerfile --target frontend -t regulatory-review-frontend:local ..
DOCKER_BUILDKIT=0 docker build -f Dockerfile --target backend -t regulatory-review-backend:local ..
```

构建需要访问 npm、PyPI、Debian 软件源。若网络受限，在可联网的构建机完成构建后离线交付。

### 离线交付

两台机器的 CPU 架构须匹配。构建机导出三个镜像，记录镜像 ID 和文件摘要。

```bash
docker image save -o review-images.tar regulatory-review-frontend:local \
  regulatory-review-backend:local document-processing-service:offline-review-aa57d2e90b5c
sha256sum review-images.tar > review-images.tar.sha256
```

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

平台的浏览器入口、后端访问文档服务的 URL、外部台账 API 的凭证要求相互独立。浏览器使用 HTTP 时，外部台账专用 Bearer 凭证仍须通过 HTTPS 调用。

**证书权限。** 前端以 UID/GID 10001 运行。若使用专门为平台准备的证书副本，可按下例授权。不要改变其他系统共用的私钥权限。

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

**如何修改和恢复**

- 默认显示为「文件配置」。若想使用另一套服务，在网页同时提交新地址和匹配的新 Token。网页操作不会改写文档服务的授权表。保留 PostgreSQL 和原加密密钥时，重建容器后网页覆盖仍然生效。
- 要回到同机服务，在网页选择成对恢复文件配置，保存后测试「已保存设置」。若进程或 `/app/settings/.env` 已显式设置任一服务字段，自动配对会停用，先核对原有配置来源。
- 同机换密前排空任务。使用模板引用时，只更新私有配置的 `DOCUMENT_SERVICE_DEFAULT_TOKEN`，使用新的 32 字节随机十六进制值。执行 `review_compose up --no-build -d --wait` 重建相关容器，检查是否仍有网页覆盖并测试连接。手动管理 JSON 映射时须同步更新服务端授权。
- 旧版独立映射仍有效。未设置自动变量时，平台继续读取原来的网页或部署配置。升级已有系统无需运行初始化命令。

## 日常操作

| 目的 | 命令 |
| --- | --- |
| 查看状态 | `review_compose ps` |
| 查看日志 | `review_compose logs --tail=100 frontend backend document-service` |
| 停止服务 | `review_compose stop` |
| 启动或应用配置 | `review_compose up --no-build -d --wait` |

切换 HTTP 与 HTTPS 会改变来源配置，需等在途任务结束后重新执行 `up`。只执行 `restart` 不会加载新的编排配置。

- 同一数据库只运行一个协调器。多套环境应分开项目名、网段、端口、数据库和私有配置。保持原部署的 Compose 项目名以复用卷，默认名为 `regulatory-review`。
- PostgreSQL 保存审核结果、台账和网页凭证密文。保留 `uploads`、`outputs`、`logs`、`data`、`settings` 五个卷。网页部署设置位于 `/app/settings/.env`，文件日志位于 `/app/logs`。升级不要使用 `down -v`。
- 文档服务默认 2 vCPU、2 GiB，单文件 40 MiB，PDF 300 页。服务故障时历史报告和原 PDF 仍可查看，Office 预览可能返回 503。服务恢复、连接测试通过后再提交失败的审核。
- Compose 默认启用资产检索与索引，沿用开关名 `ASSET_QA_ENABLED`。内置问答已移除，旧模型凭据不再读取。外部助手的数据接口配置不受影响。索引重建失败时旧快照仍可读。需要重新排队时，先用实际轮次记录 ID 预检，再对确认的失败项执行第二条命令。

```bash
review_compose exec backend python scripts/backfill_asset_indexes.py --run-id "${RUN_ID:?请先指定轮次记录 ID}"
review_compose exec backend python scripts/backfill_asset_indexes.py --run-id "$RUN_ID" --apply --retry-failed
```

## 已有部署升级

1. 留存旧镜像、私有配置、设置加密密钥与证书。用同版本的 `compose.yaml` 和 `listeners.yaml` 准备新镜像，首次引入 HTTP 选项时务必更新前端镜像。旧 HTTPS 配置可以沿用。
2. 暂停新提交，等待任务结束。执行 `review_compose stop frontend backend`，备份同一时点的 PostgreSQL 和持久卷。若从 Windows 迁入，先用 `project.bat --stop` 停旧服务，恢复原上传目录的相对路径。
3. 确认 `DATABASE_URL`、`SETTINGS_ENCRYPTION_KEY`、项目名和卷指向原部署，单独执行下列命令。发生错误先停止操作。已有管理员无需再次初始化。

```bash
review_compose run --no-deps --rm backend python scripts/manage_database.py upgrade
review_compose run --no-deps --rm backend python scripts/manage_database.py check
review_compose up --no-build -d --wait
```

4. 核对 `/api/health`、管理员登录、设置保存、文档服务探针、历史轮次、原件下载、报告和索引。当前迁移 `20261212_02` 将 ZIP 编码移入「审核与任务」，清除废弃的本机转换工具配置。运行中遇到升级锁占用时，应先确认旧协调器已停止。

**回退。** 停止新协调器，单独保留升级后新增数据，恢复同一时间点的程序、编排文件、数据库、卷和凭证。核对增量任务、原件和通知后再开放入口。回退至 `2c572ee` 时，旧版还要求在部署层显式授权相同的文档服务 HTTP 基址。单独回退数据库迁移不能还原已清除的本机路径。

旧版 HTTPS 隔离演练记录见[任务四验收](../docs/superpowers/plans/2026-12-12-document-service-linux-cutover.md)。
