"""Introduce passwordless GOC profiles. Never infer a user from an old session."""
from alembic import op
import sqlalchemy as sa

revision = "20261214_01"
down_revision = "20261213_01"
branch_labels = None
depends_on = None
SCHEMA = "platform_auth"


def upgrade():
    op.create_table(
        "goc_users",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("username", sa.Text(collation="C"), nullable=False),
        sa.Column("goc_user_id", sa.Text(collation="C")),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("username", name="uq_goc_users_username"),
        sa.UniqueConstraint("goc_user_id", name="uq_goc_users_goc_user_id"),
        schema=SCHEMA,
    )
    op.create_table(
        "deployment_identity",
        sa.Column("singleton", sa.Boolean(), primary_key=True),
        sa.CheckConstraint("singleton", name="ck_single_environment"),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("project_name", sa.Text(), nullable=False),
        sa.Column("goc_source", sa.Text(), nullable=False),
        schema=SCHEMA,
    )
    op.execute("DELETE FROM platform_auth.goc_sessions")
    op.add_column("goc_sessions", sa.Column("local_user_id", sa.BigInteger(), nullable=False), schema=SCHEMA)
    op.add_column("goc_sessions", sa.Column("upload_tag", sa.String(32), nullable=False), schema=SCHEMA)
    op.create_foreign_key("fk_goc_sessions_user", "goc_sessions", "goc_users", ["local_user_id"], ["id"],
                          source_schema=SCHEMA, referent_schema=SCHEMA, ondelete="RESTRICT")
    op.create_index("ix_goc_sessions_user", "goc_sessions", ["local_user_id"], schema=SCHEMA)


def downgrade():
    op.execute("DELETE FROM platform_auth.goc_sessions")
    op.drop_index("ix_goc_sessions_user", table_name="goc_sessions", schema=SCHEMA)
    op.drop_constraint("fk_goc_sessions_user", "goc_sessions", schema=SCHEMA, type_="foreignkey")
    op.drop_column("goc_sessions", "upload_tag", schema=SCHEMA)
    op.drop_column("goc_sessions", "local_user_id", schema=SCHEMA)
    op.drop_table("deployment_identity", schema=SCHEMA)
    op.drop_table("goc_users", schema=SCHEMA)
