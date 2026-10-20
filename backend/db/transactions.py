"""Short serialized state transitions shared by both database backends."""
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session


WRITE_LOCK_KEY = 713041901
COORDINATOR_LOCK_KEY = 713041902


def begin_write(db: Session) -> None:
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    elif dialect == "postgresql":
        try:
            db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": WRITE_LOCK_KEY})
        except OperationalError:
            db.rollback()
            raise
        db.expire_all()
    else:
        raise RuntimeError("仅支持 SQLite 和 PostgreSQL 数据库。")
