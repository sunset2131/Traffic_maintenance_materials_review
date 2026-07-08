"""
Database initialization helpers.
"""
import logging

from config import DATA_DIR, DATABASE_PATH

from .models import Base
from .session import engine

logger = logging.getLogger(__name__)


def init_db() -> None:
    """Create the SQLite data directory and ORM tables when the app starts."""
    db_dir = DATABASE_PATH.parent if DATABASE_PATH is not None else DATA_DIR
    db_dir.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    if DATABASE_PATH is not None:
        logger.info("数据库文件: %s", DATABASE_PATH)
