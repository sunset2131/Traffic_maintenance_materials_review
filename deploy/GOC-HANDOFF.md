# 纳管材料预审平台 GOC 离线交付包 · 现场安装与升级手册

> **版本适用范围（2026-12-14 增补）**：本手册是 **R2 旧包（`GOC-Linux-amd64-20261213-r2.zip`）的历史交付手册，正文全部流程仅对应 R2 旧包**。R3 当前无现场升级或部署；R2 不可试审（R2 未接 AIOS，任何场景禁止试审）。R3 正式安装、升级与交付以 R3 交付包与届时手册为准，本手册不作断言。

### R3 开发者差异速查（依据平台提交 `0bb9d94`，仅供开发核对）

- **R3 新装**：`deploy/init_env.py` 第三个输入改为 **GOC `findUserByToken` 完整地址（不带参数）**，`GOC_VERIFY_URL` 由脚本写入，**不再手改地址**；脚本自动生成 `REVIEW_ENVIRONMENT_ID`（`secrets.token_hex(16)`）与 `REVIEW_GOC_SOURCE_SHA256`（该地址的 SHA-256）。
- **项目名绑定**：`REVIEW_PROJECT_NAME` 由编排按 Compose 实际项目名（`COMPOSE_PROJECT_NAME`）传入，第一次 `upgrade` 写入 `platform_auth.deployment_identity` 绑定。
- **未来从 R2 受控升级（仅首次绑定前执行一次）**：需自行生成绑定两项——`REVIEW_ENVIRONMENT_ID` 用 `python3 -c "import secrets; print(secrets.token_hex(16))"`，`REVIEW_GOC_SOURCE_SHA256` 用 `python3 -c "import hashlib; print(hashlib.sha256('https://<goc-主机>/user/passport/findUserByToken'.encode()).hexdigest())"`；保留 `-p` 原项目名和全部旧配置；**禁止重新生成环境标识、禁止直接改库、禁止改绑定**。
- **地址仅变时报错**：GOC 校验地址与指纹不符时，goc-auth 容器启动即退出并报 `GOC source fingerprint mismatch`，不接票据；后端启动与升级按环境、项目、指纹三项核对，任一不符即拒绝。

请先准备 Linux x86-64 主机、Docker Engine、带 `--wait` 和 `--pull never` 的 Compose 插件、Python 3、unzip、sha256sum 及 curl。确认可访问外接 PostgreSQL、现场 GOC，并为解压文件、镜像导入与升级备份预留空间。安装命令遇到校验失败或非零退出码时，请先排查再继续。

本手册随交付包发布。安装无需联网下载镜像或构建源码。命令中的 `<尖括号>` 表示现场填写的占位符；出现在 shell 命令里时一律写成带引号的形式，执行前把引号内整串替换为实际值（引号保留），避免 `<` 被当成重定向。下文以 `GOC-Linux-amd64-20261213-r2.zip` 为例。

**平台形态速记**：本包为 Linux/amd64 四容器离线包，登录统一从 GOC 门户菜单进入，平台内无任何密码入口；所有 GOC 用户登录后权限相同。真实 GOC 校验地址由现场提供并在配置中填写。

| 你的场景 | 从哪里开始 |
| --- | --- |
| 全新服务器安装 | 第 1 节起顺序执行 |
| 已有旧版部署升级 | 第 1～2 节校验解压后，先看第 9 节（镜像导入是其第 4 步，回到第 3 节执行） |
| 只做回滚 | 第 11 节 |
| 安装后验证与反馈 | 第 10、12、13 节 |
| 开发接手后核对运行 | 第 14 节（L1～L3、L5 只读观察，L4 为写会话的主动联调；未来验收项见 14.3） |

## 先看懂请求怎么走

**浏览器到同机 Nginx 用 HTTPS，Nginx 到前端容器用 HTTP。** 证书只配在入口 Nginx。把 `deploy/nginx-goc.conf` 引入已有的 HTTPS 站点，保留两个路径前缀，统一转到 `http://127.0.0.1:8080`。

![同机 Nginx 与四容器部署拓扑](./goc-topology.svg)

打开 `/smc/` 时，前端返回页面。页面请求 `/smc_api/` 时，前端把前缀改成 `/api/` 再发给后端。登录时后端请鉴权服务向 GOC 核实身份，成功后在 PostgreSQL 中建立平台会话。上传材料时，后端再调用文档解析服务。

### 一份配置文件，哪些需要改

新装按第 5 节运行 `python3 init_env.py` 生成 `~/.config/regulatory-review/review.env`。升级先看第 9 节，保留原配置和密钥。

| 项目 | 现场怎么填 |
| --- | --- |
| 浏览器入口 | `PUBLIC_ORIGIN=https://goc.example.com` 换成实际域名，非默认端口也要写。不要带 `/smc/` 或末尾斜杠。 |
| 同机转发 | `PUBLISH_ADDRESS=127.0.0.1`、`PUBLISH_PORT=8080`、`TLS_ENABLED=false`、`FRONTEND_BEHIND_PROXY=true`。按前端实际看到的代理来源设置 `NGINX_TRUSTED_CIDRS`，默认网络示例为 `172.30.249.1/32`。 |
| 数据库 | 初始化时输入 `DATABASE_URL`。格式见第 4 节，主机地址须从后端容器可达，不能填 `localhost`。 |
| GOC | 填写 `GOC_VERIFY_URL` 的完整校验地址，不附令牌。菜单地址为 `{PUBLIC_ORIGIN}/smc/?isAddShsncToken=true`。 |
| 容器内部 | Compose 已配好 `backend:8000`、`goc-auth:8000` 和 `document-service:8000`。无需额外映射端口。新装时自动生成的三项密钥请原样保留。 |

> 本图适用于宿主机上的 Nginx 或采用宿主机网络的 Nginx。若 Nginx 在独立桥接容器中，`127.0.0.1` 指向该容器自身，需要另行配置可达的上游地址和可信代理来源。

## 1. 交付包内容

ZIP 内共十个成员，逐项说明：

| 成员 | 说明 |
| --- | --- |
| `review-images.tar` | 四个运行镜像的 docker 归档 |
| `review-images.tar.sha256` | 归档的 SHA-256 校验文件 |
| `manifest.json` | 平台/架构、`images`/`config_ids`（键均为完整镜像标签，值分别为镜像 ID 与 config 摘要）、除 manifest 自身外成员的 SHA-256 |
| `GOC-HANDOFF.md` | 本手册 |
| `goc-topology.svg` | 部署拓扑图，可用浏览器离线打开 |
| `deploy/compose.yaml` | 四服务编排（无构建段，前后端镜像默认 `:goc`） |
| `deploy/listeners.yaml` | 前端监听形态（HTTP 8080 / HTTPS 8443 选择器） |
| `deploy/init_env.py` | 私有配置初始化脚本 |
| `deploy/.env.example` | 配置模板（密钥位全部为空） |
| `deploy/nginx-goc.conf` | 外置 Nginx 的 include 片段 |

`manifest.json` 的 `images` 与 `config_ids` 两键均以**完整镜像标签**为键（不是服务名）：`images` 记录打包机 `docker image inspect` 的镜像 ID，`config_ids` 记录归档内该标签的镜像 config 摘要。传统镜像库下两值相同；OCI/containerd 存储下现场实际 `.Id` 与任一键相符均算通过（比对见第 3 节）。四个键即：

| manifest 键（= 完整镜像标签） |
| --- |
| `regulatory-review-frontend:goc` |
| `regulatory-review-backend:goc` |
| `goc-auth-service:1.0.0` |
| `document-processing-service:offline-review-aa57d2e90b5c` |

