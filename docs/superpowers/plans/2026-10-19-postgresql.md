# PostgreSQL 实施计划

依据已确认数据库升级方向及 `../specs/2026-10-19-postgresql-design.md`。

1. 配置 psycopg 驱动、连接池和短写事务；保留 SQLite 兼容。
2. 固化 Alembic 初始结构，启动校验 schema revision，增加 PostgreSQL 协调器会话锁。
3. 适配上传/任务/摘要/人工通过事务、JSON 查询与条件唯一索引。
4. 编写只读 SQLite 副本升级、预检、空目标事务导入、计数/内容校验和序列恢复。
5. 维护 requirements、localinstall、project.bat 和部署/API 文档。
6. 运行隔离 PostgreSQL 及 SQLite 回归并记录未验证边界。

不修改前端、实际 `.env` 和业务数据库，不触发真实审核/邮件。本次不自行提交 Git。

## 2026-10-20 验证记录

- Windows 客户端已连通用户提供的 WSL PostgreSQL 15.9；测试使用自动创建/删除的随机 review_test_* 数据库，不向默认维护库写业务表，不在代码或文档保存连接口令。
- PostgreSQL 测试验证 schema 与 ORM 一致、显式初始化、重复协调器拒绝、短写锁及只读不阻塞、并发同名上传互斥、上传入队/取消、任务保存、人工通过、进度及资产摘要回写、预警筛选、旧 SQLite 副本升级、迁移计数/内容/序列、非空目标拒绝及失败回滚。
- SQLite 重点回归 114 项通过。全量回归另发现本地 OS 材料与模板 ZIP 不一致，以及 3 秒 AI 子进程超时测试在发送请求前即超时；二者未作无关修补。Server 2016 原生数据库服务与实际便携 wheel 尚待部署验证，离线包未在运行中的项目目录重建。
