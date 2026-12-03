import sqlalchemy as sa
from alembic import op


revision = "20261203_02"
down_revision = "20261203_01"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE SCHEMA platform_auth")
    op.create_table(
        "accounts",
        sa.Column("username", sa.String(32), primary_key=True),
        sa.Column("password_hash", sa.String(128), nullable=False),
        sa.Column("must_change_password", sa.Boolean(), nullable=False),
        sa.CheckConstraint("username = 'admin'", name="only_admin"),
        schema="platform_auth",
    )
    op.create_table(
        "sessions",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("username", sa.String(32), sa.ForeignKey("platform_auth.accounts.username", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        schema="platform_auth",
    )


def downgrade():
    raise RuntimeError("Restore a verified backup to roll back authentication.")