**本包不含**：数据库及其镜像、Nginx 及其镜像、模拟服务、源码、证书、任何凭证或密钥、样本材料、测试脚本。平台配置中的密钥全部由现场生成（见第 5 节）。

### 服务与网络一览

| 服务 | 作用 | 对外端口 | 网络 |
| --- | --- | --- | --- |
| frontend | 静态页面 + Python 代理（`/smc_api/` 改写为内部 `/api` 转发 backend） | 仅 `PUBLISH_ADDRESS:PUBLISH_PORT`（HTTP 默认 8080，HTTPS 形态 8443） | ingress |
| backend | 审核 API、GOC 会话、设置 | 无宿主端口 | ingress、documents、goc |
| goc-auth | 校验 GOC snc-token（转发 `GOC_VERIFY_URL`） | 无宿主端口 | goc（保留出站访问现场 GOC） |
| document-service | 文档解析与 Markdown | 无宿主端口 | documents（内部隔离） |

防火墙只需放行：入口 Nginx 的 HTTPS 端口（现场自定），以及（临时直连形态时）平台发布端口。backend、goc-auth、document-service 均无宿主端口，不参与防火墙规则。

## 2. 校验交付包并解压

先把 ZIP 与旁边的 `…zip.sha256` 放到同一目录，依次执行（在 ZIP 所在目录）：

```bash
sha256sum -c GOC-Linux-amd64-20261213-r2.zip.sha256
# 预期输出：GOC-Linux-amd64-20261213-r2.zip: OK

unzip -q GOC-Linux-amd64-20261213-r2.zip -d goc-delivery
cd goc-delivery

sha256sum -c review-images.tar.sha256
# 预期输出：review-images.tar: OK
```

清单 `manifest.json` 记录其余 9 个文件的 SHA-256，包括手册和拓扑图。清单自身由外层 ZIP 校验覆盖。以下命令逐个检查，失败时返回非零退出码。

```bash
python3 - <<'PY'
import hashlib, json, pathlib
expected = json.loads(pathlib.Path("manifest.json").read_text())["sha256"]
bad = []
for name, digest in expected.items():
    h = hashlib.sha256()
    with open(name, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != digest:
        bad.append(name)
print("\n".join(bad) if bad else "全部成员哈希与 manifest.json 一致")
raise SystemExit(1 if bad else 0)
PY
```

任一校验失败即停止安装，按第 13 节反馈，不要导入镜像。

## 3. 导入镜像并核对

> **升级部署**：先看第 9 节，完成其前置核对、暂停写入、备份与旧标签改名（第 1～4 步）后，再回到本节执行 `docker load`。

```bash
docker load -i review-images.tar
```

预期导入四个镜像标签。不同 Docker 存储方式报告的镜像 ID 可能不同。以下脚本要求每个标签的架构为 `linux/amd64`，并且实际 ID 匹配清单中该标签的 `images` 或 `config_ids` 值。任一项失败即返回非零退出码。

```bash
python3 - <<'PY'
import json, pathlib, subprocess
tags = ("regulatory-review-frontend:goc",
        "regulatory-review-backend:goc",
        "goc-auth-service:1.0.0",
        "document-processing-service:offline-review-aa57d2e90b5c")
manifest = json.loads(pathlib.Path("manifest.json").read_text())
failed = False
for tag in tags:
    out = subprocess.run(["docker", "image", "inspect", "--format",
                          "{{.Os}}/{{.Architecture}} {{.Id}}", tag],
                         capture_output=True, text=True)
    platform, _, image_id = out.stdout.strip().partition(" ")
    ok = (out.returncode == 0 and platform == "linux/amd64"
          and image_id in (manifest["images"].get(tag), manifest["config_ids"].get(tag)))
    print(f"{'OK  ' if ok else 'FAIL'} {tag}")
    failed |= not ok
if failed:
    raise SystemExit(1)
print("四镜像与 manifest.json 一致")
PY
```

预期四行均为 `OK` 且末行输出一致；出现 `FAIL` 或非零退出码时停止安装，按第 13 节反馈。等价的手工方式是逐条执行

```bash
docker image inspect --format '{{.Id}}' regulatory-review-frontend:goc
docker image inspect --format '{{.Id}}' regulatory-review-backend:goc
docker image inspect --format '{{.Id}}' goc-auth-service:1.0.0
docker image inspect --format '{{.Id}}' document-processing-service:offline-review-aa57d2e90b5c
```

并与 `cat manifest.json` 的 `images`/`config_ids` 输出比对（两键取值不同属正常，见第 1 节）。打包时已强制 `linux/amd64`（manifest 的 `platform` 字段），上面的脚本已同时核对架构。

**升级场景注意**：升级须先完成第 9 节第 1～4 步（前置核对、暂停写入、备份、旧标签改名），再做本节 `docker load`（同名标签会被新镜像覆盖，旧 ID 只能改名保留）。

## 4. 准备外接 PostgreSQL

平台使用外部 PostgreSQL（建议 15 及以上），由现场数据库管理员按现场规范准备：

- **全新安装**：准备一个空库和具备建表权限的账号（首次启动会执行迁移建表）。
- **升级**：沿用原库与原账号，不重建、不清空。

账号与连接要求：

- 数据库主机必须能从服务器上的容器访问。**不要填 `127.0.0.1` 或 `localhost`**——容器内回环地址指向容器自身。数据库与平台同机时，填服务器自身 IP，并确认 PostgreSQL 监听该地址、访问控制放行该来源。
- 平台连接串格式：`postgresql+psycopg://用户名:编码后的密码@数据库主机:5432/库名`。密码中的 `@ : / ? # %` 等特殊字符须做百分号编码（如 `@` → `%40`）。
- 记录完整连接串备用，但它属于凭证，不要写进任何反馈或日志（见第 13 节）。

## 5. 生成配置（init_env.py）

> **R2 旧包专用**：本节与 5.1 仅对应 R2 旧包。R3（`0bb9d94`）新装时 `init_env.py` 增加第三个输入「GOC findUserByToken 完整地址（不带参数）」并自动生成 `REVIEW_ENVIRONMENT_ID` 与 `REVIEW_GOC_SOURCE_SHA256`，不再手改地址；`REVIEW_PROJECT_NAME` 按 Compose 实际项目名传入，第一次 upgrade 绑定。见开头速查。

先解压目录进入 `deploy`，执行一次初始化：

```bash
cd deploy
python3 init_env.py
```

| 提示 | 输入 |
| --- | --- |
| PostgreSQL 连接串 | 第 4 节的完整连接串；**输入时屏幕不回显** |
| 服务器 IPv4 | 平台对外服务地址（临时直连形态填服务器 IP；只在本机验证可直接回车） |

脚本把配置写到 `~/.config/regulatory-review/review.env`（权限 0600），并自动生成三个密钥：设置加密密钥、文档服务调用凭证、GOC 调用密钥。**请备份该文件且勿外传。** 再次执行不会覆盖已有文件；升级部署不要运行本脚本（脚本会拒绝覆盖，属预期）。

如需指定路径：`python3 init_env.py --output /现场私有目录/review.env`，并把下文 `ENV_FILE` 指向该路径。

### 5.1 填写 GOC 校验地址（必填）

> **R2 旧包专用**：R2 需按下文手工编辑 `review.env`；R3 新装由 `init_env.py` 第三输入写入该地址并自动生成指纹，不再手工修改（见开头速查）。

编辑 `review.env`，把 `GOC_VERIFY_URL=` 一行填为现场 GOC `findUserByToken` 校验接口的完整地址，形如：

