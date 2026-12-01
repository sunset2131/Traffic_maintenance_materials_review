import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


metadata = sa.MetaData(schema="runtime_settings")
groups = sa.Table(
    "groups", metadata,
    sa.Column("key", sa.String(32), primary_key=True),
    sa.Column("version", sa.Integer(), nullable=False),
    sa.Column("values_json", JSONB(), nullable=False),
    sa.Column("secrets_json", JSONB(), nullable=False),
)
changes = sa.Table(
    "changes", metadata,
    sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
    sa.Column("group_key", sa.String(32), nullable=False),
    sa.Column("keys_json", JSONB(), nullable=False),
    sa.Column("source", sa.String(32), nullable=False),
    sa.Column("client", sa.String(128), nullable=False),
    sa.Column("action", sa.String(32), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
)
