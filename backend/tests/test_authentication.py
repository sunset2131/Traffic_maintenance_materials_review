import io
from datetime import UTC, datetime
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
import zipfile

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import auth_router
from auth_router import AuthenticationMiddleware, COOKIE
from db.auth_models import goc_sessions as sessions
from db.schema import migration_config, require_current_schema, upgrade_schema
from frontend_server import create_frontend_app
from services import authentication as auth
from services.request_runtime import RequestRuntimeMiddleware


class VerificationClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_verifier_contract(self):
        key = "k" * 64
        identity = {"username": "alice", "display_name": "Alice", "user_id": "1"}
        calls = []

        def respond(request):
            calls.append(request)
            return response

        with patch.dict(os.environ, {"GOC_AUTH_CLIENT_KEY": key, "GOC_AUTH_SERVICE_URL": "http://auth:8000"}):
            transport = httpx.MockTransport(respond)
            response = httpx.Response(200, json=identity)
            self.assertEqual(await auth.verify_snc_token("fake", transport=transport), identity)
            self.assertEqual(str(calls[0].url), "http://auth:8000/v1/auth/verify")
            self.assertEqual(calls[0].headers["authorization"], "Bearer " + key)
            for response, status in (
                (httpx.Response(200, json={**identity, "username": " "}), 502),
                (httpx.Response(200, json={**identity, "user_id": True}), 502),
                (httpx.Response(200, json={**identity, "token": "fake"}), 502),
                (httpx.Response(302, headers={"location": "http://invalid.test"}), 502),
                (httpx.Response(401, json={"detail": {"code": "CLIENT_UNAUTHORIZED"}}), 503),
                (httpx.Response(403, json={"detail": {"code": "GOC_TOKEN_INVALID"}}), 401),
                (httpx.Response(504), 504),
            ):
                with self.assertRaises(auth.AuthError) as raised:
                    await auth.verify_snc_token("fake", transport=transport)
                self.assertEqual(raised.exception.status, status)
                self.assertNotIn("fake", str(raised.exception))
        self.assertEqual(len(calls), 8)


