"""Run migrations using the explicitly supplied application connection."""
from alembic import context


connection = context.config.attributes.get("connection")
if connection is None:
    raise RuntimeError("请使用 backend/scripts/manage_database.py upgrade 执行数据库升级。")
context.configure(connection=connection, transaction_per_migration=False)
with context.begin_transaction():
    context.run_migrations()
