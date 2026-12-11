"""Keep the configured runtime budget with each asset index lease."""

import sqlalchemy as sa
from alembic import op


revision = "20261212_01"
down_revision = "20261211_01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("asset_indexes", sa.Column("lease_timeout_seconds", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("asset_indexes", "lease_timeout_seconds")
