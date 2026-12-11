"""
Database engine and session management.
"""
from collections.abc import Generator
import logging
import time

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from config import (
    DATABASE_URL, DATABASE_POOL_SIZE, DATABASE_MAX_OVERFLOW, DATABASE_RESERVED_READ_CONNECTIONS,
    DATABASE_CONNECT_TIMEOUT, DATABASE_POOL_TIMEOUT, DATABASE_LOCK_TIMEOUT_MS,
)
from services.request_runtime import record_sql_elapsed


if not DATABASE_URL.startswith("postgresql+psycopg://"):
    raise RuntimeError("服务仅支持 PostgreSQL，请配置 DATABASE_URL=postgresql+psycopg://...。")


def _create_engine(pool_size, max_overflow):
    return create_engine(
        DATABASE_URL,
        connect_args={"connect_timeout": DATABASE_CONNECT_TIMEOUT, "options": f"-c timezone=UTC -c lock_timeout={DATABASE_LOCK_TIMEOUT_MS}"},
        future=True,
        pool_pre_ping=True,
        hide_parameters=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=DATABASE_POOL_TIMEOUT,
        pool_recycle=1800,
    )


_connection_limit = DATABASE_POOL_SIZE + DATABASE_MAX_OVERFLOW
_reserved_read_connections = min(DATABASE_RESERVED_READ_CONNECTIONS, _connection_limit - 1)
_primary_limit = _connection_limit - _reserved_read_connections
_primary_pool_size = min(DATABASE_POOL_SIZE, _primary_limit)
engine = _create_engine(_primary_pool_size, _primary_limit - _primary_pool_size)
read_engine = _create_engine(_reserved_read_connections, 0) if _reserved_read_connections else engine


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    future=True,
)
ReadSessionLocal = sessionmaker(bind=read_engine, autoflush=False)


def read_sessions(session_factory):
    """Use the reserved pool in production and honor an injected session factory."""
    return ReadSessionLocal if session_factory is SessionLocal else session_factory


@event.listens_for(engine, "before_cursor_execute")
def _sql_started(connection, cursor, statement, parameters, context, executemany):
    context.review_started = time.monotonic()


@event.listens_for(engine, "after_cursor_execute")
def _sql_finished(connection, cursor, statement, parameters, context, executemany):
    elapsed = time.monotonic() - context.review_started
    record_sql_elapsed(elapsed)
    if elapsed >= 0.5:
        logging.getLogger(__name__).warning("slow_sql operation=%s elapsed_ms=%s", statement.lstrip().split(None, 1)[0], round(elapsed * 1000))


if read_engine is not engine:
    event.listen(read_engine, "before_cursor_execute", _sql_started)
    event.listen(read_engine, "after_cursor_execute", _sql_finished)


def get_db() -> Generator:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
