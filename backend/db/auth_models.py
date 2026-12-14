from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Identity, MetaData, String, Table, Text, UniqueConstraint


SCHEMA = "platform_auth"
metadata = MetaData(schema=SCHEMA)
goc_users = Table(
    "goc_users", metadata,
    Column("id", BigInteger, Identity(), primary_key=True),
    Column("username", Text(collation="C"), nullable=False),
    Column("goc_user_id", Text(collation="C")),
    Column("display_name", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("last_login_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("username", name="uq_goc_users_username"),
    UniqueConstraint("goc_user_id", name="uq_goc_users_goc_user_id"),
)

goc_sessions = Table(
    "goc_sessions", metadata,
    Column("digest", String(64), primary_key=True),
    Column("user_id", Text),
    Column("username", Text, nullable=False),
    Column("display_name", Text, nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("local_user_id", BigInteger, ForeignKey(goc_users.c.id, ondelete="RESTRICT"), nullable=False),
    Column("upload_tag", String(32), nullable=False),
)
