"""Explicit PostgreSQL schema upgrades and fail-fast startup checks."""
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

from .transactions import COORDINATOR_LOCK_KEY


class SchemaStateError(RuntimeError):
    """An actionable migration or schema state error safe to show to operators."""


def migration_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    return config


def require_current_schema(engine) -> None:
    expected = ScriptDirectory.from_config(migration_config()).get_current_head()
    with engine.connect() as connection:
        current = MigrationContext.configure(connection).get_current_heads()
    if current != (expected,):
        current_label = "、".join(current) or "未初始化"
        raise SchemaStateError(
            f"PostgreSQL 结构版本不匹配（当前 {current_label}，部署需要 {expected}）。"
            "请先停服并备份，再执行 backend/scripts/manage_database.py upgrade。"
        )


def upgrade_schema(engine) -> None:
    if engine.dialect.name != "postgresql":
        raise ValueError("该升级命令仅用于 PostgreSQL。")
    config = migration_config()
    with engine.begin() as connection:
        if not connection.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": COORDINATOR_LOCK_KEY}):
            raise SchemaStateError(
                "PostgreSQL 升级锁已被占用。请停止连接此数据库的审核后端，"
                "等待正在执行的迁移或导入结束，再重试。"
            )
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
