"""Retire derived search data while preserving the ledger and historic answers."""
import os
import unittest
from uuid import uuid4

from sqlalchemy import create_engine, text

from db.schema import migration_config, upgrade_schema
from services.asset_common import scrub


class CredentialTests(unittest.TestCase):
    def test_secret_scrubbing_does_not_remove_ip(self):
        value = scrub({"IP": "10.252.10.11", "密码": "abc", "text": "password=abc\n正常记录"})
        self.assertEqual(value["IP"], "10.252.10.11")
        self.assertNotIn("abc", str(value))


@unittest.skipUnless(os.environ.get("POSTGRES_TEST_ADMIN_URL"), "POSTGRES_TEST_ADMIN_URL 未配置")
class SharedConversationMigrationTests(unittest.TestCase):
    def test_expired_history_and_snapshot_survive_upgrade(self):
        from alembic import command
        from datetime import datetime
        import json

        name = "review_test_shared_migration_" + uuid4().hex
        admin = create_engine(os.environ["POSTGRES_TEST_ADMIN_URL"], isolation_level="AUTOCOMMIT", hide_parameters=True)
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
        engine = create_engine(admin.url.set(database=name), hide_parameters=True)
        try:
            with engine.begin() as connection:
                config = migration_config()
                config.attributes["connection"] = connection
                command.upgrade(config, "20261020_01")
                connection.execute(text("INSERT INTO asset_conversations (id, token_hash, scope_json, context_json, expires_at, created_at) VALUES ('old', 'legacy-hash', '{}', '{}', '2020-01-01', '2019-01-01'), ('empty', 'empty-hash', '{}', '{}', '2020-01-01', '2019-01-01')"))
                connection.execute(text("INSERT INTO asset_questions (id, conversation_id, client_request_id, request_hash, request_json, status, result_json, created_at, finished_at) VALUES ('first', 'old', 'first', 'hash', :request, 'succeeded', :result, '2019-02-01', '2019-02-02'), ('second', 'old', 'second', 'hash', '{}', 'failed', NULL, '2019-03-01', '2019-03-02')"), {"request": json.dumps({"question": "历史问题" * 20}), "result": json.dumps({"answer": "旧回答快照"})})
            upgrade_schema(engine)
            with engine.connect() as connection:
                for table in ("asset_indexes", "asset_facts", "asset_keys", "asset_document_blocks",
                              "asset_document_terms", "asset.asset_projection_jobs"):
                    self.assertIsNone(connection.scalar(text("SELECT to_regclass(:name)"), {"name": table}))
                trigger = connection.scalar(text("SELECT pg_get_functiondef('asset.audit_ledger_row()'::regprocedure)"))
                self.assertNotIn("asset_projection_jobs", trigger)
                self.assertIn("INSERT INTO asset.asset_change_history", trigger)
                row = connection.execute(text("SELECT * FROM asset_conversations WHERE id='old'")).mappings().one()
                self.assertEqual(row["title"], ("历史问题" * 20)[:40])
                self.assertEqual(row["token_hash"], "legacy-hash")
                self.assertEqual(row["expires_at"], datetime(2020, 1, 1))
                self.assertEqual(row["updated_at"], datetime(2019, 3, 2))
                self.assertEqual(connection.scalar(text("SELECT title FROM asset_conversations WHERE id='empty'")), "新对话")
                self.assertEqual(json.loads(connection.scalar(text("SELECT result_json FROM asset_questions WHERE id='first'")))["answer"], "旧回答快照")
                self.assertEqual(connection.scalar(text("SELECT count(*) FROM asset_questions")), 2)
        finally:
            engine.dispose()
            with admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{name}"')
            admin.dispose()
