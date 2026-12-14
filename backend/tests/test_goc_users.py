"""Real PostgreSQL coverage of the R2 cutover and concurrent GOC sign-ins."""
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from db.models import ReviewRun, System
from db.schema import SchemaStateError, migration_config, upgrade_schema, require_current_schema
from services import authentication as auth


@unittest.skipUnless(os.getenv("POSTGRES_TEST_ADMIN_URL"), "An isolated PostgreSQL instance is required")
class GocUsers(unittest.TestCase):
    def setUp(self):
        admin = create_engine(os.environ["POSTGRES_TEST_ADMIN_URL"], isolation_level="AUTOCOMMIT",
                              hide_parameters=True)
        self.addCleanup(admin.dispose)
        name = "goc_users_test_" + uuid4().hex
        with admin.connect() as conn:
            conn.exec_driver_sql(f'CREATE DATABASE "{name}"')

        def drop():
            with admin.connect() as conn:
                conn.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')

        self.addCleanup(drop)
        self.engine = create_engine(admin.url.set(database=name), hide_parameters=True,
                                    connect_args={"options": "-c lock_timeout=4000"})
        self.addCleanup(self.engine.dispose)
        self.factory = sessionmaker(self.engine)
        with self.engine.begin() as conn:
            config = migration_config()
            config.attributes["connection"] = conn
            command.upgrade(config, "20261213_01")

    def login(self, username, uid, display="Test"):
        return auth.issue(self.factory, {"username": username, "user_id": uid, "display_name": display})[1]

    def rows(self):
        with self.engine.connect() as conn:
            return conn.execute(text("SELECT * FROM platform_auth.goc_users ORDER BY id")).mappings().all()

    def test_cutover(self):
        old = token_urlsafe(32)
        with self.factory.begin() as db:
            db.execute(text("INSERT INTO platform_auth.accounts VALUES ('admin','unused',false)"))
            db.execute(text("INSERT INTO platform_auth.goc_sessions VALUES "
                            "(:digest,'1','admin','Administrator',now()+interval '1 day')"),
                       {"digest": sha256(old.encode()).hexdigest()})
            system = System(system_key=uuid4().hex, system_name="example", normalized_name="example",
                            domain="B", review_domain="B")
            db.add(system)
            db.flush()
            # Seed the actual old schema without relying on current ORM defaults.
            db.execute(text("""INSERT INTO review_runs
                (system_id,run_no,domain_run_no,review_type,status,result_message,domain,review_domain,
                 system_name,merged_report_json,raw_report_json,total,passed,failed,pass_rate,created_at,domain_switch_applied)
                VALUES (:sid,1,1,'full','passed','ok','B','B','example',:report,'{}',0,0,0,0,now(),false)"""),
                       {"sid":system.id,"report":'{"summary":{}}'})
        upgrade_schema(self.engine)
        require_current_schema(self.engine)
        self.assertIsNone(auth.read_session(self.factory, old))
        self.assertEqual(self.rows(), [])
        with self.factory() as db:
            self.assertEqual(db.scalar(text("SELECT username FROM platform_auth.accounts")), "admin")
            self.assertTrue(db.scalar(select(ReviewRun.ai_quarantined)))
            self.assertEqual(db.scalar(select(ReviewRun.merged_report_json)), '{"summary":{}}')
            self.assertEqual(db.scalar(text("SELECT count(*) FROM platform_auth.goc_sessions")), 0)
        inspector = inspect(self.engine)
        self.assertIn("local_user_id", [c["name"] for c in inspector.get_columns(
            "goc_sessions", schema="platform_auth") if not c["nullable"]])
        self.assertEqual(inspector.get_foreign_keys("goc_sessions", schema="platform_auth")[0]["referred_table"],
                         "goc_users")
        self.assertEqual({tuple(c["column_names"]) for c in inspector.get_unique_constraints(
            "goc_users", schema="platform_auth")}, {("username",), ("goc_user_id",)})
        token = self.login("admin", None)
        upgrade_schema(self.engine)
        self.assertIsNotNone(auth.read_session(self.factory, token))
        self.assertNotIn("password_hash", self.rows()[0])

    def test_environment_binding_must_match_before_login_or_upgrade(self):
        settings = {"REVIEW_ENVIRONMENT_ID": "demo", "REVIEW_PROJECT_NAME": "review-demo",
                    "REVIEW_GOC_SOURCE_SHA256": "a" * 64}
        with patch.dict(os.environ, settings):
            upgrade_schema(self.engine)
            require_current_schema(self.engine)
            token = self.login("test", "1")
            for field in settings:
                changed = "b" * 64 if field.endswith("SHA256") else "other"
                with patch.dict(os.environ, {field: changed}):
                    with self.assertRaises(SchemaStateError):
                        require_current_schema(self.engine)
                    with self.assertRaises(SchemaStateError):
                        upgrade_schema(self.engine)
            upgrade_schema(self.engine)
            self.assertIsNotNone(auth.read_session(self.factory, token))
        with self.assertRaises(SchemaStateError):
            require_current_schema(self.engine)

    def test_compose_cannot_upgrade_or_start_without_an_environment(self):
        with patch.dict(os.environ, {"PLATFORM_DEPLOYMENT_MODE": "compose"}):
            with self.assertRaises(SchemaStateError):
                upgrade_schema(self.engine)
        upgrade_schema(self.engine)
        with patch.dict(os.environ, {"PLATFORM_DEPLOYMENT_MODE": "compose"}):
            with self.assertRaises(SchemaStateError):
                require_current_schema(self.engine)

    def test_invalid_binding_aborts_entire_upgrade(self):
        with self.engine.begin() as db:
            db.execute(text("INSERT INTO platform_auth.goc_sessions VALUES "
                            "(repeat('b',64),null,'legacy','Old',now()+interval '1 day')"))
        with patch.dict(os.environ, {"REVIEW_GOC_SOURCE_SHA256": "invalid"}):
            with self.assertRaises(SchemaStateError):
                upgrade_schema(self.engine)
        with self.engine.connect() as db:
            self.assertEqual(db.scalar(text("SELECT version_num FROM alembic_version")), "20261213_01")
            self.assertIsNone(db.scalar(text("SELECT to_regclass('platform_auth.goc_users')")))
            self.assertEqual(db.scalar(text("SELECT count(*) FROM platform_auth.goc_sessions")), 1)

    def race(self, *pairs):
        ready = Barrier(len(pairs))
        def request(pair):
            ready.wait(10)
            try:
                return self.login(*pair)
            except auth.AuthError as error:
                self.assertEqual((error.status, error.code), (409, "GOC_IDENTITY_CONFLICT"))
                return None
        with ThreadPoolExecutor(max_workers=len(pairs)) as pool:
            return list(pool.map(request, pairs))

    def test_concurrent_reuse_and_conflicts(self):
        upgrade_schema(self.engine)
        tokens = self.race(*([("alice", "1")] * 5))
        self.assertEqual(len(set(tokens)), 5)
        self.assertNotIn(None, tokens)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.race(("bob", "2"), ("bob", "3")).count(None), 1)
        self.assertEqual(self.race(("carol", "4"), ("dave", "4")).count(None), 1)
        self.assertEqual(len(self.rows()), 3)
        self.assertTrue(all(auth.read_session(self.factory, token) for token in tokens))

    def test_nullable_id_binding(self):
        upgrade_schema(self.engine)
        before = self.login(" alice ", None)
        first = self.rows()[0]
        self.assertEqual(first["username"], "alice")
        self.assertEqual(auth.read_session(self.factory, before).username, "alice")
        self.login("Alice", None)
        self.login("alice", "1", "Updated")
        self.assertIsNone(auth.read_session(self.factory, before))
        for uid in [None, "2"]:
            with self.assertRaises(auth.AuthError) as err:
                self.login("alice", uid)
            self.assertEqual(err.exception.status, 409)
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0]["id"], rows[0]["display_name"]), (first["id"], "Updated"))
        self.assertEqual(self.race(("Alice", "2"), ("Alice", "3")).count(None), 1)
        missing, bound = self.race(("eve", None), ("eve", "4"))
        self.assertIsNone(auth.read_session(self.factory, missing))
        self.assertIsNotNone(auth.read_session(self.factory, bound))

    def test_session_failure_rolls_back_new_user_and_binding(self):
        upgrade_schema(self.engine)
        old = self.login("alice", None)
        duplicate = self.login("bob", "2")
        with patch.object(auth, "token_urlsafe", return_value=duplicate):
            for username in ("alice", "carol"):
                with self.assertRaises(IntegrityError):
                    self.login(username, "1")
        self.assertEqual(len(self.rows()), 2)
        self.assertIsNone(self.rows()[0]["goc_user_id"])
        self.assertIsNotNone(auth.read_session(self.factory, old))
