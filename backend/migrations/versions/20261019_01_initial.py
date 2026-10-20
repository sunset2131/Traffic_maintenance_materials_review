"""Frozen initial PostgreSQL schema; do not import live application metadata."""
from pathlib import Path

from alembic import op


revision = "20261019_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    statements = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    for statement in statements.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade():
    raise RuntimeError("不支持自动删除业务数据库；请使用经过验证的备份恢复。")
