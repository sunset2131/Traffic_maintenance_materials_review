import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import Base, ReviewRun, ReviewTask, System
from services.domain_catalog import category_fields, normalize_review_domain, rule_family, transition_fields
from services.review_store import get_review_run_detail, list_systems
from services.review_task_runner import TaskInput, _persist_result, ReviewTaskRunError
from services.system_identity import name_conflicts


class DomainCatalogTest(unittest.TestCase):
    def test_category_mapping_and_aliases(self):
        for category, domain, family, kind in (("B", "B", "BM", "应用系统"), ("M", "M", "BM", "应用系统"), ("S", "S", "S", "应用系统"), ("S-OS", "S", "OS", "OS纳管")):
            self.assertEqual(category_fields(category), {"domain": domain, "review_domain": category, "system_type": kind})
            self.assertEqual(rule_family(category), family)
        self.assertEqual(normalize_review_domain(" bm "), "B")
        self.assertEqual(normalize_review_domain(" os "), "S-OS")
        self.assertFalse(transition_fields("S-OS", "S")["domain_changed"])
        self.assertTrue(transition_fields("S-OS", "S")["review_domain_changed"])

    def test_legacy_database_migrates_idempotently_without_rewriting_reports(self):
        initializer = importlib.import_module("db.init_db")
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql("CREATE TABLE systems (id INTEGER PRIMARY KEY, domain TEXT)")
                connection.exec_driver_sql("CREATE TABLE review_runs (id INTEGER PRIMARY KEY, domain TEXT, merged_report_json TEXT)")
                connection.exec_driver_sql("CREATE TABLE review_uploads (id TEXT PRIMARY KEY, requested_domain TEXT, previous_domain TEXT)")
                connection.exec_driver_sql("CREATE TABLE review_tasks (id INTEGER PRIMARY KEY, requested_domain TEXT, previous_domain TEXT)")
                connection.exec_driver_sql("INSERT INTO systems VALUES (1, 'BM'), (2, 'OS')")
                connection.exec_driver_sql("INSERT INTO review_runs VALUES (1, 'BM', 'original'), (2, 'OS', 'untouched')")
                connection.exec_driver_sql("INSERT INTO review_uploads VALUES ('one', 'OS', 'S')")
            with patch.object(initializer, "engine", engine):
                for _ in range(2):
                    initializer._migrate_review_domains()
                    initializer._migrate_upload_names()
            with engine.connect() as connection:
                self.assertEqual(connection.exec_driver_sql("SELECT domain, review_domain FROM systems ORDER BY id").all(), [("B", "B"), ("S", "S-OS")])
                self.assertEqual(connection.exec_driver_sql("SELECT merged_report_json FROM review_runs ORDER BY id").scalars().all(), ["original", "untouched"])
                self.assertEqual(connection.exec_driver_sql("SELECT requested_domain, requested_review_domain FROM review_uploads").one(), ("S", "S-OS"))
        finally:
            engine.dispose()


class ExplicitIdentityPersistenceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.temp.name).as_posix()}/identity.db")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def persist(self, name, category, system_id=None, base_run_id=None):
        task_type = "existing_full" if system_id else "new_full"
        with self.Session() as db:
            task = ReviewTask(task_type=task_type, status="running", system_id=system_id, base_run_id=base_run_id, requested_system_name=name if not system_id else None, requested_domain=category_fields(category)["domain"], requested_review_domain=category, source_file_name="same.zip", source_file_path="same.zip", source_file_size=3)
            db.add(task)
            db.commit()
            task_input = TaskInput(task.id, task_type, system_id, base_run_id, "same.zip", 3, Path("same.zip"), {"contacts": [{"email": "owner@example.com"}]}, requested_domain=task.requested_domain, requested_review_domain=category, requested_system_name=task.requested_system_name)
        result = {"report": {"system_name": "ZIP目录识别名", "domain": "BM", "summary": {"total": 1, "passed": 0, "failed": 1}, "check_results": [{"item_name": "资产", "pass": False, "score": 50}]}, "extractions": {}}
        return _persist_result(self.Session, task_input, result)

    def test_explicit_name_overrides_zip_name_and_changed_name_creates_separate_system(self):
        first, _, first_system = self.persist("登记系统", "M")
        second, _, second_system = self.persist("另一系统", "M")
        self.assertNotEqual(first_system, second_system)
        with self.Session() as db:
            for run_id, name in ((first, "登记系统"), (second, "另一系统")):
                detail = get_review_run_detail(db, run_id)
                self.assertEqual(detail["report"]["system_name"], name)
                self.assertEqual(detail["run"]["review_domain"], "M")
            self.assertEqual(db.query(System).count(), 2)

    def test_existing_selection_preserves_identity_and_history_across_categories(self):
        first, _, system_id = self.persist("登记系统", "B")
        with self.Session() as db:
            system = db.get(System, system_id)
            system.system_alias = "展示新名称"
            key = system.system_key
            db.commit()
        base_id = first
        for expected_no, category in enumerate(("M", "S", "S-OS"), 2):
            base_id, run_no, returned_id = self.persist(None, category, system_id, base_id)
            self.assertEqual((run_no, returned_id), (expected_no, system_id))
        with self.Session() as db:
            system = db.get(System, system_id)
            self.assertEqual((system.system_key, system.system_alias, system.system_name), (key, "展示新名称", "登记系统"))
            self.assertEqual(len(system.contacts), 1)
            self.assertEqual(get_review_run_detail(db, first)["run"]["domain"], "B")
            latest = get_review_run_detail(db, base_id)
            self.assertEqual((latest["run"]["domain"], latest["run"]["review_domain"], latest["run"]["system_type"]), ("S", "S-OS", "OS纳管"))
            self.assertFalse(latest["run"]["domain_changed"])
            self.assertTrue(latest["run"]["review_domain_changed"])
            self.assertEqual(len(list_systems(db, domain="S")["items"]), 1)
            self.assertEqual(len(list_systems(db, review_domain="S")["items"]), 0)
            for invalid in ("", "invalid"):
                with self.assertRaises(ValueError):
                    list_systems(db, review_domain=invalid)

    def test_new_upload_never_merges_existing_system(self):
        self.persist("登记系统", "B")
        with self.assertRaises(ReviewTaskRunError) as raised:
            self.persist("登记系统", "S")
        self.assertEqual(raised.exception.code, "REVIEW_SYSTEM_NAME_CONFLICT")
        with self.Session() as db:
            self.assertEqual(db.query(System).count(), 1)
            self.assertEqual(db.query(ReviewRun).count(), 1)

    def test_conflict_lookup_uses_name_indexes_without_loading_unrelated_systems(self):
        with self.Session() as db:
            db.add_all([System(system_key=f"other-{number}", system_name=f"other-{number}", normalized_name=f"other-{number}", domain="B") for number in range(1000)])
            target = System(system_key="target", system_name="登记名", normalized_name="登记名", system_alias="展示 别名", domain="M", review_domain="M")
            db.add(target)
            db.commit()
            target_id = target.id
        with self.Session() as db:
            result = name_conflicts(db, "展 示别名")
            self.assertEqual([row["id"] for row in result], [target_id])
            self.assertLessEqual(len(db.identity_map), 1)
            plans = db.connection().exec_driver_sql("EXPLAIN QUERY PLAN SELECT id FROM systems WHERE normalized_name = ? OR normalized_alias = ?", ("展示别名", "展示别名")).all()
            plan = str(plans)
            self.assertIn("ix_systems_normalized_name", plan)
            self.assertIn("ix_systems_normalized_alias", plan)

    def test_identity_name_migration_backfills_aliases_and_preserves_system_ids(self):
        initializer = importlib.import_module("db.init_db")
        with self.engine.begin() as connection:
            connection.exec_driver_sql("INSERT INTO systems (id, system_key, system_name, normalized_name, system_alias, domain, created_at, updated_at) VALUES (7, 'legacy', '登 记名', '旧规范名', '展 示名', 'B', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
            connection.exec_driver_sql("DROP INDEX ix_systems_normalized_alias")
            connection.exec_driver_sql("ALTER TABLE systems DROP COLUMN normalized_alias")
        statements = []

        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            statements.append(statement)

        with patch.object(initializer, "engine", self.engine):
            initializer._migrate_system_identity_names()
            event.listen(self.engine, "before_cursor_execute", capture)
            try:
                initializer._migrate_system_identity_names()
            finally:
                event.remove(self.engine, "before_cursor_execute", capture)
        self.assertFalse(any(statement.startswith("UPDATE") for statement in statements))
        self.assertIn("normalized_alias", {column["name"] for column in inspect(self.engine).get_columns("systems")})
        with self.Session() as db:
            self.assertEqual(name_conflicts(db, "展示名")[0]["id"], 7)
            self.assertEqual(db.get(System, 7).normalized_name, "登记名")
