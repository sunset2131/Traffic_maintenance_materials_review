"""Explicit PostgreSQL schema upgrades and fail-fast startup checks."""
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

from .transactions import COORDINATOR_LOCK_KEY


def migration_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    return config


def require_current_schema(engine) -> None:
    expected = ScriptDirectory.from_config(migration_config()).get_current_head()
    with engine.connect() as connection:
        current = MigrationContext.configure(connection).get_current_heads()
    if current != (expected,):
        raise RuntimeError("PostgreSQL 数据库结构未初始化或版本不匹配，请先执行 backend/scripts/manage_database.py upgrade；有旧数据时先阅读 docs/postgresql-migration.md。")


def upgrade_schema(engine) -> None:
    if engine.dialect.name != "postgresql":
        raise ValueError("该升级命令仅用于 PostgreSQL。")
    config = migration_config()
    with engine.begin() as connection:
        if not connection.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": COORDINATOR_LOCK_KEY}):
            raise RuntimeError("数据库正在被应用使用，请先停止服务再升级 schema。")
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
