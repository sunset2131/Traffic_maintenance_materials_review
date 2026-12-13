# 第四阶段：GOC 现场交付包（2026-12-13）

> 状态：方案。本文只写第四阶段的目标、方案、风险与验收条件，不在此宣告任何完成情况；实施与验收以工作区代码、测试与回归记录为准。第三阶段（登录整体切换 GOC、PostgreSQL 会话、外置入口）见 `2026-12-13-goc-platform.md`，第一阶段冻结契约见 `docs/superpowers/specs/2026-12-13-goc-auth-service-design.md`。本阶段基于平台 GOC 分支 `3336333` 与独立服务仓库 `10-goc-auth-service` 的 `7431f58` 交付物打包，真实 GOC 联调留现场。

## 一、背景与目标

第三阶段完成后平台已无本地密码登录，仅能从 GOC 门户菜单进入；GOC 现场需要一份不联网、不在现场构建、不含凭证的 Linux/amd64 离线包。本阶段产出与目标：

1. **一条命令出包**：`python3 deploy/package_goc.py outputs/GOC-Linux-amd64-20261213-r2.zip`，同时产出旁边同名 `.zip.sha256`。
2. **只封四个运行镜像**：`regulatory-review-frontend:goc`、`regulatory-review-backend:goc`、`goc-auth-service:1.0.0`、`document-processing-service:offline-review-aa57d2e90b5c`；不含模拟、私有 env、数据库、Nginx 镜像、源码仓库、凭证或样本材料。
3. **自包含现场手册**：`GOC-HANDOFF.md` 随包置于根目录，现场只看包内文件即可完成校验、导入、配置、启动、升级、回滚与脱敏反馈；手册不提本机路径与内部历史。
4. **真实 GOC 留现场**：包内不含任何真实 GOC 地址；`GOC_VERIFY_URL` 由现场填写，字段与返回码按手册现场核实清单核对。

## 二、交付包内容

| 成员（ZIP 内路径） | 说明 |
| --- | --- |
| `review-images.tar` | 四镜像 `docker image save` 归档 |
| `review-images.tar.sha256` | `sha256sum` 旁车（仅含 `review-images.tar` 文件名） |
| `manifest.json` | `platform`（linux/amd64）、`images`/`config_ids`（键均为完整镜像标签，绝非服务名）、除 manifest 自身外 8 成员的 SHA-256 |
| `GOC-HANDOFF.md` | 现场手册（自包含外发文件） |
| `goc-topology.svg` | 同机 Nginx 与四容器部署拓扑 |
| `deploy/compose.yaml` | 去掉 `build`，前后端默认镜像 `:local`→`:goc` |
| `deploy/listeners.yaml` | 前端监听形态选择（原样携带） |
| `deploy/init_env.py` | 私有配置初始化（原样携带） |
| `deploy/.env.example` | 空密钥位模板，镜像注释同步 `:goc` |
| `deploy/nginx-goc.conf` | 外置 Nginx include 片段（原样携带） |

旁车 `outputs/GOC-Linux-amd64-20261213-r2.zip.sha256` 仅含 `<sha256>  GOC-Linux-amd64-20261213-r2.zip` 一行，供 `sha256sum -c`。ZIP 内不含上述之外任何文件。

## 三、打包脚本行为（deploy/package_goc.py）

命令：`python3 deploy/package_goc.py outputs/GOC-Linux-amd64-20261213-r2.zip`（Python 3.12；目标 ZIP 与旁车必须均不存在，否则拒绝且不留半成品）。脚本分四步，任一步失败立即中止并清理临时目录：

