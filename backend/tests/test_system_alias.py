import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db.init_db as init_db_module
from db.models import Base, System
from services.review_store import save_full_review_for_system, update_system_alias
from services.system_service import SystemAliasValidationError, normalize_system_alias


class SystemAliasTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        with self.Session() as db:
            system = System(
                system_key="alias-test_S",
                system_name="原始系统",
                normalized_name="原始系统",
                domain="S",
            )
            db.add(system)
            db.commit()
            self.system_id = system.id

    def tearDown(self):
        self.engine.dispose()

    def test_alias_is_trimmed_serialized_and_cleared(self):
        with self.Session() as db:
            updated = update_system_alias(db, self.system_id, "  新别名  ")
            self.assertEqual(updated["system_alias"], "新别名")
            self.assertEqual(updated["display_name"], "新别名")
            self.assertEqual(updated["system_name"], "原始系统")

            cleared = update_system_alias(db, self.system_id, "   ")
            self.assertIsNone(cleared["system_alias"])
            self.assertEqual(cleared["display_name"], "原始系统")

    def test_alias_validation_rejects_invalid_values(self):
        with self.assertRaises(SystemAliasValidationError):
            normalize_system_alias(123)
        with self.assertRaises(SystemAliasValidationError):
            normalize_system_alias("a" * 256)
        with self.assertRaises(SystemAliasValidationError):
            normalize_system_alias("别名\n换行")

    def test_full_review_does_not_overwrite_alias(self):
        with self.Session() as db:
            update_system_alias(db, self.system_id, "保留别名")
            result = save_full_review_for_system(
                db,
                self.system_id,
                {
                    "system_name": "新识别名称",
                    "domain": "S",
                    "summary": {"total": 0, "passed": 0, "failed": 0, "pass_rate": 100},
                    "check_results": [],
                },
            )
            self.assertEqual(result["system"]["system_alias"], "保留别名")
            self.assertEqual(result["system"]["display_name"], "保留别名")


class SystemAliasMigrationTest(unittest.TestCase):
    def test_existing_systems_table_is_migrated_idempotently(self):
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.execute(text("""
                    CREATE TABLE systems (
                        id INTEGER PRIMARY KEY,
                        system_key VARCHAR(255) NOT NULL,
                        system_name VARCHAR(255) NOT NULL,
                        normalized_name VARCHAR(255) NOT NULL,
                        domain VARCHAR(32) NOT NULL
                    )
                """))
            with patch.object(init_db_module, "engine", engine):
                init_db_module._migrate_system_alias()
                init_db_module._migrate_system_alias()
            columns = {column["name"] for column in inspect(engine).get_columns("systems")}
            self.assertIn("system_alias", columns)
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
