"""
Database initialization helpers.
"""
import logging

from sqlalchemy import inspect, text

from config import DATA_DIR, DATABASE_PATH

from .models import Base
from .session import engine
from . import handover_models  # noqa: F401 - register handover tables in metadata

logger = logging.getLogger(__name__)


def init_db() -> None:
    """Create the SQLite data directory and ORM tables when the app starts."""
    db_dir = DATABASE_PATH.parent if DATABASE_PATH is not None else DATA_DIR
    db_dir.mkdir(parents=True, exist_ok=True)
    _preserve_legacy_handover_tables()
    Base.metadata.create_all(bind=engine)
    # create_all skips every index when a prior interrupted migration already
    # created the table. Create declared indexes independently for recovery.
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            index.create(bind=engine, checkfirst=True)
    if DATABASE_PATH is not None:
        logger.info("数据库文件: %s", DATABASE_PATH)


def _preserve_legacy_handover_tables() -> None:
    """Keep the pre-spec prototype tables intact before creating v1 tables."""
    if not str(engine.url).startswith("sqlite"):
        return
    required_markers = {
        "handover_email_drafts": "html_body",
        "handover_email_recipients": "normalized_email",
        "handover_email_attachments": "content_object_id",
        "handover_email_deliveries": "snapshot_json",
        "handover_email_delivery_recipients": "normalized_email",
    }
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    legacy = []
    for table, marker in required_markers.items():
        if table not in existing:
            continue
        columns = {column["name"] for column in inspector.get_columns(table)}
        if marker not in columns:
            legacy.append(table)
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        for table in legacy:
            target = f"legacy_20260714_{table}"
            if target in existing:
                raise RuntimeError(f"旧版交维表迁移目标已存在: {target}")
            connection.execute(text(f'ALTER TABLE "{table}" RENAME TO "{target}"'))
            logger.warning("保留旧版交维表: %s -> %s", table, target)

        # SQLite retains explicit index names globally after ALTER TABLE RENAME.
        # Drop only those lookup indexes on read-only legacy tables, keeping every
        # row and every table-level (sqlite_autoindex) uniqueness constraint.
        legacy_tables = connection.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'legacy_20260714_%'")
        ).scalars().all()
        for table in legacy_tables:
            index_names = connection.execute(
                text("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=:table AND sql IS NOT NULL"),
                {"table": table},
            ).scalars().all()
            for name in index_names:
                connection.execute(text(f'DROP INDEX IF EXISTS "{name}"'))
        connection.execute(text("PRAGMA foreign_keys=ON"))