1. **prepare（文件改写与守卫）**：把 `deploy/` 下五个部署文件、手册和拓扑图复制到临时目录，手册与拓扑图置于包根目录；`compose.yaml` 删除恰好两个 `build:` 块（数量不符即拒绝）；`compose.yaml` 与 `.env.example` 中两个平台镜像 `:local` 各恰出现一次后替换为 `:goc`；`.env.example` 的非注释有效行必须与原始 9 行原值逐字一致（`DATABASE_URL=`、`PUBLISH_ADDRESS=127.0.0.1`、`PUBLIC_ORIGIN=http://127.0.0.1:8080`、`SETTINGS_ENCRYPTION_KEY=`、`DOCUMENT_SERVICE_DEFAULT_TOKEN=`、`GOC_AUTH_CLIENT_KEY=`、`GOC_VERIFY_URL=`、`DOCUMENT_CLIENT_TOKENS=…`、`TLS_ENABLED=false`）：填入密钥值或新增生效变量都拒绝打包。
2. **镜像导出与自检**。用 `docker image inspect` 确认四个镜像均为 `linux/amd64`，记录 `{{.Id}}`，再用 `docker image save` 生成 `review-images.tar`。传统归档按 `manifest.json` 核对标签、层文件和配置摘要。只有 OCI 索引时，按 `index.json` 逐个核对四个标签、清单与配置摘要、层文件是否存在，镜像 ID 须匹配清单或配置摘要。混合归档的配置摘要与打包机 ID 不同时，继续核对 OCI 索引，并比对两种格式下的配置摘要。
3. **清单与 ZIP**：写 `review-images.tar.sha256` 与 `manifest.json`（`platform`/`images`/`config_ids`/`sha256` 四键；`images`/`config_ids` 均以完整镜像标签为键——前者是 `inspect .Id`，后者是 tar 内 config 摘要；`sha256` 覆盖除 manifest 自身外的 9 个成员），独占模式建 ZIP（DEFLATE，共 10 个成员），再重开 ZIP 校验成员清单与逐成员 SHA-256，解包除 tar 外全部成员。
4. **离线编排核验**：在仅保留 `PATH/HOME/DOCKER_HOST/XDG_RUNTIME_DIR` 的干净环境里，用解包出的 `init_env.py` `render` 生成指向 `db.invalid`、`GOC_VERIFY_URL=https://goc.invalid/...` 的临时 env，对包内 `compose.yaml` 执行 `docker compose --env-file … config --format json`：四服务镜像精确等于交付标签、无任何 `build`、端口恰为 `[("frontend","127.0.0.1","8080",8080)]`。

成功后以硬链接落盘 ZIP 与旁车（先临时目录后链接，防半成品），打印 `PASS image IDs, ZIP hashes, offline Compose, loopback ports` 与旁车内容。

**构建机准备**。按平台 `3336333` 构建前后端镜像，按独立鉴权库 `7431f58` 构建鉴权镜像，另备第 1 节所列文档处理镜像。`deploy/check_goc_stack.py` 对上述四个标签运行模拟 GOC 回归。运行 `python3 deploy/test_package_goc.py -v` 可离线执行 5 项打包测试。运行 `python3 -m unittest discover -s deploy -v` 可执行包括配置初始化在内的 12 项测试，完整运行需要 Docker Compose。

## 四、现场手册（deploy/GOC-HANDOFF.md）

按包根目录自包含外发文件撰写：不提本机路径、提交号与内部仓库名，不出现任何密钥或真实 GOC 地址，逐项对照包内 `compose.yaml`/`listeners.yaml`/`init_env.py`/`.env.example`/`nginx-goc.conf` 与 `manifest.json` 结构，全部给可照做命令与预期结果。覆盖：

- 包内容表与网络/端口一览；`sha256sum -c` ZIP 旁车、tar 旁车、manifest 成员哈希（覆盖除 manifest 自身外的 8 成员，流式核对，失败非零）；解压。
- `docker load` 后遍历四个完整标签核对 OS/架构 `linux/amd64` 与实际 `.Id`（对 `manifest.json` 的 `images`/`config_ids` 两键比对，OCI 与传统存储取值均通过，失败非零）。
- 外接 PostgreSQL：建库建账号口径、DSN 格式（`postgresql+psycopg://用户:编码后密码@主机:5432/库名`、特殊字符 URL 编码、禁 `127.0.0.1`）、升级沿用原库。
- `python3 init_env.py` 交互（隐藏输入、0600 输出、拒绝覆盖）、`GOC_VERIFY_URL` 填写与格式约束（内部出站优先 https）、同机 HTTPS Nginx 形态五行入口配置（`TLS_ENABLED=false`、`FRONTEND_BEHIND_PROXY=true`、`NGINX_TRUSTED_CIDRS=<ingress 网关>/32`、`PUBLIC_ORIGIN=https://入口`、`PUBLISH_ADDRESS=127.0.0.1`）与临时 HTTP 直连形态（仅匿名冒烟、不用真实 token）的取舍。
- `docker compose -f compose.yaml --env-file … config --quiet` 与 `config --images`（逐行核对四交付标签、清理旧 env/shell 镜像覆盖变量）、迁移 `upgrade`+`check`（`run --pull never`）、`up --no-build --pull never -d --wait`、`ps` 四容器 healthy；`nginx-goc.conf` include 进现场 GOC server 块、`nginx -t`/reload；转发头以 `$remote_addr`/`$scheme` 覆盖、来源限制含 `/smc_api/`、日志脱敏归现场。
- 菜单登记 `{PUBLIC_ORIGIN}/smc/?isAddShsncToken=true`（仅 HTTPS 形态）；匿名页、健康检查（直连探针补 `X-Forwarded-For: 127.0.0.1`，核对后端实际响应，不复制会话 Cookie）、登录、换登、退出、Cookie 属性（Secure/HttpOnly/SameSite=Lax/Path=/smc_api）、`Referrer-Policy: no-referrer`、地址栏净化、日志无 snc-token 的验证清单。
- 旧环境升级：前置核对（沿用原项目名 `name: regulatory-review`）→ 旧编排 stop（先停写）→ 备份（原 env、证书、`pg_dump`、五卷按现场可信流程打包、旧镜像改名）→ 同名标签防覆盖改名 → load/核对 → 沿用卷与原密钥，仅新增 `GOC_AUTH_CLIENT_KEY`（单独随机生成）与 `GOC_VERIFY_URL` → 迁移 → 起新版；回滚分未迁移/已迁移两路，已迁移路同步恢复卷与数据库、备份标签前后对齐，绝不用 `down -v`。
- 现场核实：返回码对照（400 `AUTH_INVALID_INPUT`、401 `GOC_TOKEN_INVALID`、429 `AUTH_RATE_LIMITED`（每来源每分钟 120 次换登请求、含成功）、502 `GOC_BAD_RESPONSE`/`GOC_UNAVAILABLE`、503 `AUTH_UNAVAILABLE`/`SERVICE_NOT_CONFIGURED`、504 `GOC_TIMEOUT`、前端 400 Invalid proxy origin/request host）、出站连通探针不调用真实 GOC 校验接口、与字段（username/userName、alias/nickname、userId、msgCode）、TLS、日志、会话、加号编码（`+` 须为 `%2B`）。
- 脱敏反馈模板与边界声明（真实接口未知、无密码入口、同权、外网来源限制归现场、AIOS 未变更）。

