import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import address_book_router
import db.init_db as init_db_module
from db.models import AddressBookContact, Base, System, SystemContact
from services.contact_service import list_system_contacts, replace_system_contacts


class AddressBookTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "contacts.db"
        self.engine = create_engine(f"sqlite:///{self.path.as_posix()}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        self.session_patch = patch.object(address_book_router, "SessionLocal", self.Session)
        self.session_patch.start()
        app = FastAPI()
        app.include_router(address_book_router.router, prefix="/api")
        self.client = TestClient(app)
        self.url = "/api/address-book/contacts"

    def tearDown(self):
        self.client.close()
        self.session_patch.stop()
        self.engine.dispose()
        self.directory.cleanup()

    def test_crud_normalization_full_replacement_and_missing(self):
        response = self.client.post(self.url, json={"name": " 张三 ", "email": " OPS@EXAMPLE.COM ", "role": "运维", "phone": "123"})
        self.assertEqual(response.status_code, 201)
        saved = response.json()
        self.assertEqual(saved["email"], "ops@example.com")
        self.assertEqual(saved["name"], "张三")
        self.assertEqual(saved["phone"], "123")
        self.assertNotIn("role", saved)
        with self.Session() as db:
            self.assertEqual(db.get(AddressBookContact, saved["id"]).role, "")
        self.assertTrue(saved["enabled"])
        self.assertTrue(saved["created_at"].endswith("Z"))
        detail = f"{self.url}/{saved['id']}"
        self.assertEqual(self.client.get(detail).json(), saved)
        updated = self.client.put(detail, json={"email": "new@example.com", "enabled": False})
        self.assertEqual(updated.status_code, 200)
        self.assertNotIn("role", updated.json())
        self.assertEqual(updated.json()["name"], "")
        self.assertFalse(updated.json()["enabled"])
        response = self.client.delete(detail)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        for response in (self.client.get(detail), self.client.delete(detail), self.client.put(detail, json={"email": "x@example.com"})):
            self.assertEqual(response.status_code, 404)

    def test_invalid_inputs_are_400_and_duplicate_email_is_409(self):
        invalid = [None, [], {}, {"email": "bad"}, {"email": "x@example.com", "enabled": 1},
                   {"email": "x@example.com", "name": None}, {"email": "x@example.com", "phone": "1" * 65},
                   {"email": "x@example.com", "name": "长" * 256}, {"email": "x@example.com", "id": 1}]
        for payload in invalid:
            with self.subTest(payload=payload):
                response = self.client.post(self.url, content="null" if payload is None else None, json=payload if payload is not None else None)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["detail"]["code"], "CONTACT_INVALID")
        self.assertEqual(self.client.post(self.url, content="{").status_code, 400)
        self.client.post(self.url, json={"email": "x@example.com"})
        response = self.client.post(self.url, json={"email": " X@EXAMPLE.COM "})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "CONTACT_EMAIL_EXISTS")
        second = self.client.post(self.url, json={"email": "y@example.com"}).json()
        self.assertEqual(self.client.put(f"{self.url}/{second['id']}", json={"email": "x@example.com"}).status_code, 409)
        self.assertEqual(self.client.get(f"{self.url}/{second['id']}").json()["email"], "y@example.com")

    def test_filters_pagination_and_literal_search(self):
        self.client.post(self.url, json={"email": "a@example.com", "name": "100%_负责人", "phone": "12345"})
        with self.Session.begin() as db:
            old_contact = AddressBookContact(email="b@example.com", role="归档角色", enabled=False)
            db.add(old_contact)
            db.flush()
            newest_id = old_contact.id
        newest = self.client.get(self.url).json()["items"][0]
        self.assertEqual(newest["id"], newest_id)
        self.assertNotIn("role", newest)
        for query in ("%_", "12345", "100", "a@example.com"):
            self.assertEqual(self.client.get(self.url, params={"q": query}).json()["total"], 1)
        self.assertEqual(self.client.get(self.url, params={"q": "归档角色", "enabled": False}).json()["total"], 0)
        self.assertEqual(self.client.get(self.url, params={"enabled": False}).json()["total"], 1)
        page = self.client.get(self.url, params={"offset": 1, "limit": 1}).json()
        self.assertEqual((page["total"], page["offset"], page["limit"], len(page["items"])), (2, 1, 1, 1))
        for params in ({"offset": -1}, {"limit": 0}, {"limit": 201}, {"q": "x" * 101}, {"enabled": "invalid"}):
            self.assertEqual(self.client.get(self.url, params=params).status_code, 422)

    def test_address_book_changes_do_not_modify_copied_system_owner(self):
        saved = self.client.post(self.url, json={"email": "owner@example.com", "name": "原负责人"}).json()
        with self.Session() as db:
            system = System(system_key="test_BM", system_name="test", normalized_name="test", domain="BM")
            db.add(system)
            db.flush()
            db.add(SystemContact(system_id=system.id, name=saved["name"], email=saved["email"]))
            db.commit()
        self.client.put(f"{self.url}/{saved['id']}", json={"email": "changed@example.com"})
        self.client.delete(f"{self.url}/{saved['id']}")
        with self.Session() as db:
            owner = db.scalars(select(SystemContact)).one()
            self.assertEqual((owner.name, owner.email), ("原负责人", "owner@example.com"))

    def test_existing_database_initialization_adds_independent_table(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE address_book_contacts")
        with patch.object(init_db_module, "engine", self.engine), patch.object(init_db_module, "DATABASE_PATH", self.path):
            init_db_module.init_db()
            init_db_module.init_db()
        self.assertIn("address_book_contacts", inspect(self.engine).get_table_names())

    def test_system_contacts_ignore_legacy_roles_on_read_and_write(self):
        with self.Session() as db:
            system = System(system_key="legacy-owner", system_name="test", normalized_name="test", domain="BM")
            db.add(system)
            db.flush()
            db.add(SystemContact(system_id=system.id, name="负责人", email="owner@example.com", phone="123", role="旧角色"))
            db.commit()

            original = list_system_contacts(db, system.id)[0]
            self.assertEqual((original["name"], original["email"], original["phone"]), ("负责人", "owner@example.com", "123"))
            self.assertNotIn("role", original)
            [updated] = replace_system_contacts(db, system.id, [{**original, "role": "旧客户端", "phone": "456"}])
            self.assertEqual(updated["phone"], "456")
            self.assertNotIn("role", updated)
            self.assertIsNone(db.get(SystemContact, updated["id"]).role)

    def test_openapi_exposes_owner_label_and_json_request_contract(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertEqual(paths[self.url]["get"]["tags"], ["负责人"])
        for path, method in ((self.url, "post"), (f"{self.url}/{{contact_id}}", "put")):
            schema = paths[path][method]["requestBody"]["content"]["application/json"]["schema"]
            self.assertEqual(schema["required"], ["email"])
            self.assertFalse(schema["additionalProperties"])
            self.assertNotIn("role", schema["properties"])
            self.assertEqual(schema["properties"]["phone"]["maxLength"], 64)


if __name__ == "__main__":
    unittest.main()
