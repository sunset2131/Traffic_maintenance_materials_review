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
from db.auth_models import accounts, sessions
from db.schema import require_current_schema, upgrade_schema
from frontend_server import create_frontend_app
from services import authentication as auth
from services.request_runtime import RequestRuntimeMiddleware


class PasswordPolicyTests(unittest.TestCase):
    def test_length_and_mixed_case_are_required(self):
        for password in ("Aa任意附加字符", "Abcdefgh", "Aa" + "a" * 126):
            with self.subTest(password=password):
                auth.validate_new_password(password, password)
        for password, code in (("Abcdefg", "AUTH_PASSWORD_LENGTH"), ("Aa" + "a" * 127, "AUTH_PASSWORD_LENGTH"),
                               ("abcdefgh", "AUTH_PASSWORD_CASE"), ("ABCDEFGH", "AUTH_PASSWORD_CASE")):
            with self.subTest(password=password), self.assertRaises(auth.AuthError) as raised:
                auth.validate_new_password(password, password)
            self.assertEqual(raised.exception.code, code)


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
        upgrade_schema(cls.engine)
        require_current_schema(cls.engine)

    @classmethod
    def drop_database(cls):
        with cls.admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE "{cls.database}" WITH (FORCE)')

    def setUp(self):
        self.factory = sessionmaker(self.engine)
        with self.engine.begin() as connection:
            connection.execute(accounts.delete())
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

    def login(self, client, password):
        return self.post(client, "login", {"username": "admin", "password": password})

    def change(self, client, password, current=None):
        data = {"new_password": password, "confirm_password": password}
        if current is not None:
            data["current_password"] = current
        return self.post(client, "password", data)

    def test_container_activation_only_changes_a_temporary_password(self):
        from scripts.manage_admin import activate

        auth.initialize_admin(self.factory)
        for current, password in (("wrong", "ValidSecret"), ("admin", "bad")):
            with self.assertRaises(auth.AuthError):
                activate(self.factory, current, password, password)
        activate(self.factory, "admin", "ValidSecret", "ValidSecret")
        with self.assertRaises(auth.AuthError) as raised:
            activate(self.factory, "ValidSecret", "Unexpected", "Unexpected")
        self.assertEqual(raised.exception.code, "AUTH_ALREADY_ACTIVATED")
        with self.factory() as db:
            self.assertIsNone(db.execute(select(sessions)).first())
        self.assertEqual(self.login(self.client, "ValidSecret").status_code, 200)

    def test_login_change_expire_logout_and_reset(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertEqual(self.login(self.client, "admin").status_code, 401)
        self.assertTrue(auth.initialize_admin(self.factory))
        self.assertFalse(auth.initialize_admin(self.factory))
        remote = TestClient(self.app, base_url="https://platform.example", client=("192.0.2.4", 8000))
        self.addCleanup(remote.close)
        self.assertEqual(self.login(remote, "admin").json()["detail"]["code"], "AUTH_BOOTSTRAP_LOCAL_ONLY")
        self.assertEqual(self.client.get("/api/systems").status_code, 401)
        initial = self.login(self.client, "admin")
        self.assertEqual(initial.json()["state"], "password_change_required")
        self.assertIn("HttpOnly", initial.headers["set-cookie"])
        for path in ("/api/systems", "/api/settings", "/api/material-templates/sample/download"):
            self.assertEqual(self.client.get(path).json()["detail"]["code"], "AUTH_PASSWORD_CHANGE_REQUIRED")
        self.assertEqual(self.client.post("/api/auth/password", json={}, headers={"Origin": "https://other.example"}).status_code, 403)
        self.assertEqual(self.change(self.client, "admin").status_code, 422)
        first_password = "Aa初次密码测试"
        self.assertEqual(self.change(self.client, first_password).json()["state"], "authenticated")
        self.assertEqual(self.client.get("/api/systems").status_code, 200)
        self.assertFalse(auth.initialize_admin(self.factory))
        logged_in = self.login(remote, first_password)
        self.assertIn("Secure", logged_in.headers["set-cookie"])
        self.assertEqual(self.post(remote, "logout").json()["state"], "anonymous")
        self.assertEqual(self.client.get("/api/systems").status_code, 200)
        self.assertEqual(self.login(remote, first_password).status_code, 200)
        new_password = "Second testing password"
        self.assertEqual(self.change(self.client, new_password, "wrong").status_code, 422)
        self.assertEqual(self.change(self.client, new_password, first_password).json()["state"], "anonymous")
        self.assertEqual(remote.get("/api/systems").status_code, 401)
        self.assertEqual(self.login(remote, new_password).status_code, 200)
        token = remote.cookies.get(COOKIE)
        with self.engine.begin() as connection:
            self.assertNotEqual(connection.scalar(select(accounts.c.password_hash)), new_password)
            self.assertNotEqual(connection.scalar(select(sessions.c.digest)), token)
            connection.execute(update(sessions).values(expires_at=datetime(2000, 1, 1, tzinfo=UTC)))
        self.assertEqual(remote.get("/api/auth/session").json()["state"], "anonymous")
        temporary = "Temporary recovery password"
        auth.reset_admin(self.factory, temporary, temporary)
        self.assertEqual(self.login(remote, temporary).status_code, 403)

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

    def test_lan_http_session_uses_same_origin(self):
        self.assertTrue(auth.initialize_admin(self.factory))
        address = "http://192.0.2.86:8000"
        with TestClient(self.app, base_url=address, client=("192.0.2.21", 50123)) as lan:
            self.assertEqual(lan.get("/api/auth/session").json()["state"], "anonymous")
            self.assertEqual(self.login(lan, "admin").json()["detail"]["code"], "AUTH_BOOTSTRAP_LOCAL_ONLY")
            self.login(self.client, "admin")
            password = "FirstPassword"
            self.assertEqual(self.change(self.client, password).status_code, 200)

            denied = self.post(lan, "login", {"username": "admin", "password": password}, Origin="http://other.example")
            self.assertEqual(denied.json()["detail"]["code"], "AUTH_ORIGIN_FORBIDDEN")
            login = self.login(lan, password)
            self.assertEqual(login.json()["state"], "authenticated")
            self.assertIn("HttpOnly", login.headers["set-cookie"])
            self.assertNotIn("; Secure", login.headers["set-cookie"])
            self.assertEqual(lan.get("/api/systems").status_code, 200)
            bearer = lan.get("/api/asset-ledger/table-catalog", headers={"Authorization": "Bearer sample"})
            self.assertEqual(bearer.json()["detail"]["code"], "AUTH_HTTPS_REQUIRED")
            self.assertEqual(self.post(lan, "logout").status_code, 200)
            self.assertEqual(lan.get("/api/systems").status_code, 401)

    def test_password_change_revokes_every_session(self):
        self.assertTrue(auth.initialize_admin(self.factory))
        self.login(self.client, "admin")
        limited = self.client.cookies.get(COOKIE)
        password = "Initial lengthy passphrase"
        first = self.change(self.client, password)
        self.assertEqual(first.json()["state"], "authenticated")
        self.assertIsNone(auth.read_session(self.factory, limited))
        second = TestClient(self.app, base_url="https://platform.example", client=("192.0.2.4", 8000))
        self.addCleanup(second.close)
        self.assertEqual(self.login(second, password).status_code, 200)
        self.assertEqual(self.change(self.client, "Replacement passphrase", "incorrect").status_code, 422)
        replacement = "AaBcDefg"
        self.assertEqual(self.change(self.client, replacement, password).json()["state"], "anonymous")
        self.assertEqual(second.get("/api/systems").status_code, 401)
        self.assertEqual(self.login(second, password).status_code, 401)
        self.assertEqual(self.login(second, replacement).status_code, 200)

    def test_proxied_sessions_and_streamed_upload(self):
        import review_task_router
        from services import review_upload_service

        self.assertTrue(auth.initialize_admin(self.factory))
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
            remote = TestClient(proxy, base_url="https://platform.example", client=("192.0.2.4", 8000))
            self.addCleanup(remote.close)
            with (
                patch.object(review_task_router, "SessionLocal", self.factory),
                patch.object(review_task_router, "UPLOAD_DIR", uploads),
                patch.object(review_upload_service, "UPLOAD_DIR", uploads),
                TestClient(proxy, base_url=self.origin, client=("127.0.0.1", 8001)) as client,
                TestClient(proxy, base_url="http://192.0.2.86:8000", client=("192.0.2.21", 8002)) as lan,
            ):
                denied = self.post(remote, "login", {"username": "admin", "password": "admin"}, **{
                    "X-Settings-Client": "127.0.0.1", "X-Forwarded-For": "127.0.0.1", "X-Forwarded-Proto": "https",
                })
                self.assertEqual(denied.status_code, 403)
                origin = {"Origin": self.origin}
                path = "/api/review-uploads"
                content = io.BytesIO()
                with zipfile.ZipFile(content, "w") as archive:
                    archive.writestr("1.统一服务台/material.txt", "联系人：测试")
                payload = {"task_type": "new_full", "file_name": "materials.zip", "file_size": len(content.getvalue()),
                           "contacts": [{"name": "负责人", "email": "owner@example.com"}]}
                self.assertEqual(client.post(path, json=payload, headers=origin).status_code, 401)
                self.assertEqual(self.login(client, "admin").status_code, 200)
                self.assertEqual(client.post(path, json=payload, headers=origin).status_code, 403)
                self.assertEqual(self.change(client, "Some strong passphrase").status_code, 200)
                self.assertEqual(self.login(lan, "Some strong passphrase").status_code, 200)
                self.assertEqual(lan.get("/api/systems").status_code, 200)
                anonymous = TestClient(proxy, base_url=self.origin, client=("127.0.0.1", 8002))
                try:
                    self.assertEqual(anonymous.get("/api/systems").status_code, 401)
                finally:
                    anonymous.close()
                created = client.post(path, json=payload, headers=origin)
                self.assertEqual(created.status_code, 201, created.text)
                completed = client.put(
                    f"{path}/{created.json()['upload']['id']}/content", content=content.getvalue(),
                    headers={**origin, "Content-Type": "application/zip"},
                )
                self.assertEqual(completed.status_code, 202, completed.text)
