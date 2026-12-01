"""
Database engine and session management.
"""
from collections.abc import Generator
import logging
import time

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from config import (
    DATABASE_URL, DATABASE_POOL_SIZE, DATABASE_MAX_OVERFLOW,
    DATABASE_CONNECT_TIMEOUT, DATABASE_POOL_TIMEOUT, DATABASE_LOCK_TIMEOUT_MS,
)


if not DATABASE_URL.startswith("postgresql+psycopg://"):
    raise RuntimeError("服务仅支持 PostgreSQL，请配置 DATABASE_URL=postgresql+psycopg://...。")


engine = create_engine(
    DATABASE_URL,
    connect_args={"connect_timeout": DATABASE_CONNECT_TIMEOUT, "options": f"-c timezone=UTC -c lock_timeout={DATABASE_LOCK_TIMEOUT_MS}"},
    future=True,
    pool_pre_ping=True,
    hide_parameters=True,
    pool_size=DATABASE_POOL_SIZE,
    max_overflow=DATABASE_MAX_OVERFLOW,
    pool_timeout=DATABASE_POOL_TIMEOUT,
    pool_recycle=1800,
)


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    future=True,
)


@event.listens_for(engine, "before_cursor_execute")
def _sql_started(connection, cursor, statement, parameters, context, executemany):
    context.review_started = time.monotonic()


@event.listens_for(engine, "after_cursor_execute")
def _sql_finished(connection, cursor, statement, parameters, context, executemany):
    elapsed = time.monotonic() - context.review_started
    if elapsed >= 0.5:
        logging.getLogger(__name__).warning("slow_sql operation=%s elapsed_ms=%s", statement.lstrip().split(None, 1)[0], round(elapsed * 1000))


def get_db() -> Generator:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
