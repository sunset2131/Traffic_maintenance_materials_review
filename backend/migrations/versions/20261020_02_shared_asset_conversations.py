"""Preserve shared conversations and index their activity metadata."""
import json

from alembic import op
import sqlalchemy as sa

revision = "20261020_02"
down_revision = "20261020_01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("asset_conversations", sa.Column("title", sa.String(160), nullable=True))
    op.add_column("asset_conversations", sa.Column("updated_at", sa.DateTime(), nullable=True))
    connection = op.get_bind()
    connection.execute(sa.text("UPDATE asset_conversations SET updated_at = GREATEST(created_at, COALESCE((SELECT MAX(COALESCE(finished_at, started_at, created_at)) FROM asset_questions WHERE conversation_id = asset_conversations.id), created_at))"))
    rows = connection.execute(sa.text("SELECT DISTINCT ON (conversation_id) conversation_id, request_json FROM asset_questions ORDER BY conversation_id, created_at, id")).mappings()
    for row in rows:
        try:
            question = json.loads(row["request_json"]).get("question", "")
            title = str(question).strip()[:40] or "新对话"
        except (ValueError, TypeError, AttributeError):
            title = "新对话"
        connection.execute(sa.text("UPDATE asset_conversations SET title = :title WHERE id = :identifier"), {"title": title, "identifier": row["conversation_id"]})
    connection.execute(sa.text("UPDATE asset_conversations SET title = '新对话' WHERE title IS NULL"))
    op.alter_column("asset_conversations", "updated_at", nullable=False)
    op.create_index("ix_asset_conversations_activity", "asset_conversations", ["updated_at", "id"])


def downgrade():
    raise RuntimeError("请使用已验证备份恢复，不自动删除共享对话历史。")