```dotenv
GOC_VERIFY_URL=https://<goc-主机>/user/passport/findUserByToken
```

格式要求：完整 http(s) 地址，不含查询串、`#`、空白；token 由服务自动以 `?token=` 追加。**内部出站优先 https**（平台到 GOC 的服务间出站调用优先加密传输），现场 GOC 未提供 https 时才改用 http。**该行留空时编排直接拒绝启动**；格式非法时 goc-auth 容器持续 `unhealthy`（见第 12 节）。

### 5.2 选择入口形态（二选一，可先 B 后 A）

**形态 B（临时 HTTP 直连，仅用于接入 Nginx 前的匿名冒烟）**：保持初始化默认即可（`TLS_ENABLED=false`、`PUBLISH_ADDRESS=<服务器 IP>`、`PUBLIC_ORIGIN=http://<服务器 IP>:8080`，不设 `FRONTEND_BEHIND_PROXY` 与 `NGINX_TRUSTED_CIDRS`）。此形态只做匿名冒烟（`/smc_api/health`、匿名页与 `/smc_api/auth/session`），**不用真实 token**：不把 http 直连地址登记进 GOC 菜单、不发起真实登录（明文 HTTP 会暴露 snc-token）。真实登录与正式使用统一在形态 A 经 HTTPS 入口进行；此形态 Cookie 无 Secure 标志。

**形态 A（正式形态：同机 HTTPS Nginx 统一入口）**：编辑 `review.env` 为以下五行（模板中 `# FRONTEND_BEHIND_PROXY=false`、`# NGINX_TRUSTED_CIDRS=` 两行去掉注释并改值；`PUBLIC_ORIGIN` 替换初始化写入的值；初始化填过服务器 IP 时把 `PUBLISH_ADDRESS` 改回 `127.0.0.1`）：

```dotenv
TLS_ENABLED=false
FRONTEND_BEHIND_PROXY=true
NGINX_TRUSTED_CIDRS=172.30.249.1/32
PUBLIC_ORIGIN=https://<GOC 入口地址>
PUBLISH_ADDRESS=127.0.0.1
```

| 参数 | 说明 |
| --- | --- |
| `TLS_ENABLED=false` | TLS 由现场入口 Nginx 终结，平台保持 HTTP 监听。缺省为 HTTPS，必须显式写 false。 |
| `FRONTEND_BEHIND_PROXY=true` | 声明入口在外置 Nginx。必须与 `TLS_ENABLED=false` 同时设置。 |
| `NGINX_TRUSTED_CIDRS` | 前端信任的入口来源。同机 Nginx 经宿主端口转发，前端看到的来源是编排 ingress 网段的网关；默认编排为 `172.30.249.1/32`（若自定义过 `INGRESS_PREFIX` 则为 `<前缀>.1/32`），该网关值仅按默认编排举例，以现场实际 ingress 网关为准（可用 `docker network inspect regulatory-review_ingress` 核对）。只填精确网段：填错会导致经入口的请求全部 400；填宽网段会让伪造的转发头生效，影响限速与来源判定。 |
| `PUBLIC_ORIGIN` | 浏览器实际访问的完整来源：协议 + 主机 + 端口（443/80 默认端口时省略），**无路径、无结尾斜杠**。必须与浏览器地址、菜单登记地址完全一致，否则平台返回 400。 |
| `PUBLISH_ADDRESS=127.0.0.1` | 平台端口只绑定本机，外网唯一入口是 Nginx。`PUBLISH_PORT` 保持默认 8080（与第 7 节片段的 `proxy_pass` 对应）。 |

修改任何环境后，用第 6 节命令重建相关容器生效（`restart` 不加载新编排）。

### 5.3 可选配置

`deploy/.env.example`（初始化时已并入 `review.env`）中注释项按需启用：外部台账专用凭证（`AUTH_ASSET_LEDGER_TOKEN` 等）、自定义网段（`INGRESS_PREFIX`、`SETTINGS_ALLOWED_CLIENT_CIDRS`）、文档服务锁定、Markdown 展示开关。模板中构建相关条目（如 `NPM_REGISTRY`）在本离线包不适用，仅构建机使用。

## 6. 校验编排并启动

```bash
cd "$HOME/goc-delivery/deploy"   # 示例路径：把引号内整串替换为实际解压目录，引号保留
ENV_FILE="$HOME/.config/regulatory-review/review.env"
review_compose() { docker compose -f compose.yaml --env-file "$ENV_FILE" "$@"; }

review_compose config --quiet
review_compose config --images
```

`-f compose.yaml` 固定使用包内编排，不读取部署目录中可能残留的旧 compose/override 文件。`config --quiet` 静默通过即插值与编排合法；`config --images` 的输出必须逐行等于第 1 节的四个完整镜像标签，出现 `:local` 或其他标签说明 shell 导出或 env 文件存在镜像覆盖变量（`PLATFORM_FRONTEND_IMAGE`、`PLATFORM_BACKEND_IMAGE`、`GOC_AUTH_IMAGE`、`DOCUMENT_SERVICE_IMAGE`），删除或注释后再查。**全新安装**先迁移再启动（迁移 `run` 加 `--pull never`，镜像缺失直接报错、绝不联网补拉）：

```bash
review_compose run --no-deps --rm --pull never backend python scripts/manage_database.py upgrade
review_compose run --no-deps --rm --pull never backend python scripts/manage_database.py check
```

**升级部署**在第 9 节内执行同样两条命令，此处跳过。**启动前边界（R2）**：R2 未接 AIOS。启动前先按现场安全规定隔离本服务器的模型直连出口与后台外发任务（审核、摘要、预填、通知、试调）；不能隔离直连或后台时保持停服，不启动。仅停前端容器不能阻止后台任务消费。

随后启动（不构建、不联网拉取镜像）：

```bash
review_compose up --no-build --pull never -d --wait
review_compose ps
```

预期 `frontend`、`backend`、`goc-auth`、`document-service` 均为 `healthy`（`running`）。注意在支持隐藏输入的终端外执行时避免同名环境变量覆盖文件配置；配置文件保持 0600。

| 启动异常 | 处理 |
| --- | --- |
| `config`/`up` 报变量缺失（点名 `GOC_VERIFY_URL`、`GOC_AUTH_CLIENT_KEY`、`DATABASE_URL`、`PUBLIC_ORIGIN`、`SETTINGS_ENCRYPTION_KEY` 等） | 编排在插值阶段即拒绝，容器未创建。按报错补齐 `review.env` 后重来。 |
| `goc-auth` 一直 `unhealthy` | `review_compose logs --tail=50 goc-auth`；503 `SERVICE_NOT_CONFIGURED` 说明 `GOC_VERIFY_URL` 格式非法（含查询串、缺主机等），修正后 `up` 重建。 |
| `backend` `unhealthy` | 健康探针同时探测数据库：核对第 4 节连接串与网络可达性；`review_compose logs --tail=50 backend`。 |
| 端口被占用 | 默认发布 `127.0.0.1:8080`；改 `PUBLISH_PORT` 时同步改 `PUBLIC_ORIGIN` 端口与 `nginx-goc.conf` 的 `proxy_pass`。 |

## 7. 接入同机 HTTPS Nginx（形态 A）

本包交付的 `deploy/nginx-goc.conf` 是 include 片段，并入现场 GOC 门户站点的 `server` 块（该块已有 TLS 证书与监听）：

```nginx
# 现场 GOC 门户 server 块内
include /现场路径/nginx-goc.conf;
```

```bash
nginx -t && nginx -s reload
```

片段已自带以下行为，现场不要改动：

