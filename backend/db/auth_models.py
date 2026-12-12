from sqlalchemy import Column, DateTime, MetaData, String, Table, Text


SCHEMA = "platform_auth"
metadata = MetaData(schema=SCHEMA)
goc_sessions = Table(
    "goc_sessions", metadata,
    Column("digest", String(64), primary_key=True),
    Column("user_id", Text),
    Column("username", Text, nullable=False),
    Column("display_name", Text, nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)
