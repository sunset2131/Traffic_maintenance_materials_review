# PostgreSQL 数据库升级

## 范围

用户已确认本次将数据库升级为 Windows 原生 PostgreSQL，应用服务器为 Windows Server 2016 Datacenter 虚拟机，当前不另建主机。本次保持现有 FastAPI、同步 SQLAlchemy、单 API 协调器、单审核任务执行及前端接口协议；不增加审核并发，不拆分 Worker，不引入 Redis。现有 SQLite 作为迁移来源及兼容测试后端保留，不自动切换或覆盖正在使用的数据库。

## 实施选择

- 目标为 PostgreSQL 15 最新小版本（截至 2026-10-19 为 15.19），通过 EDB Windows 安装程序在现有 Server 2016 上安装为 Windows 服务。PostgreSQL 官方 Windows 下载页将 Server 2016 列为 15 系列测试平台；16 系列列出 2019/2022，不选 16。15 系列支持至 2027-11-11，因此上线后应安排迁移到受支持的新 Windows Server / PostgreSQL 主版本。
- 使用 psycopg 3 同步驱动。支持 `postgresql://` 和 `postgresql+psycopg://`，统一到 psycopg。连接池配置可调，开启断线检测和连接超时。默认未配置时仍连接原 SQLite，避免升级代码后静默丢失历史视图。
- 用 Alembic 管理 PostgreSQL schema，初始 revision 固化当前所有 ORM 表和索引。PostgreSQL 启动检查 revision，未初始化或版本不匹配时报明确操作提示，不自行猜测升级。SQLite 继续现有兼容升级逻辑。
- 抽取短写事务入口：SQLite 使用 BEGIN IMMEDIATE；PostgreSQL 使用事务级 advisory lock 保持原子“校验+变更”。先维持单 API 协调器和一个审核消费者；PostgreSQL 配置不代表支持多 API 实例。锁只覆盖短事务，不覆盖解析、AI 或 SMTP。
- 替换 SQLite 专属 upsert、JSON 状态查询；为部分索引同时声明 SQLite 和 PostgreSQL 谓词，避免历史交维草稿被错误限制为每轮一条。
- 保持 JSON 文本存储及 UTC 无时区数据库时间，确保历史值和 API 响应语义不变，不趁迁移重构业务模型。

## 维护脚本与依赖

- `localinstall` 的离线依赖导出、安装及运行时检查加入 Alembic 与 psycopg 3 Windows wheel；PostgreSQL Server 和 `pg_dump` 不打包，单独安装维护。
- SQLite 专用记录删除脚本继续仅接受显式 SQLite 文件，不用于 PostgreSQL。PostgreSQL 删除工具暂不扩展，避免混淆备份和当前库。提供 PostgreSQL 备份/恢复命令；清单回填工具在 PostgreSQL 上要求明确提供外部备份文件，缺少非空文件时拒绝写入（管理员另行验证可恢复性）。
- `.env.example` 和 README 提供无凭据的 PostgreSQL DSN 示例、Windows 服务启动/停止、Alembic 升级、`pg_dump` 备份/恢复和回滚步骤；日志不得输出 DSN 密码。

## 历史迁移

新增独立命令：显式 SQLite 路径，目标从 `DATABASE_URL` 读取，不在命令输出打印密码；默认仅预检，`--apply` 才写入。

要求停服。迁移工具先拒绝仍有 created/uploading/validating 上传或 queued/running 任务的来源库；SQLite 原始文件通过 SQLite backup API 备份，再从工作副本运行现有 SQLite schema 升级，绝不原地改造用户库。PostgreSQL 空 schema 通过 Alembic 初始化。源库存在 ORM 未登记表时，预检列出，要求显式确认它们留在 SQLite 备份中。

正式导入前验证 PostgreSQL 目标 ORM 表为空；禁止覆盖或清空非空目标。使用目标事务和分批读写，保留所有声明 ORM 表的主键、外键、报告、负责人、提取快照、时间及状态；冲突或任一错误整体回滚。完成后按表核对记录数和规范化内容摘要、外键插入约束与自增序列。切流前再用应用只读验证系统、轮次、任务、清单和摘要。未知旧表仅存在于完整 SQLite 备份里，除非未来单独设计迁移。

审核前后处理重启行为沿用现有实现：API 启动会终止遗留活动上传和排队/执行中任务。切换前必须等审核和活动上传结束，并检查剩余排队任务；不承诺任务跨数据库续跑。ZIP、输出和日志文件仍在原目录，迁移数据库不复制材料文件。

## 运维及验证

更新 requirements、localinstall 依赖检查/导出/安装、project.bat、环境示例、README、API 部署说明和 SQLite 专属运维脚本的安全边界。PostgreSQL 服务及 `pg_dump` 客户端需另外安装，不打进便携 Python。

测试覆盖 SQLite 回归、PostgreSQL 真库初始化/迁移、上传到入队、单任务领取、警告筛选、摘要 upsert/领取/回写、提取结果、人工通过、导入失败回滚及序列。测试仅使用隔离数据库及临时材料，不触发真实 AI/邮件，不改业务数据库。若无法启动 PostgreSQL，必须明确报告未完成真库验证。

审查补充：revision 校验必须早于 PostgreSQL 启动的任何建表或回填。写锁在受保护查询前取得，锁等待超时直接失败并回滚；PostgreSQL 使用独立长连接会话锁拒绝重复协调器。迁移检查 SQLite integrity_check/foreign_key_check、字符串长度/NUL、整数范围、布尔与时间类型，并报告表和主键；自引用数据按依赖导入。目标排他锁保护空库检查和导入，提交前校验内容，序列通过可事务回滚的 ALTER SEQUENCE RESTART 修正。切流后若 PostgreSQL 已有新写入，禁止直接回旧 SQLite，须另行导出对账。真库验证不等于已在用户的 Server 2016 上完成安装验证，上线仍须验证实际离线 wheel 和 PostgreSQL 服务。
