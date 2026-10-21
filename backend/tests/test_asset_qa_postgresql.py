"""Same asset contract suite against isolated PostgreSQL databases."""
import os
import unittest
import tempfile
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from test_asset_qa import AssetTests
from db.schema import migration_config, upgrade_schema


@unittest.skipUnless(os.environ.get("POSTGRES_TEST_ADMIN_URL"), "POSTGRES_TEST_ADMIN_URL 未配置")
class PostgreSQLAssetTests(AssetTests):
    def setUp(self):
        from unittest.mock import patch
        self.addCleanup(patch.stopall)
        patch("services.asset_qa_ai.configured", return_value=False).start()
        self.name = "review_test_asset_" + uuid4().hex
        self.admin = create_engine(os.environ["POSTGRES_TEST_ADMIN_URL"], isolation_level="AUTOCOMMIT", hide_parameters=True)
        with self.admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{self.name}"')
        self.engine = create_engine(self.admin.url.set(database=self.name), pool_size=2, max_overflow=0, pool_timeout=5, hide_parameters=True)
        upgrade_schema(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        self.directory = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.engine.dispose()
        with self.admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE "{self.name}"')
        self.admin.dispose()
        self.directory.cleanup()


del AssetTests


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
