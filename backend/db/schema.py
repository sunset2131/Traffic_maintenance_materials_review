"""Explicit PostgreSQL schema upgrades and fail-fast startup checks."""
import os
from pathlib import Path
import re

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


def _check_environment(connection, *, bind=False):
    # Only the deployer supplies the GOC URL fingerprint. Never store the endpoint or credentials.
    fields = ("REVIEW_ENVIRONMENT_ID", "REVIEW_PROJECT_NAME", "REVIEW_GOC_SOURCE_SHA256")
    expected = tuple(os.getenv(key, "").strip() for key in fields)
    current = connection.execute(text(
        "SELECT environment_id, project_name, goc_source FROM platform_auth.deployment_identity"
    )).one_or_none()
    if current is None and not any(expected) and os.getenv("PLATFORM_DEPLOYMENT_MODE") != "compose":
        # Standalone development and test databases can remain unbound.
        return
    if not all(expected) or not re.fullmatch("[0-9a-f]{64}", expected[2]):
        raise SchemaStateError("部署环境标识不完整，无法确认数据库归属。")
    if current is None and bind:
        connection.execute(text(
            "INSERT INTO platform_auth.deployment_identity "
            "(singleton, environment_id, project_name, goc_source) VALUES (true, :env, :project, :source)"
        ), dict(env=expected[0], project=expected[1], source=expected[2]))
    elif current is None or tuple(current) != expected:
        raise SchemaStateError("数据库与当前部署环境不匹配，已拒绝启动或升级。")


def require_current_schema(engine) -> None:
    expected = ScriptDirectory.from_config(migration_config()).get_current_head()
    with engine.connect() as connection:
        current = MigrationContext.configure(connection).get_current_heads()
        if current == (expected,):
            _check_environment(connection)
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
        if connection.scalar(text("SELECT to_regclass('platform_auth.deployment_identity') IS NOT NULL")):
            _check_environment(connection, bind=True)
        command.upgrade(config, "head")
        _check_environment(connection, bind=True)