- 只匹配 `^/smc(?:_api)?(?:/|$)`：`/smc/` 转发页面与静态资源，`/smc_api/` 转发接口；门户自身其余路径不受影响，平台内部 `/api` 前缀不对外暴露。
- `proxy_pass http://127.0.0.1:8080`：与 `PUBLISH_PORT` 默认值对应；若改过端口，同步改这一行。
- 透传 `Host`（含端口）；以 `$remote_addr` 覆盖 `X-Forwarded-For`、以 `$scheme` 覆盖 `X-Forwarded-Proto`（浏览器伪造的转发头一律不生效），清空 `Referer`，关闭请求/响应缓冲，读超时 600 秒。
- **对这两个前缀关闭访问日志**（`access_log off`）：GOC 菜单回调网址的查询串含 snc-token，任何记录完整请求的日志都会落 token。不要为 `/smc` 前缀重新开启含 `$request`/`$args` 的访问日志；站点其他位置的日志不受影响。

现场负责的事项：

- **TLS**：使用现场入口既有证书，覆盖浏览器访问入口用的域名/IP；若入口为自签内网证书，需提前在用户终端信任。
- **来源限制**：平台不做浏览器来源限制，登录后所有 GOC 用户同权，入口即权限边界。请在入口 Nginx（allow/deny）或防火墙上限制可访问 `/smc/` 与 `/smc_api/` 两个前缀（片段同时匹配二者）的来源网段，并保持 8080 端口仅本机可达。
- **Host 一致**：片段透传浏览器 `Host`，平台要求其与 `PUBLIC_ORIGIN` 一致；用户从 IP 和域名两种地址访问会造成 400，请固定一种并同步菜单登记。

若入口 Nginx 与平台不同机（非本手册主线）：`NGINX_TRUSTED_CIDRS` 填 Nginx 主机地址的 `/32`，`PUBLISH_ADDRESS` 改为本机对外可达地址，并只对该 Nginx 主机放行平台端口。

## 8. 登记 GOC 菜单入口

在 GOC 门户把本平台应用地址登记为：

```
{PUBLIC_ORIGIN}/smc/?isAddShsncToken=true
```

用户从 GOC 菜单进入后，门户跳转到该地址并附 `snc-token` 参数，平台自动换取会话完成登录。浏览器直接打开 `{PUBLIC_ORIGIN}/smc/` 时，未过期会话直接恢复工作台；无会话则显示「当前未登录本平台」并提示从 GOC 菜单进入。本平台没有本地密码登录与管理员账号；退出（页面右上角）只退出本平台，不影响门户状态；换人可由下一位用户直接从菜单重新进入，前一会话立即失效。

## 9. 已有部署升级（保留项目名、卷与密钥）

> **R2 旧包专用**：本节仅对应 R2 旧包之间的既有部署升级；R3 当前无现场升级或部署。未来从 R2 受控升级到 R3 时，环境绑定三项须在**首次绑定前**生成：`REVIEW_ENVIRONMENT_ID` 用 `secrets.token_hex(16)`，`REVIEW_GOC_SOURCE_SHA256` 用 `hashlib.sha256(GOC 校验地址.encode()).hexdigest()`，`REVIEW_PROJECT_NAME` 沿用 `-p` 原项目名，并保留全部旧配置；**禁止重新生成标识、直接改库或改绑定**。地址仅变时 goc-auth 启动即报 `GOC source fingerprint mismatch`，后端按环境、项目、指纹核对。见开头速查。

适用于从旧版本纳管平台升级到本包。原则：**原项目名、卷、数据库、原密钥全部沿用；绝不执行 `docker compose down -v`。**

1. **前置核对**：在服务器执行 `docker compose ls`，记录旧部署的项目名与编排文件路径；`docker image inspect` 记录旧镜像 ID。本包编排固定项目名 `regulatory-review`；若旧项目名不同（例如早期手工项目），后文 `review_compose()` 定义改为 `docker compose -p <旧项目名> -f compose.yaml --env-file "$ENV_FILE" "$@"`，保证沿用旧卷。启动前用 `docker volume ls | grep <项目名>` 确认将复用的卷名。
2. **暂停写入**：先停写再备份，保证备份内容此后不再变化。在旧部署目录用旧编排与旧配置执行 `docker compose --env-file <旧env> stop`（仅 stop，保留容器与卷）。旧 Windows 原生部署先按其原有流程停止。
3. **备份**：写入停止后，按第 11.1 节完成全套备份（原 env、旧编排与证书、`pg_dump`、五个数据卷按现场可信流程、旧镜像改名）。
4. **防覆盖**：对四个镜像标签逐一执行 `docker image inspect <标签>`，已存在的先改名备份（第 11.1 节第 5 条），再回到第 3 节导入新镜像并核对 ID。
5. **沿用并补齐配置**：继续使用原 `review.env`（路径不变，`ENV_FILE` 指向它）。保留原有 `DATABASE_URL`、`SETTINGS_ENCRYPTION_KEY`、`DOCUMENT_SERVICE_DEFAULT_TOKEN`（**勿重新生成**）、原 `PUBLISH_*`/`TLS_*`/网段设置；**新增两行**：

   ```dotenv
   GOC_AUTH_CLIENT_KEY=<新随机 64 位十六进制>
   GOC_VERIFY_URL=<现场 GOC 校验地址>
   ```

   密钥生成（现场终端，勿复用其他密钥，勿写进任何脚本或反馈）：

   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```

   入口如切换为形态 A，同步按第 5.2 节调整三行入口配置。原 HTTPS 直连配置可以沿用；但接入外置 Nginx 时必须改为 HTTP 监听 + behind-proxy 组合。
6. **换用包内编排**：把包内 `deploy/compose.yaml`、`deploy/listeners.yaml`、`deploy/nginx-goc.conf` 放入部署目录（`init_env.py`、`.env.example` 无需覆盖已有配置；本包编排新增 `goc-auth` 服务并要求 `GOC_AUTH_CLIENT_KEY`/`GOC_VERIFY_URL` 必填），执行 `review_compose config --quiet` 与 `review_compose config --images`——后者输出必须恰为四个交付标签；旧 env 中如有 `PLATFORM_FRONTEND_IMAGE`/`PLATFORM_BACKEND_IMAGE`/`GOC_AUTH_IMAGE`/`DOCUMENT_SERVICE_IMAGE` 镜像覆盖行，删除或注释（shell 导出同理）后再查。
7. **迁移并启动**：

   ```bash
   review_compose run --no-deps --rm --pull never backend python scripts/manage_database.py upgrade
   review_compose run --no-deps --rm --pull never backend python scripts/manage_database.py check
   review_compose up --no-build --pull never -d --wait
   review_compose ps
   ```

8. **验证**：按第 10 节全项核对，另加历史数据抽查：历史审核轮次、原件下载、报告与证据预览、台账同步、修改历史。升级迁移在 `platform_auth` 模式新增 `goc_sessions` 表（仅保存会话 Cookie 摘要、三个身份字段与到期时间），历史账号与旧表数据不动；旧版浏览器书签需更新为 `{PUBLIC_ORIGIN}/smc/` 入口。

## 10. 访问验证清单

按顺序执行，全部通过再交付使用；第 12 项无历史报告时记「未验证」，如实记录，不视为异常，也不得写作「通过」：

| # | 操作 | 预期 |
| --- | --- | --- |
| 1 | `review_compose ps` | 四容器 healthy |
| 2 | 完成登录测试后检查各层日志。先确认日志确有内容（`review_compose logs --since 30m \| wc -l` 输出大于 0），再统计关键字：`review_compose logs --since 30m 2>&1 \| grep -ci "snc-token"` | 预期计数为 0。grep 无匹配时退出码为 1。日志为空或计数 0 都不代表已脱敏；需在现场继续检查其他凭证、会话值和代理查询串是否已脱敏。 |
| 3 | 服务器本机探针。形态 A：`curl -sS -w '\nHTTP %{http_code}\n' -H 'X-Forwarded-Proto: https' -H 'X-Forwarded-For: 127.0.0.1' -H 'Host: <PUBLIC_ORIGIN 去掉 https://>' http://127.0.0.1:8080/smc_api/health`；形态 B 直连：`curl -sS -w '\nHTTP %{http_code}\n' -H 'Host: <PUBLIC_ORIGIN 去掉 http://>' http://127.0.0.1:8080/smc_api/health` | 200 `{"service":"regulatory-review","status":"ok"}`（`-w` 尾行回显 `HTTP 200`；与后端实际响应一致，同时验证数据库连通；`Host` 须与 `PUBLIC_ORIGIN` 一致，形态 A 的 `X-Forwarded-For` 须为单个合法 IP。不要手动复制会话 Cookie 冒充登录态测试，登录项一律走 GOC 菜单） |
| 4 | `curl -sS -w '\nHTTP %{http_code}\n' "https://<入口地址>/smc_api/health"`（引号内占位符整串替换为实际入口地址；形态 B 无外部 HTTPS，本项记「不适用」） | 200 同上 |
| 5 | 在无现存会话的浏览器窗口打开 `{PUBLIC_ORIGIN}/smc/` | 显示「当前未登录本平台」并提示从 GOC 菜单进入，页面无任何密码输入 |
| 6 | `{PUBLIC_ORIGIN}/smc_api/auth/session` | `{"state":"anonymous"}` |
| 7 | 从 GOC 菜单进入 | 自动登录，界面显示 GOC 姓名；地址栏被立即清理为 `/smc/`（无 `isAddShsncToken`、无 `snc-token`） |
| 8 | 浏览器开发者工具核对 | Cookie `goc_review_session` 属性 `HttpOnly; SameSite=Lax; Path=/smc_api`，HTTPS 下含 `Secure`；页面响应头含 `Referrer-Policy: no-referrer` |
| 9 | 在同一浏览器另一个标签页由第二位 GOC 用户从菜单进入 | 新身份生效，切回原标签时同步为第二位用户。请勿复制或传递 Cookie。 |
| 10 | 页面退出 | 回到匿名；门户登录状态不受影响 |
| 11 | 设置页「文档解析服务」连接测试 | 返回 `ok`（地址 `http://document-service:8000`，Token 已自动配置） |
| 12 | 在禁止出站前提下核对既有报告与证据预览。**不发起任何试审、不上传任何材料**（含脱敏材料）：R2 未接 AIOS，任何场景都禁止试审调用旧模型或发送材料 | 既有报告与证据预览正常打开（文档服务限额 2 vCPU/2 GiB、单文件 40 MiB、PDF 300 页）；无历史报告时记「未验证」。正式合成审核只能在 R3 接入 AIOS 后进行 |

