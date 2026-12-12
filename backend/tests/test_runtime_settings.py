import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import configure_settings_provider, setting, settings_scope
from db.runtime_settings_models import groups
from db.schema import require_current_schema, upgrade_schema
from services.runtime_settings.boundary import settings_client
from services.runtime_settings.catalog import ALIASES, FIELDS, SettingsError, resolve_values
from services.runtime_settings.env_file import parse_env, read_env_file, save_env, update_text
from services.runtime_settings.runtime import SettingsRuntime, _settings_encryption_key
from services.runtime_settings.store import decrypt_value, encrypt_value
from settings_router import router


class RuntimeSettingsTests(unittest.TestCase):
    def test_settings_encryption_key_is_read_from_env_file_with_process_override(self):
        key_in_file = base64.urlsafe_b64encode(bytes(range(32))).decode()
        key_in_process = base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode()
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                _settings_encryption_key({}, {"SETTINGS_ENCRYPTION_KEY": key_in_file}),
                key_in_file,
            )
            self.assertEqual(
                _settings_encryption_key(
                    {"SETTINGS_ENCRYPTION_KEY": key_in_process},
                    {"SETTINGS_ENCRYPTION_KEY": key_in_file},
                ),
                key_in_process,
            )

    def test_catalog_covers_env_example_and_supported_aliases(self):
        path = Path(__file__).resolve().parents[2] / ".env.example"
        self.assertFalse(read_env_file(path).values.keys() - FIELDS.keys())
        self.assertIn("MAIL_HOST", ALIASES["SMTP_HOST"])

    def test_value_precedence_and_snapshot(self):
        file_values = {"AI_MODEL": "file", "SMTP_HOST": "standard", "MAIL_HOST": "alias"}
        overrides = {"AI_MODEL": "web"}
        values, _ = resolve_values({"AI_MODEL": "process"}, file_values, overrides)
        self.assertEqual(values["AI_MODEL"], "process")
        self.assertEqual(values["SMTP_HOST"], "standard")
        current = {"AI_MODEL": "old"}
        configure_settings_provider(lambda: current)
        try:
            with settings_scope():
                current = {"AI_MODEL": "new"}
                self.assertEqual(setting("AI_MODEL"), "old")
            self.assertEqual(setting("AI_MODEL"), "new")
        finally:
            configure_settings_provider(None)

    def test_env_preserves_comments_unknown_values_and_newline(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            original = parse_env("# 配置\r\nBACKEND_PORT=8005\r\nUNRELATED=keep\r\n".encode())
            path.write_bytes(original.content)
            updated = update_text(original, {"BACKEND_PORT": 9001})
            save_env(path, original, updated)
            self.assertEqual(path.read_bytes(), "# 配置\r\nBACKEND_PORT=9001\r\nUNRELATED=keep\r\n".encode())
            self.assertEqual(path.with_name(".env.settings-backup").read_bytes(), original.content)
            with self.assertRaises(SettingsError):
                save_env(path, original, updated)

    def test_secret_encryption_authenticates_field(self):
        key = base64.urlsafe_b64encode(bytes(range(32))).decode()
        secret = "secret-for-test"
        ciphertext = encrypt_value("AI_API_KEY", secret, key)
        self.assertNotIn(secret, ciphertext)
        self.assertEqual(decrypt_value("AI_API_KEY", ciphertext, key), secret)
        with self.assertRaises(SettingsError):
            decrypt_value("SMTP_PASSWORD", ciphertext, key)

    def test_external_request_cannot_claim_a_trusted_forwarded_address(self):
        app = FastAPI()

        @app.get("/")
        def sample(request: Request):
            try:
                return {"client": settings_client(request)}
            except SettingsError as error:
                return {"status": error.status}

        with TestClient(app, client=("203.0.113.15", 5000)) as client:
            self.assertEqual(client.get("/", headers={"x-settings-client": "127.0.0.1"}).json(), {"status": 403})

    def test_retired_search_settings_and_secrets_are_ignored(self):
        from types import SimpleNamespace
        legacy = {"asset_qa": {
            "values_json": {"ASSET_QA_AI_MODEL": "unused", "ASSET_QA_PAGE_ENABLED": False},
            "secrets_json": {"ASSET_QA_AI_API_KEY": "obsolete-ciphertext"},
        }}
        env = parse_env(b"ASSET_QA_ENABLED=true\nASSET_QA_AI_CONCURRENCY=4\n")
        with patch("services.runtime_settings.store.decrypt_value") as decrypt:
            values, _, _ = SettingsRuntime._values(SimpleNamespace(process_env={}), env, legacy)
        decrypt.assert_not_called()
        self.assertFalse(any(key.startswith(("ASSET_QA_", "ASSET_INDEX_")) for key in values))
        self.assertFalse(any(field.group == "asset_qa" for field in FIELDS.values()))

    def test_search_routes_removed(self):
        import main
        paths = set(main.app.openapi()["paths"])
        self.assertFalse(hasattr(main, "app_features"))
        self.assertTrue({"/api/asset-search", "/api/systems/{system_id}/asset-index", "/api/features"}.isdisjoint(paths))
        self.assertIn("/api/asset-ledger/history", paths)
        self.assertTrue(any(path.startswith("/api/integration/v1/") for path in paths))


@unittest.skipUnless(os.environ.get("POSTGRES_TEST_ADMIN_URL"), "POSTGRES_TEST_ADMIN_URL 未配置")
class SettingsPostgreSQLTests(unittest.TestCase):
    def test_api_pipeline_saves_restarts_and_reloads(self):
        database = "review_test_" + uuid4().hex
        admin = create_engine(os.environ["POSTGRES_TEST_ADMIN_URL"], isolation_level="AUTOCOMMIT", hide_parameters=True)
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{database}"')
        engine = create_engine(admin.url.set(database=database), hide_parameters=True)
        try:
            upgrade_schema(engine)
            require_current_schema(engine)
            sessions = sessionmaker(engine)
            key = base64.urlsafe_b64encode(bytes(range(32))).decode()
            with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"SETTINGS_ENCRYPTION_KEY": key}):
                path = Path(temp) / ".env"
                path.write_text("BACKEND_PORT=8005\nAI_MODEL=file-model\nAI_API_KEY=file-key\n", encoding="utf-8")
                runtime = SettingsRuntime(sessions, path, {})
                app = FastAPI()
                app.state.runtime_settings = runtime
                app.include_router(router, prefix="/api")
                with TestClient(app, base_url="http://10.10.0.10:8000", client=("10.10.0.20", 50900)) as client:
                    http = {"origin": "http://10.10.0.10:8000"}
                    start = client.get("/api/settings").json()
                    group = next(item for item in start["groups"] if item["key"] == "review_ai")
                    payload = {
                        "group_version": group["version"], "effective_version": group["effective_version"],
                        "file_version": group["file_version"], "changes": {
                            "AI_MODEL": {"action": "set", "value": "new-model"},
                            "AI_API_KEY": {"action": "set", "value": "private-setting-test"},
                        },
                    }
                    with patch("services.runtime_settings.runtime.validate_target"):
                        denied = client.patch("/api/settings/groups/review_ai", json=payload, headers={"origin": "http://foreign.example"})
                        self.assertEqual(denied.status_code, 403)
                        result = client.patch("/api/settings/groups/review_ai", json=payload, headers=http)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertNotIn("private-setting-test", result.text)
                    self.assertEqual(runtime.live()["AI_MODEL"], "new-model")
                    self.assertEqual(client.patch("/api/settings/groups/review_ai", json=payload, headers=http).status_code, 409)
                    ai_group = next(item for item in result.json()["groups"] if item["key"] == "review_ai")
                    wrong_destination = {
                        "group_version": ai_group["version"], "effective_version": ai_group["effective_version"],
                        "file_version": ai_group["file_version"], "changes": {
                            "AI_BASE_URL": {"action": "set", "value": "https://other-ai.invalid/v1"},
                            "AI_API_KEY": {"action": "restore_file"},
                        },
                    }
                    with patch("services.runtime_settings.runtime.validate_target"):
                        refused = client.patch("/api/settings/groups/review_ai", json=wrong_destination, headers=http)
                    self.assertEqual(refused.status_code, 422)
                    self.assertEqual(runtime.live()["AI_API_KEY"], "private-setting-test")
                    with sessions() as db:
                        row = db.execute(select(groups).where(groups.c.key == "review_ai")).mappings().one()
                        self.assertNotIn("AI_API_KEY", row["values_json"])
                        self.assertNotIn("private-setting-test", row["secrets_json"]["AI_API_KEY"])
                    deployment = next(item for item in result.json()["groups"] if item["key"] == "deployment")
                    payload = {"group_version": deployment["version"], "effective_version": deployment["effective_version"],
                               "file_version": deployment["file_version"],
                               "changes": {"BACKEND_PORT": {"action": "set", "value": 8006}}}
                    result = client.patch("/api/settings/groups/deployment", json=payload, headers=http)
                    self.assertEqual(result.status_code, 200, result.text)
                    deploy = next(item for item in result.json()["groups"] if item["key"] == "deployment")
                    port = next(item for item in deploy["fields"] if item["key"] == "BACKEND_PORT")
                    self.assertEqual((port["value"], port["next_value"], port["pending"]), (8005, 8006, True))
                    self._check_container_upgrade(app, client, http, path, sessions)
                    app.state.runtime_settings = runtime
                    path.write_text("BACKEND_PORT=8006\nNOTIFICATION_ENABLED=true\n", encoding="utf-8")
                    runtime.refresh(wait_for_stability=True)
                    self.assertFalse(runtime.live()["NOTIFICATION_ENABLED"])
                    runtime.refresh(wait_for_stability=True)
                    self.assertTrue(runtime.live()["NOTIFICATION_ENABLED"])
                    path.write_text("NOTIFICATION_ENABLED=invalid\n", encoding="utf-8")
                    self.assertEqual(client.post("/api/settings/reload-env", json={}, headers=http).status_code, 422)
                    self.assertTrue(runtime.live()["NOTIFICATION_ENABLED"])
                    history = client.get("/api/settings/history").json()
                    self.assertGreaterEqual(history["total"], 3)
                    self.assertNotIn("private-setting-test", str(history))
                path.write_text("BACKEND_PORT=8006\n", encoding="utf-8")
                restored = SettingsRuntime(sessions, path, {})
                self.assertEqual(restored.live()["AI_API_KEY"], "private-setting-test")
        finally:
            engine.dispose()
            with admin.begin() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{database}"')
            admin.dispose()

    def _check_container_upgrade(self, app, client, http, path, sessions):
        # Native installations still support editing file values shadowed by the process.
        injected = {"BACKEND_PORT": "8000", "EVIDENCE_MARKDOWN_ENABLED": "true", "ASSET_QA_ENABLED": "true"}
        with patch("services.runtime_settings.deployment._CONTAINER_MARKERS", ()):
            app.state.runtime_settings = SettingsRuntime(sessions, path, injected)
        groups_by_key = {g["key"]: g for g in client.get("/api/settings").json()["groups"]}
        self.assertNotIn("asset_qa", groups_by_key)
        group = groups_by_key["deployment"]
        changes = {"DATABASE_POOL_SIZE": 9, "BACKEND_PORT": 8041, "EVIDENCE_MARKDOWN_ENABLED": False}
        payload = {"group_version": group["version"], "effective_version": group["effective_version"],
                   "file_version": group["file_version"],
                   "changes": {k: {"action": "set", "value": v} for k, v in changes.items()}}
        result = client.patch("/api/settings/groups/deployment", json=payload, headers=http)
        self.assertEqual(result.status_code, 200, result.text)
        fields = {f["key"]: f for g in result.json()["groups"] for f in g["fields"]}
        self.assertTrue(fields["DATABASE_POOL_SIZE"]["pending"])
        self.assertEqual(fields["BACKEND_PORT"]["file_value"], 8041)
        self.assertFalse(fields["EVIDENCE_MARKDOWN_ENABLED"]["file_value"])
        # The same volume reused under Compose must not expose or overwrite legacy backups.
        injected["PLATFORM_DEPLOYMENT_MODE"] = "compose"
        restarted = SettingsRuntime(sessions, path, injected)
        self.assertEqual(restarted.bootstrap["DATABASE_POOL_SIZE"], 9)
        self.assertEqual(restarted.bootstrap["BACKEND_PORT"], 8000)
        self.assertTrue(restarted.bootstrap["EVIDENCE_MARKDOWN_ENABLED"])
        app.state.runtime_settings = restarted
        state = client.get("/api/settings").json()
        self.assertEqual(state["deployment_mode"], "compose")
        group = next(g for g in state["groups"] if g["key"] == "deployment")
        fields = {f["key"]: f for f in group["fields"]}
        self.assertNotIn("file_value", fields["BACKEND_PORT"])
        self.assertTrue(fields["EVIDENCE_MARKDOWN_ENABLED"]["read_only"])
        payload.update(group_version=group["version"], effective_version=group["effective_version"],
                       file_version=group["file_version"])
        payload["changes"]["DATABASE_POOL_SIZE"]["value"] = 11
        before = path.read_bytes(), path.with_name(".env.settings-backup").read_bytes()
        history = client.get("/api/settings/history").json()
        refused = client.patch("/api/settings/groups/deployment", json=payload, headers=http)
        self.assertEqual(refused.status_code, 422)
        self.assertEqual(set(refused.json()["detail"]["fields"]), {"BACKEND_PORT", "EVIDENCE_MARKDOWN_ENABLED"})
        self.assertEqual(before, (path.read_bytes(), path.with_name(".env.settings-backup").read_bytes()))
        self.assertEqual(client.get("/api/settings/history").json(), history)
        self.assertEqual(client.get("/api/settings").json(), state)
        payload["changes"] = {"DATABASE_POOL_SIZE": {"action": "set", "value": 11}}
        saved = client.patch("/api/settings/groups/deployment", json=payload, headers=http)
        self.assertEqual(saved.status_code, 200, saved.text)
        pool = next(f for g in saved.json()["groups"] for f in g["fields"] if f["key"] == "DATABASE_POOL_SIZE")
        self.assertEqual((pool["value"], pool["next_value"], pool["pending"]), (9, 11, True))
        self.assertEqual(SettingsRuntime(sessions, path, injected).bootstrap["DATABASE_POOL_SIZE"], 11)
        self.assertEqual(read_env_file(path).values["BACKEND_PORT"], "8041")
