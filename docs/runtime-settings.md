# 运行设置接口与部署

平台管理员登录后，从侧栏的「系统设置」打开 `/settings`。页面按审核 AI、资产问答 AI、邮件通道、通知策略、文档工具、审核与任务、部署参数分组。首次初始化或重置管理员请参阅[登录认证运维](login-authentication.md)。

## 保存与生效

| 配置 | 读取与生效 |
| --- | --- |
| AI、SMTP、通知、解析与审核运行项 | 页面覆盖存入 PostgreSQL。保存成功后，新工作读取新值；已启动的工作保留当前配置。 |
| 资产问答模块启用、连接池、数据库、上传/输出目录、端口、代理读写超时、固定接收并发 | 写入项目根目录 `.env`。按照页面提示重启相关服务。 |
| 主体信息前端开关 | 写入 `.env`，重新构建前端后生效。 |
| LibreOffice、Antiword、Windows Office | 工具路径、字符映射、Office 开关及转换超时对后续工作生效。工具需位于认可的服务器安装目录。点击「检查工具」可检测本机可用性。Microsoft Office 使用 Windows 已注册的 COM 组件。 |

运行时读取优先级为真实进程环境变量、页面覆盖、`.env`、默认值。启动和构建字段沿用进程环境变量、`.env`、默认值。页面提供「恢复文件配置」，可移除运行时覆盖。手工编辑 `.env` 后，后台检查并重载；也可点击「重载 `.env`」。格式错误会保留上一次成功的生效值。进程环境变量覆盖的字段明确标记，页面只保存文件备用值。

## 服务器升级

1. 停服并备份 PostgreSQL、项目根目录 `.env` 及现有前端构建。发布文件包含 `20261203_01` 迁移。便携 Python 需要 `cryptography`，可用 `.\localinstall\runtime\python\python.exe -c "import cryptography"` 验证。
2. 覆盖应用文件和完整前端构建。在服务器项目根目录 `.env` 中设置安全随机生成的 32 字节 URL-safe Base64 `SETTINGS_ENCRYPTION_KEY`；也可以配置为后端进程环境变量，进程环境变量优先。该密钥在程序启动时读取，修改后必须重启后端。妥善备份并长期保留，变更密钥会导致 PostgreSQL 中已有的加密凭证无法解密。缺少密钥时页面不能保存新的 PostgreSQL 凭证覆盖。
3. 在项目根目录执行 `.\localinstall\runtime\python\python.exe -X utf8 .\backend\scripts\manage_database.py upgrade` 和 `check`，成功后执行 `.\project.bat --start`。
4. 打开 `/settings`，测试现有 AI 和 SMTP。测试邮件须显式填写允许的测试收件地址。设置页面可通过内网 HTTP 或 HTTPS 访问；凭证操作仍要求管理员登录、请求来自允许的内网网段并通过同源校验。

| 部署键 | 用途 |
| --- | --- |
| `SETTINGS_ALLOWED_CLIENT_CIDRS` | 可访问设置的网段，逗号分隔。未提供时允许回环和内网私有网段。 |
| `SETTINGS_TRUSTED_PROXY_CIDRS` | 可信代理网段，逗号分隔，默认回环。普通客户端的转发头不用于确认来源。 |
| `SETTINGS_ALLOWED_ORIGINS` | 允许提交设置的页面地址，空格分隔，写明方案、域名、端口。使用内网域名或 HTTPS 代理时按实际入口配置。 |
| `SETTINGS_TEST_RECIPIENTS` | 精确允许的测试收件地址，空格或逗号分隔。未配置时可测试 SMTP 登录。 |
| `SETTINGS_TOOL_ROOTS` | 办公工具目录列表。Windows 用分号分隔，默认也检查 Program Files 下的安装。保留有效的已配置工具路径。 |
| `SETTINGS_DIRECTORY_ROOTS` | 服务器允许的业务目录根路径，Windows 用分号分隔。 |

设置接口仅允许已登录的管理员从内网访问，提交请求需通过同源校验。设置页面允许使用内网 HTTP，不强制 HTTPS。AI、SMTP、数据库和代理的目标地址无需预登记，旧 `SETTINGS_ALLOWED_TARGETS` 已不再读取。服务仍校验地址格式和 DNS 解析。新增 AI 目标须使用 HTTPS（这是平台访问 AI 服务的外发连接要求，与浏览器访问设置页面的协议无关），更换地址时应同时填写匹配的凭证。

启动项保存成功后，页面显示待生效值。若端口或数据库配置导致启动失败，先停止服务，再由服务器运维人员用 `.env.settings-backup` 或上线前备份恢复 `.env`，核验数据库结构和端口后启动。切换数据库或目录前，需要预先迁移业务数据。`.env.settings-backup` 可能包含凭证，应与实际 `.env` 同等保护。

## API

设置写入、重载和测试使用 `application/json` 与页面同源的 `Origin`。通过生产前端调用时，代理按可信来源转发。设置响应不缓存。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/settings` | 返回七个分组、字段、来源、有效版本、文件版本、生效模式和重载状态。凭证仅标记是否已配置。 |
| `PATCH /api/settings/groups/{group}` | 按组保存。请求携带 `group_version`、`effective_version`、`file_version` 和 `changes`。每个字段使用 `{"action":"set","value":...}`，或 `{"action":"restore_file"}`。运行时值与部署值分开保存。 |
| `POST /api/settings/reload-env` | 传 `{}` 重载配置。无效文件使用上次成功值，并返回可展示的原因。 |
| `POST /api/settings/groups/{group}/test` | 指定 `mode` 为 `saved` 或 `draft`，草稿测试可带 `changes`。`recipient` 仅用于显式测试邮件。 |
| `GET /api/settings/history` | 支持 `group`、`offset`、`limit` 查询，返回 `items` 和 `total`。历史不包含凭证明文。 |

主要分组键为 `review_ai`、`asset_qa`、`mail`、`notifications`、`document_tools`、`review` 和 `deployment`。配置错误为 `422`，版本冲突为 `409`，来源不允许为 `403`。涉及凭证的测试只发送固定测试内容，不发送任何审核材料。

使用 OpenCode Go 时，服务地址填写 `https://opencode.ai/inference/go/openai/v1`。平台在连接测试及审核、资产问答调用中自动添加 `x-opencode-session` 和标识平台的 `User-Agent`。`glm-5.3-flash` 可用 `enabled` 和 `low` 作为初始配置。地址 `https://opencode.ai/inference/openai/v1` 对应独立的按量计费接口，需要账户余额。