验证产生的任何材料先脱敏再外发（第 13 节）。

## 11. 备份与回滚

### 11.1 备份（升级前必做，回滚依据）

| 内容 | 命令/方式 |
| --- | --- |
| 私有配置 | 复制 `review.env`（0600）到离线保管处；含全部密钥，勿进日志与反馈 |
| 旧编排与证书 | 复制旧 `compose.yaml`/`listeners.yaml`/证书目录/现场 Nginx 配置 |
| 数据库 | 在数据库主机执行 `pg_dump -Fc -U '<用户>' -h '<主机>' -p 5432 '<库名>' > review-$(date +%Y%m%d-%H%M).dump`（占位符连引号整体替换为现场值；按现场数据库流程） |
| 数据卷 | 先 `docker volume ls`（必要时 `docker volume inspect`）确认五个原卷 `<项目名>_uploads/outputs/logs/data/settings`。**不得依赖本包尚未导入的交付镜像运行备份容器**，按现场可信流程在宿主机直接打包，示例（需 root）：`for v in uploads outputs logs data settings; do tar czf "volume-$v-$(date +%Y%m%d).tgz" -C "$(docker volume inspect -f '{{.Mountpoint}}' <项目名>_$v)" .; done` |
| 旧镜像 | 对将被覆盖的标签：`docker tag <旧标签> <旧标签>-backup-$(date +%Y%m%d)`（或 `docker image save` 离线留存）。备份标签统一为 `<旧标签>-backup-YYYYMMDD`，回滚（第 11.2 节）按同名标签恢复 |

### 11.2 回滚步骤

原则：先留存现状（升级后可能已有新增审核数据，先补一份 `pg_dump` 与卷备份），再回退；绝不使用 `down -v`。

- **未执行迁移**（容器已换、数据库未动）：

  ```bash
  review_compose stop
  docker tag regulatory-review-frontend:goc-backup-YYYYMMDD regulatory-review-frontend:goc   # 其余镜像同理，标签与第 11.1 节备份命名一致
  # 恢复旧 compose.yaml/listeners.yaml 与旧 env
  review_compose up --no-build -d --wait
  ```

- **已执行迁移**（数据库结构已变化）：先 `review_compose stop` 全部容器；数据库与数据卷**同步恢复**——按现场数据库流程恢复升级前的 `pg_dump` 备份，并同批把五个数据卷恢复为升级前备份（两者须取自同一次备份、成对恢复，避免库与卷状态错位），再按上一条恢复旧镜像与旧编排并启动。仅回退程序不能还原会话行为，库与卷的同步恢复不可省略。
- 回滚后重启 R2 前，先按第 6 节启动前边界复核模型直连出口与后台任务隔离；不能隔离则保持停服。
- 回滚后核对：旧版功能、原件与历史报告可访问、新增数据已单独留存；确认无误后再放开入口。

## 12. 现场核实项与错误码对照

**真实 GOC 接口细节以现场实测为准**。如有字段差异，请按本节定位并按第 13 节反馈给交付方。

### 12.1 错误码对照

> **R2 旧包专用**：本表仅对应 R2 旧包。R3 新增报错：GOC 校验地址与 `REVIEW_GOC_SOURCE_SHA256` 指纹不符时，goc-auth 启动即报 `GOC source fingerprint mismatch`（容器退出、不接票据）；后端按环境、项目、指纹核对，不符时报「数据库与当前部署环境不匹配，已拒绝启动或升级」。见开头速查。

