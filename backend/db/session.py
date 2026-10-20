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


def _connect_args() -> dict:
    if DATABASE_URL.startswith("sqlite"):
        return {"check_same_thread": False}
    if DATABASE_URL.startswith("postgresql"):
        return {"connect_timeout": DATABASE_CONNECT_TIMEOUT, "options": f"-c timezone=UTC -c lock_timeout={DATABASE_LOCK_TIMEOUT_MS}"}
    return {}


def _pool_options() -> dict:
    if DATABASE_URL.startswith("postgresql"):
        return {"pool_size": DATABASE_POOL_SIZE, "max_overflow": DATABASE_MAX_OVERFLOW, "pool_timeout": DATABASE_POOL_TIMEOUT, "pool_recycle": 1800}
    return {}


engine = create_engine(
    DATABASE_URL,
    connect_args=_connect_args(),
    future=True,
    pool_pre_ping=True,
    hide_parameters=True,
    **_pool_options(),
)


@event.listens_for(engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    if not DATABASE_URL.startswith("sqlite"):
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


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