## 五、风险与对策

| 风险 | 对策 |
| --- | --- |
| compose 改写破坏编排 | 删除块数量与 `:local` 出现次数硬校验；改写后经 `config --format json` 全量核验镜像与端口 |
| 模板被填入真实值或加变量封进包 | `.env.example` 非注释有效行必须与原始 9 行原值逐字一致，否则拒绝打包 |
| 镜像标签或架构不符 | inspect 强制 `linux/amd64`；tar 内 RepoTags/Config 摘要反向核验（OCI 与传统两路）；手册要求现场再对 `images`/`config_ids` 两键核对 ID 与架构，失败非零 |
| 现场同名标签旧镜像被覆盖 | 手册要求 load 前对已有同名标签先改名备份，load 后比对 ID |
| 现场误用旧 env 缺新必填变量 | compose 插值阶段即报具体变量名；手册列出缺失表现与补齐方法 |
| 加号编码等真实 GOC 差异 | 平台契约冻结；现场按清单记录参数名与 token 字符特征（不含 token 值），字段级出入由交付侧按 spec 调整提取/映射 |
| 包内手册夹带内部信息 | 手册只引用包内文件与占位符；打包自检不复核手册语义，落盘前人工复查 |

## 六、验收条件

1. `python3 deploy/package_goc.py outputs/GOC-Linux-amd64-20261213-r2.zip` 产出 ZIP 与旁车；目标已存在时拒绝且不产生半成品。
2. ZIP 成员恰为第二节十项；全新目录解压后 `sha256sum -c` 两份旁车与 manifest 成员哈希（除 manifest 自身外 9 项）全部通过。
3. `manifest.json` 的 `images`/`config_ids` 以完整镜像标签为键；`docker load` 后各标签实际 `.Id` 与两键之一相符、架构均 `linux/amd64`。
4. 包内 `compose.yaml` 无 `build`、前后端默认镜像为 `:goc`、`.env.example` 无任何已填密钥；渲染 env 后 `docker compose config` 镜像精确等于四标签、端口仅 `127.0.0.1:8080→8080`。
5. `python3 -m unittest discover -s deploy` 通过；构建机 `deploy/check_goc_stack.py` 对同一组镜像回归通过（Mock GOC，不计真实 GOC 验收）。
6. `GOC-HANDOFF.md` 位于包根目录，自包含、不含本机路径/内部历史/任何密钥，命令与包内文件一致可照做。
7. 交付文件不含现场密钥、真实 GOC 地址或数据库凭证。本阶段不执行现场部署。

## 七、边界与里程碑

- **出包准备**。先将本方案及 `deploy/GOC-HANDOFF.md` 定稿，打包工具会校验并复制现场手册。实际验收结果见 `docs/GOC-交付与验收报告.md`。
- **随后**：构建机按第三节出包并复核 → 现场按手册安装与升级 → 现场反馈按模板回传，字段级出入由交付侧按冻结契约调整。
- **不做**：真实 GOC 联调、AIOS、Windows/原生形态、源码或数据库随包、任何私有凭证出库；包内不含模拟服务、Nginx 及其镜像。