| 位置 | 状态码 | 错误码/表现 | 含义 | 现场动作 |
| --- | --- | --- | --- | --- |
| 平台登录 | 400 | `AUTH_INVALID_INPUT` | 登录参数无效（token 含空白、缺失等）。**常见根因：GOC 回调未把 token 中的 `+` 编码为 `%2B`** | 记录回调参数名与 token 字符特征（**勿贴 token 值**），反馈交付方 |
| 平台登录 | 401 | `GOC_TOKEN_INVALID` | GOC 判定 snc-token 无效 | 确认从菜单进入、token 未过期；核对 GOC 账号状态 |
| 平台登录 | 429 | `AUTH_RATE_LIMITED` | 后端限流：同一来源 1 分钟内换登请求超过 120 次（**成功请求同样计数**；响应带 `Retry-After: 60`） | 等待 1 分钟再试；勿重试压测 |
| 平台登录 | 502 | `GOC_BAD_RESPONSE` | GOC 响应与约定不符（字段名、业务码、重定向、压缩等） | 记录时间点与 `X-Request-ID`，反馈交付方核对字段映射 |
| 平台登录 | 502 | `GOC_UNAVAILABLE` | goc-auth 连不上 GOC，或 GOC 返回 429/5xx | 用 12.2 探针确认出站连通（不调用真实校验接口）；GOC 返回 429/5xx 时向现场 GOC 管理员核实服务状态 |
| 平台登录 | 503 | `AUTH_UNAVAILABLE` | goc-auth 配置错误，或平台与 goc-auth 密钥不一致 | 核对 `GOC_AUTH_CLIENT_KEY`（编排已自动把同值登记服务端，勿手动改动单侧）；查 `review_compose logs goc-auth` |
| 平台登录 | 504 | `GOC_TIMEOUT` | GOC 验证超时（服务侧 5 秒、平台侧 8 秒总时限） | 确认 GOC 响应时长与网络时延 |
| goc-auth 探针 | 503 | `SERVICE_NOT_CONFIGURED`（容器 unhealthy） | `GOC_VERIFY_URL` 缺失或格式非法 | 修正为完整 http(s) 地址、无查询串，重建容器 |
| 前端入口 | 400 | `Invalid proxy origin` / `Invalid request host` | `NGINX_TRUSTED_CIDRS` 不符，或 `Host` 与 `PUBLIC_ORIGIN` 不一致 | 逐项核对第 5.2 节五行配置与 Nginx 透传 |
| 平台 | 403 | `AUTH_ORIGIN_FORBIDDEN` | 请求 Origin 与平台当前地址不符 | 核对 `PUBLIC_ORIGIN` 与菜单登记地址一致 |
| 平台健康 | 503 | `{"service":"regulatory-review","status":"unavailable"}` | 数据库不可达 | 按第 6 节数据库异常处理 |

### 12.2 goc-auth 到 GOC 出站连通性探针（诊断 `GOC_UNAVAILABLE` 用）

探针**不调用真实 GOC 校验接口**、不发送任何 token，也不输出或记录响应正文，只从 goc-auth 容器内确认到 GOC 主机的 DNS 解析与 TCP 连通：

```bash
review_compose exec -T goc-auth python -c "
import os, socket
from urllib.parse import urlsplit
u = urlsplit(os.environ['GOC_VERIFY_URL'])
port = u.port or (443 if u.scheme == 'https' else 80)
try:
    socket.create_connection((u.hostname, port), 5).close()
except OSError as error:
    print('unreachable:', error)
else:
    print('reachable:', u.hostname, port)
"
```

输出 `reachable` 说明 goc-auth 容器到 GOC 主机的 DNS 与 TCP 链路可用；`unreachable` 或超时需检查 GOC 地址、DNS、防火墙与路由。GOC 应用层返回 429/5xx 不属网络连通问题，向现场 GOC 管理员核实，平台侧不做接口级探查。

### 12.3 字段与行为核实清单（首次联调逐项记录进反馈）

- 回调参数名实测：`snc-token` / `snc_token` / 其他；`isAddShsncToken` 的语义。
- token 字符特征：是否含 `+` `/` `=` 等；GOC 是否已按 `%2B` 等百分号编码（**平台要求回调 URL 中的 `+` 必须编码为 `%2B`，否则登录报 `AUTH_INVALID_INPUT`**）。不要提供 token 本身。
- GOC 校验响应字段名与稳定性：`username` 与 `userName` 是否并存、是否可能不一致；`alias`/`nickname` 是否存在；`userId` 的类型与取值；业务码 `msgCode`/`code` 成功值是否恒为整数 200，除 401/403 外是否有其他"token 无效"语义的业务码。
- token 无效时 GOC 返回的 HTTP 状态分布（恒 200 + 业务码，还是出现 4xx/5xx）。
- 当前适配按 `GET ?token=` 发起请求。请确认 GOC、代理及监控系统均已对查询串脱敏，并确认是否支持改用 POST 或请求头传递。
- 现场访问要求：IP 白名单、证书信任、限流与建议超时；联调环境地址与有效/无效测试 token 的获取方式。

### 12.4 TLS、日志与会话核对

- 证书覆盖入口域名/IP，浏览器无告警；页面与接口同源全站 HTTPS。
- Cookie 属性、`Referrer-Policy: no-referrer`、地址栏净化见第 10 节 #7～#8；token 不入浏览器存储（Cookie/localStorage/sessionStorage 均无）。
- 会话有效期 8 小时，过期后回到匿名并要求从菜单重新进入。
- 各层日志（入口 Nginx、frontend/backend/goc-auth/document-service 容器）均不含 snc-token、密钥、Cookie 值；反馈日志片段前先自行检查脱敏。

## 13. 反馈模板（脱敏）

问题排查与验收结论请按以下模板回传。**脱敏规则：不得包含 snc-token 或任何 token 值、Cookie 值、`GOC_AUTH_CLIENT_KEY` 等任何密钥、`DATABASE_URL`/连接串、`review.env` 内容；日志片段先删去上述内容；GOC 地址可只写主机名或网段。**

```text
站点/环境：
日期：
交付包文件名与 SHA-256 前 8 位：GOC-Linux-amd64-20261213-r2.zip /
安装类型：新装 / 升级（原版本：____）

步骤核对（是/否/不适用）：
[ ] zip 与 tar 校验通过
[ ] 四镜像 ID 与 manifest.json 的 images/config_ids 一致（linux/amd64）
[ ] review_compose config --quiet 通过，config --images 与四标签一致
[ ] 四容器 healthy（附 review_compose ps 输出）
[ ] /smc_api/health 200（形态 A 经入口）
[ ] 匿名页提示正常、无密码界面
[ ] GOC 菜单进入登录成功（显示名：____）
[ ] 换登/退出正常
[ ] Cookie 属性与 Referrer-Policy 符合第 10 节
[ ] 日志无 snc-token（grep 计数 0）
[ ] 设置页文档服务测试 ok
[ ] 既有报告与证据预览核对（禁止出站前提下；禁止试审与上传材料；无历史记录记「未验证」）

问题记录（如有）：
- 现象与时间点：
- 状态码与错误码（如 AUTH_INVALID_INPUT / GOC_TOKEN_INVALID / GOC_BAD_RESPONSE /
  GOC_UNAVAILABLE / GOC_TIMEOUT / AUTH_RATE_LIMITED / SERVICE_NOT_CONFIGURED /
  Invalid proxy origin / AUTH_ORIGIN_FORBIDDEN）：
- 相关容器日志片段（已脱敏）：
- X-Request-ID（如可见）：

GOC 侧信息（勿提供 token 本身）：
- 回调参数名实测：snc-token / snc_token / 其他：____
- token 是否含 + / = / 字符：____；GOC 是否按 %2B 编码：____
- GOC_VERIFY_URL 主机（可脱敏）：____
- 登录失败时 GOC 侧返回（如可得）：HTTP ____ 业务码 ____
- 第 12.3 节其余核实项结论：
```

## 14. 交给开发后的运行检查（开发接手逐层观察）

本节供接手已交付部署的开发人员在现场核对「系统现在是否正常运行」，逐层记录结果与异常所在服务，不改动配置与容器。其中 L1～L3、L5 为**只读观察**；L4 GOC 登录、换人与退出为**主动联调**——每次登录都会在数据库写入并撤销平台会话，不是只读操作，执行前先与部署负责人确认现场允许写会话。它与第 10 节分工不同——第 10 节是交付验收清单，本节是接手后的运行观察入口，结论按 14.4 模板脱敏回传。前提：该部署已按本手册安装并通过第 10 节验收。

所有命令在包内 `deploy` 目录执行；新开终端先重述第 6 节定义（`review_compose` 即 `docker compose -f compose.yaml --env-file "$ENV_FILE" …`）：

