# 纳管平台容器运维（R3 安装器口径）

> **版本边界（R3 开发态）**：R3 目前只在本地隔离环境用双模拟（模拟 GOC 门户、模拟 AIOS）完成软件验证；真实 GOC、真实 AIOS 与现场环境均未验收，本地结果不构成正式交付，不宣称真实现场通过。本页只描述随包 `install.py` 的目标运维流程；已交付的 R2 四容器旧包按其随包手册（`GOC-HANDOFF.md`）维护，不要用本页命令操作 R2 部署。

首次安装见[R3 部署指南](README.md)。本页覆盖安装后的查看、配置变更、R2 受控升级、激活与回退。**所有改变运行状态的操作都由安装器完成；手工 Compose 命令只用于只读查看。**

## 配置与记录文件

安装器在包外私有目录（默认 `~/.config/regulatory-review/`，可用 `--config` 指定其他包外路径，`site.ini` 与其同目录）维护三个文件，全部 `0600`；一旦使用 `--config`，后续每条 `install.py` 命令（`--check`、`--upgrade`、`--activate`、`--reconfigure` 等）都须带同一 `--config`，下文只读查看命令的 `CFG` 也指向同一目录：

| 文件 | 谁维护 | 作用 |
| --- | --- | --- |
| `site.ini` | 现场 | 唯一输入。分组与字段见[部署指南](README.md#3-填写-site-ini9-项必填)；错误只报字段名，不回显值。 |
| `review.env` | 安装器 | 派生运行配置：site.ini 逐项换算 + 四把内部密钥 + 固定入口参数。供 Compose 读取，禁止手工编辑或回填交付包。 |
| `install.json` | 安装器 | 安装记录：阶段、模式、镜像清单、字段指纹、密钥指纹、卷清单与数据库版本。重跑与升级核对都以它和真实状态双重校验。 |

同项目安装互斥（按项目名加锁），第二个安装进程会明确退出并保持原状。

## 命令总览

| 命令 | 用途 | 前提与结果 |
| --- | --- | --- |
| `python3 install.py --init` | 生成包外 `site.ini` 模板 | 已有文件不覆盖；不动镜像、数据库或容器。 |
| `python3 install.py --check` | 只读静态预检 | 校验清单、平台与版本、端口、子网、镜像与磁盘；不导入镜像、不建容器、不连数据库。 |
| `python3 install.py` | 新装（要求空库） | 校验→预检→导入五镜像→核库→迁移→启动→自检，见[部署指南](README.md#五步新装)。 |
| `python3 install.py --upgrade` | R2 旧部署受控升级 | 需 `[upgrade]` 三项；旧四容器已 `stop`、五卷在、备份齐；以受限模式启动。见下文。 |
| `python3 install.py --activate` | 开放已完成受限核验的升级 | 仅当升级记录处于受限就绪；待办盘点 `blocking>0` 时拒绝并保持受限。 |
| `python3 install.py --reconfigure` | 显式应用 site.ini 允许变更的项 | 同版本已就绪时使用；不可变项被拒绝。 |

**重跑规则**：同版本重跑只补未完成步骤并复核健康，已健康时不会重复迁移、清会话、重建服务或重置密钥；发现 site.ini 变更会先列出字段名，须显式 `--reconfigure`。`ENVIRONMENT_ID`、`PROJECT_NAME`、`DATABASE_URL`、`GOC_VERIFY_URL`、`INGRESS_PREFIX` 与 `[upgrade]` 组为不可变项。中断后重跑按真实数据库版本、镜像与容器状态恢复，不凭进度记录跳过检查；失败保留状态与脱敏诊断，不删除数据库、卷或旧镜像。

## 健康与脱敏日志

只读查看命令（`review.env` 与 `site.ini` 同目录；项目名按 `site.ini` 的 `PROJECT_NAME`，默认 `regulatory-review`）：

```bash
CFG="$HOME/.config/regulatory-review"
review_compose() { docker compose --project-name regulatory-review --env-file "$CFG/review.env" -f /解压目录/deploy/compose.yaml "$@"; }

review_compose ps                    # 五容器应均为 Up (healthy)
review_compose logs --tail=100 backend goc-auth document-service aios-adapter frontend
curl -H 'Host: <PUBLIC_ORIGIN 主机[:端口]>' -H 'X-Forwarded-Proto: https' -H 'X-Forwarded-For: 127.0.0.1' http://127.0.0.1:8080/smc_api/health
```

宿主端口固定回环 8080；探针须同时带与 `PUBLIC_ORIGIN` 一致的 `Host` 与转发头 `X-Forwarded-Proto: https`、`X-Forwarded-For: 127.0.0.1`，只配 `Host` 会 400，三个头缺一不可。健康响应：`{"service":"regulatory-review","status":"ok"}`（数据库不可达时 `503` `status":"unavailable"`；升级受限期额外带 `"mode":"restricted"`）。不想加载编排时，可用不依赖插值的只读命令：

```bash
docker ps --filter label=com.docker.compose.project=regulatory-review --format '{{.Names}}\t{{.Status}}'
docker logs --tail 100 regulatory-review-backend-1        # 容器名 = <项目名>-<服务名>-1
docker inspect --format '{{.State.Health.Status}}' regulatory-review-backend-1
```

**日志内容边界**：平台后端日志只含请求关联号、用途枚举、阶段、耗时、状态码和错误码；适配器日志仅含 id、status、code（无阶段与耗时）。两者均不含票据、上游正文、提示词、材料或输出；`nginx-goc.conf` 对 `/smc` 两个前缀关闭访问日志，菜单回调查询串（含 snc-token）不落日志。排障先按 `task_id`、`run_id` 和时间定位，再用平台的 `x-request-id` 与文档服务的 `detail.request_id` 比对两端；登录问题按平台与 goc-auth-service 各自的 `X-Request-ID` 结合时间取证。各服务的 ID 由各服务独立生成，不保证跨服务一致，只能按时间、用途与返回值比对，不能假设同一 ID 贯通。

**外发自检（任何日志离开服务器前必做）**：先确认日志确有内容，再查敏感标记；无匹配不代表已脱敏，仍需人工复查 Cookie 值、密钥、连接串、查询串与业务正文。

```bash
review_compose logs --since 30m | wc -l                    # 第一步：输出须大于 0
review_compose logs --since 30m 2>&1 | grep -ci "snc-token" # 第二步：预期计数 0；无匹配时退出码 1 属正常
```

工单与反馈不得粘贴 `site.ini`、`review.env`、`config` 输出、连接串或任何密钥；疑似明文先以 `***` 代替再外发。

## 升级受限模式（核验期行为）

`--upgrade` 以 `REVIEW_ACTIVATION_MODE=restricted` 启动后端，安装记录记为 `restricted`：

- 除 `GET /` 与 `/api/health` 外一律 503 `UPGRADE_RESTRICTED`；健康响应带 `"mode":"restricted"`。
- 后台任务恢复、过期清理、台账同步、两类摘要、通知与历史补算全部暂停；登录入口（GOC 菜单换登）按错误响应处理，不产生业务写入。
- 核验期只允许健康探针观察、脱敏日志查看与安装器输出的待办盘点（pending 只读计数）；不能登录、不能查看既有报告、不能预览台账、不做任何合成或写入操作；不上传任何材料（含脱敏材料），不试审。
- 写操作演练不在待激活的本部署执行，只能在另一套隔离的独立副本进行，通过后才可 `--activate`。
- 完成核验后由 `python3 install.py --activate` 显式开放；激活前安装器重跑只读待办盘点，`blocking>0`（未结束任务、在途上传、台账同步或未隔离待办）时拒绝激活并保持受限。未放行的历史待办继续隔离，由现场明确放行后再激活。

## R2 向 R3 受控升级

> 仅适用于 R2 四容器旧部署向 R3 交付包升级；R2 包内的日常维护仍按其随包手册。升级全程不联网、不构建。

1. **升级前核对与备份。** 在旧部署目录用**旧编排与旧配置**执行 `docker compose stop`（只 `stop`，保留四容器与五个卷；`down` 会删容器，导致升级预检失败）。等待或安全结束在途任务后，同批完成备份并**先演练恢复再升级**：
   - `pg_dump` 数据库（按现场数据库流程）；
   - 五个数据卷 `<项目名>_uploads/outputs/logs/data/settings` 按现场可信流程在宿主机打包；
   - 原私有配置 `review.env`（R2 由初始化脚本生成，含全部密钥，0600）与旧 `compose.yaml`/`listeners.yaml`/Nginx 配置/证书；
   - 旧镜像改名或离线留存（`docker tag <旧标签> <旧标签>-backup-YYYYMMDD`），防止被新标签覆盖。
2. **填写 site.ini。** 9 项必填照常填写；R3 私有目录须与旧 env 所在目录**不同**（旧 `review.env` 只作为 `[upgrade]` 输入读取，不被改写），用 `--config` 指定非默认目录时，下文每条 `install.py` 命令都须带同一 `--config`。`DATABASE_URL`、`GOC_VERIFY_URL`、`PROJECT_NAME` 必须与原部署一致（升级核对会拒绝不一致值）。`[upgrade]` 三项填原私有配置与原编排的**绝对路径**（原 env 须为 0600），以及可核验的备份标识或位置——备份标识不能替代实际备份。只读集成与设置来源网段留空时自动沿用原配置；要调整则按[部署指南](README.md#3-填写-site-ini9-项必填)成组填写。AIOS 四项为 R3 新增、按 site.ini 填入；内部调用密钥 `AIOS_CLIENT_KEY` 由安装器生成，原 `SETTINGS_ENCRYPTION_KEY`、`GOC_AUTH_CLIENT_KEY`、文档服务 Token 原值沿用。
3. **执行升级。** `python3 install.py --upgrade`：核对旧容器与五卷归属、旧编排与容器一致、原库与原入口、原密钥齐备后，迁移数据库 `20261213_01 → 20261214_02`（写会话随迁移失效，所有人重新从菜单登录），再以**受限模式**启动五个容器并回环自检。
4. **受限核验。** 受限模式仅开放 `GET /` 与 `/api/health`：不能登录，不能查看既有报告与证据，不能预览台账，更不能发起合成审核。核验只做三件事：健康探针、脱敏日志（见上文）与安装器打印的待办盘点（pending 只读计数）；全程禁止出站，不上传任何材料（含脱敏材料），不试审。写操作演练在另一套隔离的独立副本进行，不在本部署执行。**不宣称真实链路通过**：真实 GOC 与 AIOS 的现场联调另行验收。
5. **激活。** 写入演练在隔离副本通过后，执行 `python3 install.py --activate`；待办盘点 `blocking==0` 时开放为 active 并重建容器，随后所有用户从 GOC 菜单重新登录。未放行待办保持隔离，处理完毕后再激活。

**禁止事项**：任何环节不得 `docker compose down -v`、不删除或替换五个卷、不重新生成或重置原密钥、不直接改库改绑定；把五个卷挂进检查或备份容器以外的写操作属违规，备份按宿主机流程执行。

## 回退

原则：先留存现状（升级后可能已有新增数据，先补一份同批 `pg_dump` 与卷备份），再回退；绝不使用 `down -v`。

- **未执行迁移**（容器未升级或数据库未动）：恢复旧镜像与旧编排、旧配置，启动旧部署。
- **已执行迁移**：先 `stop` 全部容器，然后**同批**恢复升级前的数据库备份与五个数据卷备份（两者须取自同一次备份，成对恢复，避免库与卷错位）；恢复库后先按现场数据库流程显式作废旧 `platform_auth.goc_sessions` 会话（如清空该表），确认旧登录态全部失效，再恢复旧密钥、旧编排与旧镜像启动；仅回退程序不能还原会话与绑定行为。
- **恢复 R2 的边界**：R2 具备模型直连能力。回退前先隔离：按现场安全规定封禁旧直连出站，并停用审核、摘要、预填、通知与试调；不能隔离后台与出站时保持停服，不得带直连出口运行。R2 回退仅用于受控恢复数据与诊断，不作为 AIOS 合规运行版本；禁止宣称回退后开放入口或恢复业务运行。
- **激活后回滚**：先停写、单独保留激活后新增数据并确认差异处理，再按上面两条恢复；禁止直接覆盖。

回退后只做恢复与诊断核对（旧版可启动、原件与历史报告可读、新增数据已单独留存）；隔离未确认前保持停服，不得据此开放入口或宣称恢复业务运行，后续动作由现场合规评审决定。

## 数据、卷与备份

| 卷 | 容器内路径 | 内容 |
| --- | --- | --- |
| `uploads` | `/app/uploads` | 原始 ZIP 与在途上传会话 |
| `outputs` | `/app/outputs` | 审核报告与导出物 |
| `logs` | `/app/logs` | 文件日志 |
| `data` | `/app/data` | 平台内部数据 |
| `settings` | `/app/settings/.env` | 网页保存的部署参数与备用值 |

- 卷名固定为 `<项目名>_<卷名>`，与项目、数据库和环境绑定共同标识部署归属；升级与回退都依赖同名卷复用。
- 备份节奏与保留策略按现场规范；数据库备份用 `pg_dump`（按现场数据库流程），卷备份在宿主机按现场可信流程打包，先停写再备份，保证同一时点。
- 网页部署设置位于 `settings` 卷的 `/app/settings/.env`，与包外 `review.env` 是两个文件；网页不会改写编排或重建容器。
- 文档解析服务限额（2 vCPU、2 GiB、单文件 40 MiB、PDF 300 页）由包内编排固定；服务故障时历史报告和原 PDF 仍可读，Office 预览可能 503，恢复并连接测试通过后再提交此前失败的审核。

## 入口与可信网段

平台固定回环发布（`127.0.0.1:8080`、`TLS_ENABLED=false`、`FRONTEND_BEHIND_PROXY=true`），TLS 终结在现场同机 Nginx；配置方法与现场职责见[部署指南的同机 Nginx 一节](README.md#同机-nginx-https-入口)。入口变化（换域名、换证书来源、调整可信网段或访问限制）时，改 `site.ini` 对应项后执行 `python3 install.py --reconfigure`，安装器列出变更字段并重建受影响容器；同步更新 GOC 菜单登记地址，保持 `Host` 与 `PUBLIC_ORIGIN` 一致。

入口限制只约束浏览器入站：平台容器经 ingress 网络仍可访问外部数据库等现场资源，放行范围须现场在宿主机防火墙或 ACL 配置，安装器不代配。后端不得直连 AIOS 或模型：AIOS 与模型出站仅限适配器容器，GOC 验票出站仅限 goc-auth；发现其他出站目标按现场网络策略封禁。

同一数据库只运行一个协调器；多套部署分开项目名、网段、端口、数据库和私有目录。只执行 `restart` 不会加载新的编排配置，编排级变更一律经安装器完成。

## 网页部署参数在容器中何时生效

设置接口在响应顶层返回部署模式 `deployment_mode`：`compose`（包内编排后端固定注入）、`container` 或 `native`。仅容器模式下的「部署参数」分组应用只读边界，其他分组与原生部署不受影响。网页保存写入 `settings` 卷的 `/app/settings/.env`。

| 归属（`managed_by`） | 涉及字段 | 修改方式 |
| --- | --- | --- |
| `environment`（进程注入） | 包内编排注入的数据库地址、启用开关、监听与挂载目录等；被注入的数据库池参数同样锁定 | 通过 `site.ini` 可变更项 + `--reconfigure`；数据库与目录变更需先迁移数据。编排文件属包内交付物，不手改。 |
| `frontend`（前端容器） | `FRONTEND_HOST`、`FRONTEND_PORT`、`VITE_API_PROXY_TARGET`、`PROXY_READ_TIMEOUT`，页面提示「请在前端容器查看」 | 前端不读取后端 settings 卷，属部署端边界；更改来源时同步核对后端允许来源。 |
| `build`（镜像构建） | `ENTITY_INFORMATION_ENABLED`，页面显示镜像内 `settings-build.json` 的记录值 | 构建参数属交付镜像口径，运行期不改；页面缺失或格式不符时显示「未知」。 |

默认未注入的数据库池与超时 5 项（连接池容量、额外连接数、连接超时、等待超时、锁超时）仍可在网页保存，写入 `/app/settings/.env` 后执行 `docker restart <项目名>-backend-1` 生效。容器模式下提交含被管理字段的保存或恢复会被整体拒绝（`422` 及各字段维护提示），文件与历史不变；复用旧卷升级时历史备用值保留但不展示、不被改写。

**权限边界**：平台会话登录只覆盖网页可编辑字段；进程环境、编排、镜像与前端容器配置属于服务器运维，经安装器或部署端修改。升级受限模式下网页属 503 `UPGRADE_RESTRICTED` 范围，激活后才可登录使用。

## 排障对照

| 现象 | 含义与处理 |
| --- | --- |
| 健康返回 `503` `status":"unavailable"` | 数据库不可达：核对连接串主机、账号与网络可达性（容器内 `127.0.0.1` 指向容器自身）。 |
| 后端报「数据库与当前部署环境不匹配」或「部署环境标识不完整」 | 环境绑定三项（环境标识、项目名、GOC 来源指纹）与库内记录不一致或缺失。恢复原值重跑；禁止改库。 |
| `goc-auth` 启动即退出（`GOC source fingerprint mismatch`） | `GOC_VERIFY_URL` 与来源指纹不一致。恢复原校验地址；不要改指纹迁就地址。 |
| `升级要求旧四容器已 stop 并保留原五卷` | 升级预检失败：确认用旧编排只执行了 `stop`、容器还在、五卷齐全；`down` 过则按回退流程恢复后重来。 |
| `原内部密钥缺失或不匹配，停止` / `发现未登记的内部配置` | 私有目录的 `review.env` 与 `install.json` 不齐或与记录不符。停止手工改动，按可信备份恢复后再重跑。 |
| 升级核验期业务请求返回 `503 UPGRADE_RESTRICTED` | 受限模式的预期行为；完成核验并 `--activate` 后开放。 |
| 外部入口 400 `Invalid proxy origin` / `Invalid request host` | `NGINX_TRUSTED_CIDRS` 与实际来源不符，或 `Host` 与 `PUBLIC_ORIGIN` 不一致；核对[入口要点](README.md#同机-nginx-https-入口)。回环探针 400 多为只配 `Host`、未同时带 `X-Forwarded-Proto`/`X-Forwarded-For` 转发头（见上文健康命令）。 |
| 登录报 `409 GOC_IDENTITY_CONFLICT` / 上传报 `409 UPLOAD_SESSION_CHANGED` | 分别为身份冲突与上传会话变更，见[登录运维](../docs/login-authentication.md#自动建档与身份冲突)；前者转现场核实账号，后者重选材料。 |
| 激活被拒「仍有未隔离待办」 | 待办盘点 `blocking>0`：按盘点输出核对未结束任务、在途上传、台账同步或未隔离待办，按现场流程处置后再激活；保持受限不开放业务。 |

排障时保持只读优先：先 `ps`/`logs` 与安装器输出定位，再决定是否重跑安装器；不要用手工 `up`/`rm` 掩盖状态不一致。
