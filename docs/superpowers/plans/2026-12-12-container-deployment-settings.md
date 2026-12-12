# 容器部署参数的网页只读边界

## 目标

容器部署（项目 Compose 或后端镜像单独运行）时，「系统设置 → 部署参数」分组如实反映各配置的归属：由容器环境注入、独立前端容器或镜像构建参数管理的字段只读，网页不再提供改写；网页仍可调整未注入的数据库连接池与超时等参数，写入后端设置卷并在重启后生效。原生部署保留原有的备用值语义。页面根据顶层 `deployment_mode` 展示部署方式，按字段的 `read_only` 判断是否允许编辑。

本文只更新文档；实现由并行任务进行，验收结论另行记录，不在此标注已上线。

## 实施方案

1. 部署模式只依据后端进程启动快照 `config.STARTUP_ENV`：`PLATFORM_DEPLOYMENT_MODE=compose`（项目 `compose.yaml` 后端服务固定注入）或 `container`（backend Dockerfile `ENV` 预置）生效；两者都没有时，存在 `/.dockerenv` 或 `/run/.containerenv` 兜底识别为 `container`；否则 `native`。不从网页可编辑的 `.env`、请求参数或任何其他来源推断。
2. `GET /api/settings` 与 `PATCH /api/settings/groups/{group}` 的响应在顶层返回 `deployment_mode`（`compose`/`container`/`native`），分组结构不变。
3. 仅容器模式（`compose`/`container`）的 `deployment` 组应用统一只读策略，其他分组和原生模式不受影响：
   - `managed_by:"environment"`：进程注入的字段一律 `read_only:true`；任何数据库池参数若被注入同样锁定。
   - `managed_by:"frontend"`：独立前端容器的 `FRONTEND_HOST`、`FRONTEND_PORT`、`VITE_API_PROXY_TARGET`、`PROXY_READ_TIMEOUT` 恒为该归属，返回 `value:null`，后端看不到前端实际监听。
   - `managed_by:"build"`：`ENTITY_INFORMATION_ENABLED` 读取后端镜像内的 `settings-build.json`，严格布尔才显示，否则 `null` 表示未知；该记录不能当作实际前端容器在用的开关状态。
4. 接口保留原 `source` 供兼容，页面按 `managed_by` 展示实际维护位置。锁定字段`pending=false`，不再返回 `next_*`/`file_*`；`DATABASE_URL` 只返回 `secret_configured`。复用旧卷时，`.env` 内的历史备用值保留在文件中，既不展示也不被改写。
5. 默认 Compose 部署锁定 8+4+1 个字段：8 个进程注入（后端监听地址与端口、自动重载、数据库连接、上传/输出/日志目录、Markdown 开关）+ 4 个前端容器字段 + 1 个构建开关。数据库池与超时 5 项（连接池容量、额外连接数、连接超时、等待超时、锁超时）默认未注入，网页保存写入后端卷 `/app/settings/.env`，重启后端容器后生效；未启用的参数维持原有状态。
6. 容器模式下，PATCH 提交被管理字段的 `set`、`restore_file` 或混合批次都在指令校验阶段整体拒绝，返回 `422` 与 `detail.fields` 中每个字段的维护提示；草稿测试同样拒绝。原生部署保留「进程注入字段保存备用值」的原语义。
7. 文档同步：替换旧的「网页标为进程环境控制的字段只保存备用值」说明，补部署端升级重建相关镜像的操作、网页管理员与服务器运维的权限边界及简要核对清单；[运行设置](../../../docs/runtime-settings.md)、[后端接口清单](../../../docs/backend-api-inventory.md)、[前端接口指南](../../../docs/frontend-api-guide.md)、[部署指南](../../../deploy/README.md) 在各自范围引用，不重复展开。

## 自问自答后的实施决策

### 第一轮　模式从哪里来

1. **能否用 `PLATFORM_ENV_FILE`、网页 `.env` 或请求判断容器部署？** 不能。识别只读 `config.STARTUP_ENV`（加载可编辑配置文件之前的进程快照）：网页 `.env` 写入同名变量不改变结果，请求参数也不参与。`compose.yaml` 是唯一声明 `compose` 的地方，backend Dockerfile 预置 `container`，两者都缺时用容器标记文件兜底，镜像单独运行也能识别。
2. **原生 Windows 部署会误判吗？** 不会。无 `PLATFORM_DEPLOYMENT_MODE` 且无容器标记时返回 `native`，部署参数分组保持现有行为：进程注入字段在网页保存备用值到项目根目录 `.env`。