```bash
cd "$HOME/goc-delivery/deploy"   # 示例路径：把引号内整串替换为实际解压目录，引号保留
ENV_FILE="$HOME/.config/regulatory-review/review.env"
review_compose() { docker compose -f compose.yaml --env-file "$ENV_FILE" "$@"; }
```

**只读边界（操作前必读）**：

- 不执行 `docker compose stop`/`down`（尤其禁止 `down -v`），不删除镜像、卷、网络，不运行 `docker system prune` 等清理命令。
- 不直接操作数据库（不手工增删改任何表）；会话与身份状态以接口和页面为准。
- 不向系统提交任何材料（含脱敏材料）；**禁止发起任何试审**——R2 未接 AIOS，任何场景都禁止试审调用旧模型或发送材料，脱敏试审同样禁止。报告核对改为在禁止出站前提下打开既有报告与证据预览，无历史记录记「未验证」（第 10 节 #12 口径）。
- 任何变更（改 `review.env`、重建容器、迁移、回滚）不属于本节范围；确需变更时先按第 11.1 节备份，再由部署负责人按第 5～6、9 节流程执行。
- 登录一律从 GOC 菜单进入，不复制 Cookie、不用 `curl` 伪造登录态；两位测试账号记录为「用户A」「用户B」，不写真实姓名。

### 14.1 逐层检查

**L1 容器与编排状态**

```bash
review_compose ps -a
```

- 正常：`frontend`、`backend`、`goc-auth`、`document-service` 四行状态均为 `Up` 且含 `healthy`。`ps -a` 同时列出已退出的服务，出现 `Exited` 时先记录退出码与时间再排查，不自行重启或清理。
- 异常先查：某服务 `unhealthy`/`exited` → 用 `review_compose logs --tail=50 <服务名>` 定向查看（见 14.2）。`goc-auth` 多为 `GOC_VERIFY_URL` 配置问题（第 6 节异常表）；`backend` 多为数据库连通（第 4 节）；`frontend` 先核对端口占用与编排（第 6 节）。列表出现不明项目或旧容器时记录并反馈，不自行清理；如需核对本机全部 Compose 项目，用 `docker compose ls`（只读）。
- 可选（不做任何改动）：`review_compose config --quiet` 静默通过说明当前 `review.env` 与包内编排仍可一起解析；报变量缺失说明配置被改动过，交回部署负责人，观察者不代改。

**L2 健康探针（本机 + 外部 HTTPS 入口；外部项仅形态 A）**

先按第 5.2 节确认当前形态，再执行两级探针（第 10 节 #3～#4）。占位符均已带引号：执行前把引号内整串替换为实际值，引号保留，含空格或特殊字符也安全。

```bash
# 服务器本机（形态 A）：
curl -sS -w '\nHTTP %{http_code}\n' -H 'X-Forwarded-Proto: https' -H 'X-Forwarded-For: 127.0.0.1' \
  -H 'Host: <PUBLIC_ORIGIN 去掉 https://>' http://127.0.0.1:8080/smc_api/health
# 服务器本机（形态 B 临时直连）：
curl -sS -w '\nHTTP %{http_code}\n' -H 'Host: <PUBLIC_ORIGIN 去掉 http://>' http://127.0.0.1:8080/smc_api/health
# 外部 HTTPS 入口（仅形态 A；形态 B 无外部 HTTPS 入口，本项记「不适用」）：
curl -sS -w '\nHTTP %{http_code}\n' "https://<入口地址>/smc_api/health"
```

- 正常：两级均为 200 `{"service":"regulatory-review","status":"ok"}`，`-w` 尾行回显 `HTTP 200`。
- 异常先查：本机 503 `status":"unavailable"` → 数据库链路（backend 日志、第 4 节）；外部不通而本机正常 → 入口 Nginx（`nginx -t`、include 片段）与 `PUBLISH_ADDRESS:PUBLISH_PORT`；外部 400 `Invalid proxy origin`/`Invalid request host` → `NGINX_TRUSTED_CIDRS` 与 `Host`/`PUBLIC_ORIGIN` 一致性（第 12.1 节）。

**L3 匿名会话**

```bash
# 形态 A（外部 HTTPS 入口）：
curl -sS -w '\nHTTP %{http_code}\n' "https://<入口地址>/smc_api/auth/session"
# 形态 B（无外部 HTTPS，在服务器本机直连）：
curl -sS -w '\nHTTP %{http_code}\n' "http://127.0.0.1:8080/smc_api/auth/session"
```

- 正常：`{"state":"anonymous"}`（`-w` 尾行回显 `HTTP 200`）；且在无现存会话的浏览器窗口打开 `{PUBLIC_ORIGIN}/smc/` 显示「当前未登录本平台」并提示从 GOC 菜单进入（第 10 节 #5～#6）。
- 异常先查：接口报错或非匿名 → backend（会话查询、数据库）；页面异常 → frontend（容器状态、浏览器缓存）。

**L4 GOC 登录、换人与退出**（主动联调，非只读：登录、换登、退出都会在数据库写入并撤销平台会话；需现场 GOC 环境与两位测试账号、浏览器操作，执行前确认现场允许写会话）

1. 用户A 从 GOC 菜单进入：自动登录，界面显示 GOC 姓名，地址栏立即净化为 `/smc/`（无 `isAddShsncToken`、无 `snc-token`）。
2. 同一浏览器另一标签由用户B 从菜单进入：新身份生效，切回原标签时同步为用户B（第 10 节 #9）。
3. 用户B 从页面右上角退出：回到匿名；门户登录状态不受影响（第 8 节）。

- 正常：三步均如上；期间 `/smc_api/auth/session` 相应从已登录变为匿名。
- 异常先查：登录失败按第 12.1 节错误码对照——`GOC_TOKEN_INVALID`/`GOC_TIMEOUT`/`GOC_UNAVAILABLE` 先看 goc-auth 与出站连通（第 12.2 节探针）；`GOC_BAD_RESPONSE` 记时间点与 `X-Request-ID` 反馈交付方；`AUTH_INVALID_INPUT` 先核对回调 `+` 编码；`AUTH_RATE_LIMITED` 等 1 分钟再试；退出后仍已登录 → backend 日志。
- R2 边界：登录只写平台会话，不建本地用户档案；同一登录名重复登录不建档、也无冲突判定——同名自动建档与 `409 GOC_IDENTITY_CONFLICT` 属 R3 未来验收项（14.3），勿据 R2 行为下结论。所有 GOC 用户登录后权限相同。
- 需复核 Cookie 属性、`Referrer-Policy: no-referrer` 与地址栏净化时，按第 10 节 #7～#8 执行；勿复制或传递 Cookie。

**L5 报告与证据预览（链路观察）**

- 操作：设置页「文档解析服务」连接测试（第 10 节 #11）；随后在禁止出站前提下打开既有报告与证据预览（第 10 节 #12 口径）。**不上传任何材料、不发起任何试审**（含脱敏试审）：R2 未接 AIOS，任何场景都禁止试审调用旧模型或发送材料。
- 正常：连接测试返回 `ok`；既有报告与证据预览正常打开。无历史报告时本项如实记「未验证」，不代表链路异常，也不得写作通过。
- 异常先查：连接测试失败 → backend 与 document-service 日志；既有报告打不开 → backend（文档服务限额 2 vCPU/2 GiB、单文件 40 MiB、PDF 300 页）。
- 边界：本层只验证链路连通与既有报告可读，不构成 AI 能力验收；正式合成审核只能在 R3 接入 AIOS 后进行（见 14.3）。

### 14.2 日志现场查看与排错

按服务查看（用 `--tail`/`--since` 限范围，不要长时间无人值守地跟随输出）：

