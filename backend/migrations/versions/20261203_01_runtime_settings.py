import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision = "20261203_01"
down_revision = "20261202_01"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE SCHEMA runtime_settings")
    op.create_table(
        "groups",
        sa.Column("key", sa.String(32), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("values_json", JSONB(), nullable=False),
        sa.Column("secrets_json", JSONB(), nullable=False),
        schema="runtime_settings",
    )
    op.create_table(
        "changes",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("group_key", sa.String(32), nullable=False),
        sa.Column("keys_json", JSONB(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("client", sa.String(128), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema="runtime_settings",
    )


def downgrade():
    raise RuntimeError("Restore a verified backup to preserve runtime settings and change history.")
