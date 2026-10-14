"""
Database engine and session management.
"""
from collections.abc import Generator
import logging
import time

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from config import DATABASE_URL


def _connect_args() -> dict:
    if DATABASE_URL.startswith("sqlite"):
        return {"check_same_thread": False}
    return {}


engine = create_engine(
    DATABASE_URL,
    connect_args=_connect_args(),
    future=True,
)


@event.listens_for(Engine, "connect")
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