```bash
review_compose logs --tail=100 backend
review_compose logs --tail=100 goc-auth
review_compose logs --tail=100 document-service
review_compose logs --tail=100 frontend
review_compose logs --since 30m backend
```

对齐一次报错：记下错误响应中的 `X-Request-ID`（如返回）与时间点，再到各服务日志查同一时间点。入口 Nginx 对 `/smc` 前缀关闭访问日志（第 7 节），平台侧以容器日志为准；不要为取证在入口 Nginx 重新开启含查询串的访问日志。

隐私自检（外发任何日志前必做；先确认日志存在，无结果不能代表脱敏）：

```bash
review_compose logs --since 30m | wc -l   # 第一步：确认日志确有内容，输出须大于 0
review_compose logs --since 30m 2>&1 | grep -ci "snc-token"
# 第二步：预期计数 0；grep 无匹配时退出码为 1，属正常
```

第一步输出为 0（日志为空）或第二步计数 0 都不代表已脱敏：先确认日志确有内容，再逐项人工检查疑似 Cookie 值、密钥、连接串、查询串与业务正文。计数非 0，或日志中出现上述明文时，先按 14.4 规则脱敏再外发。

排错起点速查：

| 症状 | 先看 | 常见原因 |
| --- | --- | --- |
| `goc-auth` unhealthy | goc-auth 日志 | `GOC_VERIFY_URL` 缺失或格式非法（503 `SERVICE_NOT_CONFIGURED`） |
| `backend` unhealthy | backend 日志、第 4 节 | 数据库不可达或连接串问题 |
| 登录 `GOC_UNAVAILABLE` | 第 12.2 节出站探针、goc-auth 日志 | 到 GOC 的 DNS/TCP 不通，或 GOC 侧 429/5xx |
| 登录 `GOC_BAD_RESPONSE` | backend 日志 + `X-Request-ID` | GOC 响应与约定不符，反馈交付方核对 |
| 上传/解析失败 | document-service、backend 日志 | 超限额（40 MiB/300 页）或解析异常 |
| 页面/外部探针不通 | 入口 Nginx、`review_compose ps` | Nginx 配置或前端容器状态 |

容器内只执行只读命令；唯一建议的容器内操作是第 12.2 节出站探针。

### 14.3 能力边界与未来验收项（R3）

本节观察对象是已交付的 R2 四容器包。下表能力 **R2 未包含**：不要在 R2 上执行，也不要据 R2 行为判定其通过；R3 是否实现、如何验收以 R3 交付包与届时手册为准，本手册不作断言。

| 未来验收项（R3 范围） | 内容 | R2 现状 |
| --- | --- | --- |
| R3 五服务 | 新增 AIOS 适配器等共五个运行镜像及配套交付包 | 本包只有四容器 |
| AIOS 真实一次合成审核 | 经适配器接入真实 AIOS 后，以获准的合成材料完成一次完整审核并现场签收 | R2 未接 AIOS，不作为 AIOS 合规运行版本，其输出不作为 AIOS 合规证据；正式合成审核只能在 R3 接好 AIOS 后进行 |
| 安装器命令 | `python3 install.py --init/--check/--upgrade/--activate` 与 `site.ini` 单文件配置 | 包内无 `install.py`，本包按第 5～6 节 `init_env.py` + Compose 流程 |
| 三种状态区分 | 安装结果分「应用 / Nginx 外部入口 / 现场联调」三态展示与分别签收 | R2 无对应输出，验收口径见第 10、13 节 |
| 同名自动建档与身份冲突 | 同名建档、`409 GOC_IDENTITY_CONFLICT`、`X-Upload-Session-Tag` 双标签恢复 | R2 登录只建会话，无档案与冲突判定 |

第 10 节 #12 的既有报告核对与本节 L5 只用于链路观察，均不等于上述任何一项验收通过。

### 14.4 观察结果反馈（脱敏）

**回传前必须删除**（出现即先脱敏再发送）：

- 任何密钥与凭证：`GOC_AUTH_CLIENT_KEY`、`DOCUMENT_SERVICE_DEFAULT_TOKEN`、`DATABASE_URL`/连接串、`review.env` 的任何内容。
- Cookie 值（含 `goc_review_session` 的任何取值），只可写属性名（如 `Secure`、`HttpOnly`）。
- URL 查询串（尤其含 `snc-token` 的回调与菜单地址），只写路径与参数名（如 `/smc/?isAddShsncToken=true`）。
- 业务正文：材料内容、报告正文、检查项明细、提示词与模型返回原文。
- 真实姓名与 GOC 显示名：用「用户A/用户B」或岗位代称；GOC 地址可只写主机名或网段。
- 日志片段先按上述规则删改；包文件名与摘要以前期校验记录为准（第 2 节）。

```text
观察对象：GOC-Linux-amd64-20261213-r2.zip（SHA-256 前 8 位：________）
观察日期与时间（现场时区）：
接手形态：形态 A（HTTPS Nginx 入口）/ 形态 B（临时 HTTP 直连）

逐层结果（正常 / 异常 / 未执行，未执行注明原因）：
[ ] L1 review_compose ps -a：四容器 Up/healthy（如列出 Exited，记录明细）
[ ] L2 本机探针 /smc_api/health：200 ok
[ ] L2 外部 HTTPS /smc_api/health：200 ok
[ ] L3 匿名页提示与 {"state":"anonymous"}
[ ] L4 GOC 菜单登录成功（测试账号代称：用户A）
[ ] L4 换人（用户A→用户B）与退出正常
[ ] L5 文档解析服务测试 ok
[ ] L5 既有报告与证据预览核对（禁止出站前提下；无历史记录记「未验证」）
[ ] 14.2 日志 grep snc-token 计数 0；未见密钥/Cookie/查询串/业务正文明文

异常层补充：
- 现象与时间点：
- 涉及服务（frontend/backend/goc-auth/document-service）：
- 状态码与错误码：
- X-Request-ID（如可见）：
- 日志片段（已按本节规则脱敏）：
- 现场已尝试的排查与初步判断：
```

结论只陈述已执行的检查与实际观察结果；未执行的层如实标注，不写「通过」。

## 15. 边界与说明

- **真实接口未知**：真实 GOC 的回调参数、响应字段与业务码以现场实测为准；平台登录契约不变，字段级差异由交付方按既定口径调整，现场不做代码修改。
- **无密码入口**：平台没有本地密码登录、没有管理员账号；唯一入口是 GOC 菜单。忘记登录或换人，都从 GOC 菜单重新进入。
- **同权**：所有 GOC 用户登录后权限完全相同，平台不做角色区分；访问范围收敛靠入口来源限制（现场 Nginx/防火墙）与 GOC 账号本身。
- **外网来源限制**：平台不限制浏览器来源网段；入口允许哪些来源访问，由现场入口配置决定。`PUBLISH_ADDRESS=127.0.0.1` 保证平台端口不直接暴露。
- **R2 未接 AIOS，禁止试审**：任何场景都禁止发起试审（含脱敏试审），不让审核调用旧模型，也不向平台上传任何材料；报告核对以既有报告与证据预览为准，无历史记录记「未验证」。正式合成审核只能在 R3 接入 AIOS 后进行。
- **AIOS 未变更**：本包不包含、也不改动任何 AIOS 组件。
- 平台会话有效期 8 小时；退出仅退出本平台；历史数据在升级中不迁移不清理。
- 本包不含数据库、Nginx 及其镜像、模拟服务、源码、证书、凭证或样本；遇到手册与现场实际不符时，以现场安全规定优先，并按第 13 节反馈。