@unittest.skipUnless(os.environ.get("POSTGRES_TEST_ADMIN_URL"), "POSTGRES_TEST_ADMIN_URL 未配置")
class AuthenticationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin = create_engine(os.environ["POSTGRES_TEST_ADMIN_URL"], isolation_level="AUTOCOMMIT", hide_parameters=True)
        cls.addClassCleanup(cls.admin.dispose)
        cls.database = "review_auth_test_" + uuid4().hex
        with cls.admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{cls.database}"')
        cls.addClassCleanup(cls.drop_database)
        cls.engine = create_engine(cls.admin.url.set(database=cls.database), hide_parameters=True)
        cls.addClassCleanup(cls.engine.dispose)
        from alembic import command
        with cls.engine.begin() as db:
            config = migration_config()
            config.attributes["connection"] = db
            command.upgrade(config, "20261212_03")
            db.exec_driver_sql("INSERT INTO platform_auth.accounts VALUES ('admin', 'unused', false)")
            db.exec_driver_sql("INSERT INTO platform_auth.sessions VALUES (repeat('a', 64), 'admin', now() + interval '1 day')")
        upgrade_schema(cls.engine)
        require_current_schema(cls.engine)

    @classmethod
    def drop_database(cls):
        with cls.admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE "{cls.database}" WITH (FORCE)')

    def setUp(self):
        self.factory = sessionmaker(self.engine)
        with self.engine.begin() as connection:
            connection.execute(sessions.delete())
            connection.exec_driver_sql("DELETE FROM platform_auth.goc_users")
        self.enterContext(patch.object(auth_router, "COOKIE_PATH", "/api"))
        self.verifier = self.enterContext(patch.object(auth, "verify_snc_token"))
        self.verifier.return_value = {"username": "alice", "display_name": "Alice", "user_id": "101"}
        limiter = patch.object(auth_router, "_attempts", {})
        limiter.start()
        self.addCleanup(limiter.stop)
        self.app = FastAPI()
        self.app.state.auth_session_factory = self.factory
        self.app.include_router(auth_router.router, prefix="/api")
        self.app.add_middleware(RequestRuntimeMiddleware)
        self.app.add_middleware(AuthenticationMiddleware, session_factory=self.factory)

        async def ok():
            return {"ok": True}

        for path, method in (
            ("health", "GET"), ("systems", "GET"), ("settings", "GET"), ("material-templates/sample/download", "GET"),
            ("asset-ledger/table-catalog", "GET"), ("asset-ledger/sync/1/B", "POST"),
        ):
            self.app.add_api_route(f"/api/{path}", ok, methods=[method])
        self.origin = "http://127.0.0.1:9089"
        self.client = TestClient(self.app, base_url=self.origin, client=("127.0.0.1", 50123))
        self.addCleanup(self.client.close)

    def post(self, client, path, data=None, **headers):
        return client.post("/api/auth/" + path, json=data, headers={"Origin": str(client.base_url).rstrip("/"), **headers})

    def login(self, client, token="ticket"):
        return self.post(client, "goc", {"snc_token": token})

    def test_legacy_sessions_are_preserved_but_not_accepted(self):
        with self.engine.connect() as db:
            self.assertEqual(db.exec_driver_sql("SELECT username FROM platform_auth.sessions").scalar_one(), "admin")
        self.client.cookies.set("review_session", "x" * 43)
        self.assertEqual(self.client.get("/api/systems").status_code, 401)
        self.assertEqual(self.client.get("/api/auth/session").json(), {"state": "anonymous"})

    def test_entry_rejects_ambiguous_json_and_cross_origin(self):
        self.login(self.client)
        self.verifier.reset_mock()
        response = self.post(self.client, "goc", {"snc_token": "test"}, Origin="https://other.test")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get("/api/systems").status_code, 200)
        headers = {"Content-Type": "application/json", "Origin": self.origin}
        for data, expected in ((b'{"snc_token":"a","snc_token":"b"}', 400),
                               (b'{"snc_token":"a","username":"fake"}', 400),
                               (b"X" * 16385, 413), (b'{"snc_token":true}', 400)):
            response = self.client.post("/api/auth/goc", headers=headers, content=data)
            self.assertEqual(response.status_code, expected)
            self.assertEqual(self.client.get("/api/systems").status_code, 401)
        self.verifier.assert_not_called()

    def test_goc_only_login_replace_expire_logout(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertEqual(self.client.get("/api/systems").status_code, 401)
        self.assertEqual(self.post(self.client, "login", {"username": "admin", "password": "admin"}).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/goc", json={"snc_token": "fake"}).status_code, 403)
        self.verifier.assert_not_called()
        logged_in = self.login(self.client)
        self.assertEqual(logged_in.json(), {"state": "authenticated", **self.verifier.return_value})
        self.assertIn("HttpOnly", logged_in.headers["set-cookie"])
        self.assertNotIn("Secure", logged_in.headers["set-cookie"])
        first = self.client.cookies.get(COOKIE)
        self.assertEqual(self.post(self.client, "password").status_code, 404)
        self.assertEqual(self.post(self.client, "login").status_code, 404)
        self.verifier.return_value = {"username": "bob", "display_name": "Bob", "user_id": None}
        self.assertEqual(self.login(self.client).json()["username"], "bob")
        self.assertIsNone(auth.read_session(self.factory, first))
        self.assertEqual(self.client.get("/api/systems").status_code, 200)
        second = self.client.cookies.get(COOKIE)
        self.assertEqual(self.post(self.client, "logout").json()["state"], "anonymous")
        self.assertIsNone(auth.read_session(self.factory, second))
        with TestClient(self.app, base_url="https://review.example") as client:
            self.assertIn("Secure", self.login(client).headers["set-cookie"])
            with self.engine.begin() as db:
                row = db.execute(select(sessions)).mappings().one()
                self.assertNotIn(client.cookies.get(COOKIE), str(row))
                self.assertNotIn("ticket", str(row))
                db.execute(update(sessions).values(expires_at=datetime(2000, 1, 1, tzinfo=UTC)))
            self.assertEqual(client.get("/api/auth/session").json()["state"], "anonymous")

    def test_conflict_is_anonymous_and_no_tag_is_reused(self):
        first = self.login(self.client)
        tag = first.headers["x-upload-session-tag"]
        self.assertRegex(tag, r"^[0-9a-f]{32}$")
        self.assertEqual(self.client.get("/api/auth/session").headers["x-upload-session-tag"], tag)
        old = self.client.cookies.get(COOKIE)
        self.verifier.return_value["user_id"] = "102"
        failed = self.login(self.client)
        self.assertEqual(failed.status_code, 409)
        self.assertIn("GOC_IDENTITY_CONFLICT", failed.text)
        self.assertNotIn("x-upload-session-tag", failed.headers)
        self.assertIsNone(auth.read_session(self.factory, old))
        self.assertIsNone(auth.read_session(self.factory, tag))
        self.assertNotIn("x-upload-session-tag", self.client.get("/api/auth/session").headers)
        self.verifier.return_value["user_id"] = "101"
        self.assertNotEqual(self.login(self.client).headers["x-upload-session-tag"], tag)

    def test_binding_collision_preserves_other_browser_sessions_and_rolls_back_edits(self):
        self.verifier.return_value = {"username": "alice", "display_name": "First", "user_id": None}
        self.assertEqual(self.login(self.client).status_code, 200)
        previous = self.client.cookies.get(COOKIE)
        with TestClient(self.app, base_url=self.origin) as other:
            self.assertEqual(self.login(other).status_code, 200)
            with TestClient(self.app, base_url=self.origin) as owner:
                self.verifier.return_value = {"username": "bob", "display_name": "Owner", "user_id": "1"}
                self.assertEqual(self.login(owner).status_code, 200)
                self.verifier.return_value = {"username": "alice", "display_name": "Changed", "user_id": "1"}
                self.assertEqual(self.login(self.client).status_code, 409)
                self.assertIsNone(auth.read_session(self.factory, previous))
                self.assertEqual(owner.get("/api/auth/session").json()["username"], "bob")
                self.assertEqual(other.get("/api/auth/session").json()["display_name"], "First")
                self.verifier.return_value["user_id"] = "2"
                self.assertEqual(self.login(self.client).status_code, 200)
                self.assertEqual(other.get("/api/auth/session").json(), {"state": "anonymous"})
                self.assertEqual(owner.get("/api/systems").status_code, 200)

    def test_failed_switch_revokes_previous_even_for_malformed_input(self):
        for token, expected in (("", 400), ("bad", 401), ("unavailable", 503)):
            self.verifier.side_effect = None
            self.assertEqual(self.login(self.client).status_code, 200)
            previous = self.client.cookies.get(COOKIE)
            self.verifier.side_effect = auth.AuthError(expected, "GOC_ERROR", "Rejected")
            response = self.login(self.client, token)
            self.assertEqual(response.status_code, expected)
            self.assertNotIn(COOKIE, self.client.cookies)
            self.assertIsNone(auth.read_session(self.factory, previous))
            self.assertEqual(self.client.get("/api/systems").status_code, 401)

    def test_service_scope_is_opt_in_and_https_only(self):
        client = TestClient(self.app, base_url="https://platform.example", client=("192.0.2.4", 8000))
        self.addCleanup(client.close)
        token = "service-test-credential-" + uuid4().hex
        headers = {"Authorization": f"Bearer {token}"}
        with patch.dict(os.environ, {"AUTH_ASSET_LEDGER_TOKEN": ""}):
            self.assertEqual(client.get("/api/asset-ledger/table-catalog", headers=headers).status_code, 401)
        with patch.dict(os.environ, {"AUTH_ASSET_LEDGER_TOKEN": token}):
            self.assertEqual(client.get("/api/asset-ledger/table-catalog", headers=headers).status_code, 200)
            for method, path in (("get", "/api/settings"), ("post", "/api/asset-ledger/sync/1/B"),
                                 ("post", "/api/asset-ledger/table-catalog"), ("get", "/api/asset-ledger/table-catalog/extra")):
                self.assertEqual(client.request(method, path, headers=headers).status_code, 403)
            self.assertEqual(self.client.get("/api/asset-ledger/table-catalog", headers=headers).status_code, 403)

    def test_upload_precondition_rejects_session_change_after_ui_preflight(self):
        header = "X-Expected-Upload-Session"
        old = self.login(self.client).headers["x-upload-session-tag"]
        self.verifier.return_value = {"username": "bob", "display_name": "Bob", "user_id": "2"}
        tag = self.login(self.client).headers["x-upload-session-tag"]
        for method, path in (("POST", "/api/review-uploads"), ("GET", "/api/review-uploads/old"),
                             ("PUT", "/api/review-uploads/old/content"), ("DELETE", "/api/review-uploads/old"),
                             ("POST", "/api/review-uploads/old/confirm"), ("POST", "/api/upload-admissions")):
            response = self.client.request(method, path, headers={"Origin": self.origin, header: old})
            self.assertEqual(response.status_code, 409, (method, path))
            self.assertEqual(response.json()["detail"]["code"], "UPLOAD_SESSION_CHANGED")
            self.assertNotIn(tag, response.text)
            self.assertNotIn(old, response.text)
        for values in ([tag, old], [""], ["malformed"]):
            response = self.client.get("/api/review-uploads/old", headers=[(header, value) for value in values])
            self.assertEqual(response.status_code, 409)
        self.assertEqual(self.client.get("/api/auth/session").json()["username"], "bob")
        self.post(self.client, "logout")
        self.assertEqual(self.client.get("/api/review-uploads/old", headers={header: tag}).status_code, 401)

    def test_proxied_sessions_and_streamed_upload(self):
        import review_task_router
        from services import review_upload_service

        self.enterContext(patch.object(auth_router, "COOKIE_PATH", "/smc_api"))
        self.app.include_router(review_task_router.router, prefix="/api")

        class Queue:
            accepting = True

            def wake(self):
                return None

        self.app.state.review_task_manager = Queue()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "index.html").write_text('<script src="/app.js"></script>', encoding="utf-8")
            (root / "app.js").write_text("void 0", encoding="utf-8")
            uploads = root / "uploads"
            uploads.mkdir()
            proxy = create_frontend_app(root, "http://127.0.0.1:8005", httpx.ASGITransport(app=self.app, client=("127.0.0.1", 52000)))
            with (
                patch.object(review_task_router, "SessionLocal", self.factory),
                patch.object(review_task_router, "UPLOAD_DIR", uploads),
                patch.object(review_upload_service, "UPLOAD_DIR", uploads),
                TestClient(proxy, base_url=self.origin, client=("127.0.0.1", 8001)) as client,
            ):
                origin = {"Origin": self.origin}
                path = "/smc_api/review-uploads"
                content = io.BytesIO()
                with zipfile.ZipFile(content, "w") as archive:
                    archive.writestr("1.统一服务台/material.txt", "联系人：测试")
                payload = {"task_type": "new_full", "file_name": "materials.zip", "file_size": len(content.getvalue()),
                           "contacts": [{"name": "负责人", "email": "owner@example.com"}]}
                self.assertEqual(client.post(path, json=payload, headers=origin).status_code, 401)
                login = client.post("/smc_api/auth/goc", json={"snc_token": "alice"}, headers=origin)
                self.assertEqual(login.status_code, 200, login.text)
                self.assertIn("Path=/smc_api", login.headers["set-cookie"])
                self.assertEqual(client.get("/smc_api/auth/session").headers["x-upload-session-tag"],
                                 login.headers["x-upload-session-tag"])
                self.assertEqual(client.get("/smc_api/systems").status_code, 200)
                anonymous = TestClient(proxy, base_url=self.origin, client=("127.0.0.1", 8002))
                try:
                    self.assertEqual(anonymous.get("/smc_api/systems").status_code, 401)
                finally:
                    anonymous.close()
                condition = "X-Expected-Upload-Session"
                stale = {**origin, condition: "stale"}
                self.assertEqual(client.post(path, json=payload, headers=stale).status_code, 409)
                origin[condition] = login.headers["x-upload-session-tag"]
                created = client.post(path, json=payload, headers=origin)
                self.assertEqual(created.status_code, 201, created.text)
                self.assertTrue(created.headers["location"].startswith("/smc_api/"))
                upload_url = f"{path}/{created.json()['upload']['id']}"
                self.assertEqual(client.delete(upload_url, headers=stale).status_code, 409)
                denied = client.put(upload_url + "/content", content=content.getvalue(),
                                    headers={**stale, "Content-Type": "application/zip"})
                self.assertEqual(denied.status_code, 409)
                completed = client.put(
                    f"{path}/{created.json()['upload']['id']}/content", content=content.getvalue(),
                    headers={**origin, "Content-Type": "application/zip"},
                )
                self.assertEqual(completed.status_code, 202, completed.text)
