"""Persist explicit material-domain replacement intent and outcome."""
from alembic import op
import sqlalchemy as sa

revision = "20261026_01"
down_revision = "20261023_01"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("review_uploads", "review_tasks", "review_runs"):
        op.add_column(table, sa.Column("material_domain_action", sa.String(24), nullable=True))
        op.add_column(table, sa.Column("source_review_domain", sa.String(8), nullable=True))
        op.add_column(table, sa.Column("source_base_run_id", sa.Integer, nullable=True))
        if table != "review_uploads":
            op.add_column(table, sa.Column("domain_switch_applied", sa.Boolean, nullable=False, server_default=sa.false()))


def downgrade():
    raise RuntimeError("Restore a verified backup instead of discarding domain-replacement history.")
