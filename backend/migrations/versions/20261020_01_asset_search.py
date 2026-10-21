"""Add rebuildable asset indexes and isolated question queues."""
from pathlib import Path

from alembic import op

revision = "20261020_01"
down_revision = "20261019_01"
branch_labels = None
depends_on = None


def upgrade():
    for statement in Path(__file__).with_suffix(".sql").read_text(encoding="utf-8").split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade():
    raise RuntimeError("请使用已验证的备份恢复，不自动删除检索与问答历史。")
