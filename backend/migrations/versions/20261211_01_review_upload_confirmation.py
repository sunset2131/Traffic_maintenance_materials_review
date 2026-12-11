"""Persist validated uploads waiting for confirmation."""

import sqlalchemy as sa
from alembic import op


revision = "20261211_01"
down_revision = "20261203_03"
branch_labels = None
depends_on = None

TABLE = "review_uploads"
CONSTRAINT = "ck_review_uploads_status"
OLD_STATUSES = "'created', 'uploading', 'validating', 'review_queued', 'failed', 'cancelled'"


def upgrade():
    op.add_column(TABLE, sa.Column("preflight_json", sa.Text(), nullable=True))
    op.drop_constraint(CONSTRAINT, TABLE, type_="check")
    op.create_check_constraint(CONSTRAINT, TABLE, f"status IN ({OLD_STATUSES}, 'awaiting_confirmation')")


def downgrade():
    op.execute("UPDATE review_uploads SET status = 'validating' WHERE status = 'awaiting_confirmation'")
    op.drop_constraint(CONSTRAINT, TABLE, type_="check")
    op.create_check_constraint(CONSTRAINT, TABLE, f"status IN ({OLD_STATUSES})")
    op.drop_column(TABLE, "preflight_json")
