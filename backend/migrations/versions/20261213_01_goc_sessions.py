"""Keep legacy account data untouched while isolating GOC sessions."""
import sqlalchemy as sa
from alembic import op

revision = "20261213_01"
down_revision = "20261212_03"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "goc_sessions",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        schema="platform_auth",
    )
    op.create_index("ix_goc_sessions_expiry", "goc_sessions", ["expires_at"], schema="platform_auth")


def downgrade():
    op.drop_table("goc_sessions", schema="platform_auth")
