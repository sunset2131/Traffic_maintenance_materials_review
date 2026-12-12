# Windows 内网便携部署包

本项目支持将**整个项目目录**迁移到 Windows x64 服务器，包括项目代码、`localinstall`、`.env`、数据库和上传文件。`localinstall` 提供前后端安装所需的便携 Python/Node.js 运行时和离线依赖；服务器无需预装 Python 或 Node.js。迁移后通过根目录的 `project.bat` 启动和管理前后端。

## 制作便携包

PostgreSQL 升级新增 Alembic / psycopg 3 依赖，需重新生成并同步便携 runtime 和离线 wheels，不能只复制清单。PostgreSQL Server 和 pg_dump 客户端单独安装，Server 2016 使用 PostgreSQL 15 最新补丁版。schema 初始化、历史导入与回滚见 [PostgreSQL 迁移指南](../docs/postgresql-migration.md)。project.bat 入口和前端接口不变，迁移不自动执行。

2026-10-20：当前本地便携 Python 已补齐 Alembic 1.20.0、psycopg/psycopg-binary 3.3.6、Mako 1.3.6、MarkupSafe 3.0.3，对应 Windows x64 / CPython 3.11 wheels 已放入 `python-packages`。使用便携 Python 验证完整后端依赖导入、WSL PostgreSQL 15.9 连接及 19 项隔离真库测试全部通过；未迁移业务数据，未重建 Node/npm。版本记录见 `bundle-info.txt`。服务器应停服后完整替换 `localinstall/runtime/python`，同步 `localinstall/python-packages`、`localinstall/manifests`、`localinstall/*.bat` 和 `localinstall/bundle-info.txt`；不要仅合并几个包目录或只复制 requirements。若前端无变更，不需要替换 runtime/node 和 npm-cache。实际 Server 2016 的驱动加载及数据库连接仍需现场验证。

在能够访问 Python、pip 和 npm 官方地址的 Windows x64 机器上，先用 `project.bat` 停止所有项目服务，再双击：

```bat
localinstall\export-dependencies.bat
```

导出脚本会下载并准备：

- `runtime/python`：Python 3.11.9 embeddable x64 运行时及已安装的后端包。
- `runtime/node`：Node.js 22.14.0 x64 运行时及 npm。
- `python-packages`：Windows x64/Python 3.11 wheel 备份。
- `npm-cache`：与 `package-lock.json` 匹配的 npm 离线缓存。
- `manifests`：与便携包绑定的依赖清单。

`runtime`、`python-packages` 和 `npm-cache` 是本机生成的较大二进制/缓存文件，不提交到 Git。新检出项目后，需在可联网的 Windows x64 制包机运行导出脚本，再将生成的便携包与整个项目目录一起迁移。前端新增依赖时，必须重新导出 `npm-cache`，不能只复制 `frontend/package.json`；当前包含 `@vxe-ui/core`、`vxe-table` 和 `xe-utils`。

## 在内网机器安装

1. 在服务器停止旧实例后，将整个项目目录复制到 Windows x64 服务器，建议路径不要过深。目录应包含 `backend`、`frontend`、`project.bat` 和完整的 `localinstall`。
2. 双击 `localinstall\install-offline.bat`。
3. 脚本校验后端 Python 依赖、安装前端 npm 依赖并执行前端构建；整个过程不访问 pip 或 npm 网络。
4. 停止服务后备份 PostgreSQL、配置、原设置加密密钥和材料目录。保留原 ZIP 相对路径，按[迁移指南](../docs/postgresql-migration.md)准备数据库。
5. 在项目根目录运行 `localinstall\runtime\python\python.exe backend\scripts\manage_database.py upgrade`，再运行同一命令将 `upgrade` 换为 `check`。本次文档服务切换对应 `20261212_02`。
6. 核实模型和文档服务配置后运行 `project.bat`。在“系统设置”测试通用文档解析服务的已保存设置，确认通过后再开始审核。

启动器默认保留管理菜单，前后端隐藏运行。需要查看服务控制台时，执行 `project.bat --foreground`，再通过菜单启动或重启；窗口模式只对本次新启动的服务生效。停止服务仍使用管理菜单。

`project.bat` 会在前端启动前重新构建 `frontend/dist`，使用便携 Python 提供压缩后的静态资源并代理 `/api`，不再运行 Vite 开发服务器。服务器内网访问时，设置 `FRONTEND_HOST=0.0.0.0`，放通 `FRONTEND_PORT`（例如 `9089`）；`VITE_API_PROXY_TARGET` 指向服务器本机后端。更新服务器时还需一并复制 `backend/frontend_server.py` 和根目录 `project.bat`，停止旧实例后重新启动，并在浏览器强制刷新页面。

安装脚本无论成功还是失败都会停留在窗口中，并在 `localinstall/install-offline.log` 写入最终结果。

异步上传接口沿用现有 FastAPI/AnyIO 和 SQLAlchemy，无需新增后端离线依赖。前端已接入上传进度、收起弹窗继续上传、取消与会话恢复提示，并使用 VXE 表格展示部分提取数据。增量升级时停止服务，更新 `backend`、前端代码、`frontend/package.json`、`frontend/package-lock.json`、`localinstall/manifests/package.json`、`localinstall/manifests/package-lock.json` 和接口文档；若服务器使用离线安装包，还必须同步重新导出的 `localinstall/npm-cache`，再通过 `project.bat` 启动。保留服务器 `.env`、`data` 和 `uploads`，不需要替换生产数据库。默认同时接收 2 个文件，每个 ZIP 最多 200 MiB，上传完成自动排队审核；详见 `docs/frontend-api-guide.md` 的异步上传调用示例。

## 内网放通

OS 审核和清单提取沿用已包含的 openpyxl 等依赖，无需重新导出便携运行时。增量升级时停止服务，更新 `backend` 和 `resources/material-templates/统一运维纳管文档_OS操作系统_V1.zip`，再使用 `project.bat` 启动。旧数据库会自动扩展清单类型约束并保留历史快照，无需用开发机数据库覆盖服务器数据库；更新前保留服务器数据库备份。前端自行适配 `domain=OS`、`workbooks.devices` 和 `workbooks.accounts`。

项目依赖安装不需要互联网。运行审核时需要放通 `.env` 中的 `AI_BASE_URL` 对应域名、DNS 和 HTTPS 端口。启用邮件时还需放通 `SMTP_HOST`；启用远程邮件图片时还需放通对应图片域名。

## 限制

- 便携包仅适用于 Windows x64。
- 便携包必须与同一版本的整个项目目录配套使用；不要只迁移 `localinstall`。
- 自带 Python 固定为 3.11.9，不使用目标机已有的 Python 3.13。
- 自带 Node.js 固定为 22.14.0。
- 便携包不包含通用文档解析服务。请单独部署并允许后端访问其内网地址。旧版 `.doc` 和 `.xls` 不参与审核，须另存为新格式后才能导入。
- 依赖清单变化后必须在联网机器重新执行导出脚本。导出和离线安装脚本会在修改运行时或 `node_modules` 前检查项目是否已停止，避免覆盖正在使用的文件。