### 第二轮　锁什么、给页面看什么

3. **前端四个字段为什么在容器模式恒锁定且值为空？** 前端是独立容器，不读取后端设置卷；后端进程环境里的 `FRONTEND_PORT` 等值只描述后端自己收到的注入，不能代表前端容器实际监听，展示会误导，因此返回 `value:null`，修改入口在前端服务的部署配置。
4. **`ENTITY_INFORMATION_ENABLED` 显示镜像记录还是实际状态？** 只显示后端镜像内 `settings-build.json` 的记录：严格布尔才返回，缺失或类型不符返回 `null`。前后端镜像可能分别构建，记录不保证等于实际前端在用的开关；修改必须重建并更新镜像，不能用网页替代。
5. **锁定字段还返回哪些键？** 保留 `source`；`pending=false`，无 `next_value`/`next_secret_configured`/`file_value`/`file_secret_configured`；`DATABASE_URL` 作为秘密字段只返回 `secret_configured`，连接串不出现在响应中。
6. **网页还能改部署组的哪些项？** 默认 Compose 可调整 5 项数据库连接池和超时参数。修改写入 `/app/settings/.env`，重启后端生效。未启用的功能保持原有状态。锁定字段与未注入字段混合提交时按整批拒绝处理。

### 第三轮　拒绝与升级

7. **混合批次怎么处理？** 整批拒绝。指令校验阶段对每个被管理字段记录维护提示，返回 `422` 与 `detail.fields`；文件、历史和生效值都不变，管理员分开提交未注入字段即可。
8. **升级重建涉及哪些镜像和容器？** 改 Compose 注入的环境变量重建后端容器；改前端监听或代理重建前端容器并核对后端允许来源；改构建开关须用同一构建参数重建前端与后端两个镜像并更新部署。升级复用旧卷时保留 `.env` 中的历史备用值，不在网页展示，也不被网页改写。
9. **权限边界如何划分？** 管理员登录只覆盖网页可编辑字段；进程环境、编排文件、镜像构建参数与前端容器配置属于服务器运维，须在部署端修改。设置接口的登录、内网网段、同源与写权限校验不变。

## 验收与核对清单

- `GET /api/settings` 顶层 `deployment_mode` 与实际部署一致；`.env` 同名变量与请求参数不改变识别结果；原生部署响应无锁定字段。
- 默认 Compose 下 8+4+1 个字段只读：`environment`/`frontend`/`build` 归属正确，前端字段值为空，`DATABASE_URL` 只有 `secret_configured`，响应不含连接串或旧备用值。
- 含锁定字段的混合批次返回 `422 detail.fields`，文件、历史、生效值不变；仅未注入池参数的批次保存成功，重启后端后生效。
- 构建记录为严格布尔或 `null`；修改构建开关须重建前后端镜像后更新部署。
- 原生部署保存进程注入字段仍写入备用值；其余分组行为不变。

## 实施复核

- 新增本方案；更新 [部署运维](../../../deploy/operations.md)、[部署指南](../../../deploy/README.md)、[运行设置](../../../docs/runtime-settings.md)、[后端接口清单](../../../docs/backend-api-inventory.md)、[前端接口指南](../../../docs/frontend-api-guide.md)。
- 容器内的前后端独立监听，后端校验端口时忽略设置卷中历史的前端端口。原生部署继续检查前后端端口冲突。
- 隔离 PostgreSQL 环境下，设置、认证、代理与相关迁移回归共 113 项通过。部署配置测试 7 项通过。前端构建、4 组 Node 测试和 4 组模拟接口的页面测试通过。
- RockyLinux Docker 隔离验证使用独立数据库与设置卷。后端直连和前端代理均返回 13 项只读和 5 项可编辑。通过代理混合提交 4 个只读项和连接池容量时返回 422，设置与历史均未变化。单独保存连接池容量后，当前值为 9，待生效值为 12。重启后端后读取到 12。
- 测试镜像复用了已核对依赖清单和安装状态的本地依赖层。全新构建时外部依赖下载未完成。本次未更新实际部署。
