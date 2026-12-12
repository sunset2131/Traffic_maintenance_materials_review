# 单管理员登录运维

平台提供一个网页登录账号 `admin`。初始密码为 `admin`，仅能在服务器本机使用。首次登录后设置新密码才能打开工作台。内网用户可用 HTTP 登录，单次正式会话有效 8 小时。

## 初始化和启动

Linux 容器部署请按[容器部署说明](../deploy/README.md)初始化。初始或临时密码不能从发布端口登录。进入部署目录后，使用 `docker compose --env-file "$ENV_FILE" exec backend python scripts/manage_admin.py activate` 在服务器终端交互改密。已有正式密码时，直接访问部署配置中的 `PUBLIC_ORIGIN` 登录。HTTP 仅适合本机或可信内网，外部台账服务凭证仍要求 HTTPS。

更新前停止旧服务并备份 PostgreSQL。覆盖后端和完整的前端构建，沿用服务器自己的 `.env`、数据库与上传目录。认证依赖 Python 标准库。用部署所用的 Python 执行以下命令，将 Alembic 升级至当前代码要求的版本。单管理员认证从 `20261203_02` 开始提供。

Windows 便携版在项目根目录执行：

```powershell
.\localinstall\runtime\python\python.exe -X utf8 .\backend\scripts\manage_database.py upgrade
.\localinstall\runtime\python\python.exe -X utf8 .\backend\scripts\manage_database.py check
.\localinstall\runtime\python\python.exe -X utf8 .\backend\scripts\manage_admin.py init
.\project.bat --start
```

Linux 使用已安装后端依赖的虚拟环境：

```bash
.venv/bin/python backend/scripts/manage_database.py upgrade
.venv/bin/python backend/scripts/manage_database.py check
.venv/bin/python backend/scripts/manage_admin.py init
```

首次从服务器本机打开 `http://127.0.0.1:<前端端口>/` 登录。可在 Windows 远程桌面操作，也可通过 SSH 本地端口转发访问 Linux 的回环入口。重复执行 `init` 会保留已有密码。

## 修改、重置和退出

工作台右上角的 `admin` 菜单提供修改密码和退出。日常改密校验当前密码，并撤销所有设备上的旧会话。退出只撤销当前会话。改密及退出不取消已经入队的审核任务。

新密码和重置用的临时密码须为 8 至 128 个字符，并包含至少一个大写和一个小写英文字母。

忘记密码时，在服务器交互式终端运行 `manage_admin.py reset`。用前节对应的 Python 路径，按提示隐藏输入两次临时密码。命令撤销所有旧会话。随后在服务器回环入口用临时密码登录并修改。运维命令没有密码参数。

## 内网 HTTP 与代理

浏览器可直接通过服务器的内网 HTTP 地址访问工作台。HTTP 入口用于可信内网部署，因为密码和会话通过 HTTP 传输。首次登录和使用临时密码改密时，从服务器本机回环地址进入。

生产反代应覆盖 `X-Forwarded-For` 和 `X-Forwarded-Proto`，保留浏览器发送的外部 `Host` 和端口。由已配置的可信代理传递实际客户端地址和协议。使用 Python 的前端代理时，将网关指向前端服务并让后端仅对该前端代理或运维回环入口开放。`SETTINGS_TRUSTED_PROXY_CIDRS` 默认信任同机回环。将网关放在独立主机上时，仅加入该网关与实际经过的受信代理地址。公开入口的实际客户端地址不能伪装成本机回环地址。

`GET /api/health` 保留无会话访问以供探针使用。浏览器写请求须与页面同源。模板下载、证据、审核和系统设置请求需要正式会话。

根路径 `/` 仅返回通用存活状态；`/docs`、`/redoc`、`/openapi.json` 需管理员会话，避免公网匿名探测接口结构。

## 台账接口

浏览器台账操作使用平台会话。外部程序如需 HTTP 对接，可在服务器启动环境配置 `AUTH_ASSET_LEDGER_TOKEN`，使用至少 32 字符的随机值。配置缺省时关闭此入口。调用方通过 HTTPS 发送 `Authorization: Bearer <凭证>`。凭证仅用于台账目录、清单、记录、历史和同步状态查询，以及记录新增、修改和逻辑失效。轮换时更新该环境变量并重启服务。直接连接 PostgreSQL 的调用继续使用既有数据库角色。

如外部应用只需读取审核评分与资产数据，使用独立的 `AUTH_REVIEW_READ_*` 只读集成配置，按系统、材料域和调用来源 CIDR 限定；不得复用管理员登录或 `AUTH_ASSET_LEDGER_TOKEN`。具体配置及接口见[纳管审核数据只读集成接口](review-data-integration.md)。

开发和联调环境的浏览器也应通过同源前端入口请求 `/api`。服务启动、审核入队和现有文档工具的依赖检查按主项目流程执行。
