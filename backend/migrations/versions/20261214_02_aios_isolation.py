"""Existing runs were not authorized for AIOS or automatic notification."""
from alembic import op
import sqlalchemy as sa

revision = "20261214_02"
down_revision = "20261214_01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("review_runs", sa.Column("ai_quarantined", sa.Boolean(), nullable=False,
                                         server_default=sa.true()))
    op.alter_column("review_runs", "ai_quarantined", server_default=sa.false())
    for table in ("review_milestone_summaries", "workbook_extractions"):
        op.add_column(table, sa.Column("ai_claim_id", sa.String(32)))


def downgrade():
    raise RuntimeError("Restore the pre-upgrade backup.")
