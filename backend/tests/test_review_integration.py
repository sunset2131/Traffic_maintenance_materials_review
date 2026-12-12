import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import integration_router
from auth_router import AuthenticationMiddleware
from db.models import Base, ReviewItem, ReviewRun, System
from integration_router import _visible_table, router


TOKEN = "R" * 43


class ReviewIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine, tables=[System.__table__, ReviewRun.__table__, ReviewItem.__table__])
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)
        with self.sessions.begin() as db:
            first = System(
                system_key="fixture-a", system_name="授权系统", normalized_name="授权系统",
                domain="B", review_domain="B", review_domains_json='["B"]',
                latest_runs_by_domain_json='{"B":1}',
            )
            second = System(
                system_key="fixture-b", system_name="其他系统", normalized_name="其他系统",
                domain="B", review_domain="B", review_domains_json='["B"]',
            )
            db.add_all([first, second])
            db.flush()
            run = ReviewRun(
                system_id=first.id, run_no=1, domain_run_no=1, review_type="full", status="passed",
                result_message="pass", domain="B", review_domain="B", system_name="授权系统",
                total=1, passed=1, failed=0, pass_rate=1.0, average_score=96.0, min_score=96.0,
                max_score=96.0, coverage_rate=1.0, merged_report_json="{}", raw_report_json="{}",
            )
            db.add(run)
            db.flush()
            db.add(ReviewItem(
                run_id=run.id, system_id=first.id, item_name="接口清单", score=96, pass_threshold=80,
                passed=True, score_level="good", reason="不得输出的原始原因", raw_item_json='{"review_status":"passed","evidence":"secret evidence"}',
            ))
            other_domain_run = ReviewRun(
                system_id=first.id, run_no=2, domain_run_no=1, review_type="full", status="failed",
                result_message="fail", domain="S", review_domain="S", system_name="授权系统",
                total=1, passed=0, failed=1, pass_rate=0.0, average_score=70.0, min_score=70.0,
                max_score=70.0, coverage_rate=1.0, merged_report_json="{}", raw_report_json="{}",
            )
            db.add(other_domain_run)
            db.flush()
            self.other_domain_run_id = other_domain_run.id
            self.system_id = first.id
            self.other_system_id = second.id
            self.run_id = run.id
        self.app = FastAPI()
        self.app.include_router(router, prefix="/api")
        self.app.add_middleware(AuthenticationMiddleware, session_factory=self.sessions)
        self.headers = {"Authorization": f"Bearer {TOKEN}"}
        self.env = patch.dict(os.environ, {
            "AUTH_REVIEW_READ_TOKENS": TOKEN,
            "AUTH_REVIEW_READ_SYSTEM_IDS": str(self.system_id),
            "AUTH_REVIEW_READ_DOMAINS": "B,S",
            "AUTH_REVIEW_READ_CIDRS": "10.0.0.0/8",
        }, clear=False)
        self.env.start()
        self.session_patch = patch.object(integration_router, "SessionLocal", self.sessions)
        self.session_patch.start()
        self.client = TestClient(self.app, base_url="https://platform.example", client=("10.1.2.3", 50000))

    def tearDown(self):
        self.client.close()
        self.session_patch.stop()
        self.env.stop()
        self.engine.dispose()

    def test_scoped_read_api_returns_scores_and_hides_review_free_text(self):
        systems = self.client.get("/api/integration/v1/systems", headers=self.headers)
        self.assertEqual(systems.status_code, 200, systems.text)
        self.assertEqual(systems.headers.get("cache-control"), "no-store")
        self.assertEqual([item["system_id"] for item in systems.json()["items"]], [self.system_id])
        summary = self.client.get(
            f"/api/integration/v1/systems/{self.system_id}/domains/B/review-summary", headers=self.headers,
        )
        self.assertEqual(summary.status_code, 200, summary.text)
        self.assertEqual(summary.json()["average_score"], 96.0)
        items = self.client.get(
            f"/api/integration/v1/systems/{self.system_id}/domains/B/review-runs/{self.run_id}/items",
            headers=self.headers,
        )
        self.assertEqual(items.status_code, 200, items.text)
        self.assertEqual(items.json()["items"][0]["score"], 96.0)
        self.assertNotIn("reason", items.text)
        self.assertNotIn("evidence", items.text)
        runs = self.client.get(
            f"/api/integration/v1/systems/{self.system_id}/domains/B/review-runs", headers=self.headers,
        )
        self.assertEqual(runs.status_code, 200, runs.text)
        self.assertEqual(runs.json()["items"][0]["average_score"], 96.0)
        detail = self.client.get(
            f"/api/integration/v1/systems/{self.system_id}/domains/B/review-runs/{self.run_id}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertNotIn("source_file_name", detail.text)

    def test_credentials_cannot_cross_system_domain_or_write(self):
        cross_system = self.client.get(
            f"/api/integration/v1/systems/{self.other_system_id}", headers=self.headers,
        )
        self.assertEqual(cross_system.status_code, 404)
        cross_domain = self.client.get(
            f"/api/integration/v1/systems/{self.system_id}/domains/M/review-summary", headers=self.headers,
        )
        self.assertEqual(cross_domain.status_code, 404)
        write = self.client.post("/api/integration/v1/systems", headers=self.headers)
        self.assertEqual(write.status_code, 403)

    def test_wildcard_system_scope_allows_all_systems_but_keeps_domain_scope(self):
        with patch.dict(os.environ, {
            "AUTH_REVIEW_READ_SYSTEM_IDS": "*",
            "AUTH_REVIEW_READ_DOMAINS": "B",
        }):
            systems = self.client.get("/api/integration/v1/systems", headers=self.headers)
            self.assertEqual(systems.status_code, 200, systems.text)
            self.assertEqual(
                [item["system_id"] for item in systems.json()["items"]],
                [self.system_id, self.other_system_id],
            )
            other_system = self.client.get(
                f"/api/integration/v1/systems/{self.other_system_id}", headers=self.headers,
            )
            self.assertEqual(other_system.status_code, 200, other_system.text)
            denied_domain = self.client.get(
                f"/api/integration/v1/systems/{self.system_id}/domains/S/review-summary",
                headers=self.headers,
            )
            self.assertEqual(denied_domain.status_code, 404)

    def test_integration_api_never_falls_back_to_browser_session(self):
        with patch("auth_router.auth.read_session") as read_session:
            read_session.return_value = object()
            response = self.client.get("/api/integration/v1/systems")
        self.assertEqual(response.status_code, 401)
        read_session.assert_not_called()

    def test_run_id_must_match_path_domain(self):
        response = self.client.get(
            f"/api/integration/v1/systems/{self.system_id}/domains/B/review-runs/{self.other_domain_run_id}/items",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 404)

    def test_integration_credentials_allow_http_but_require_authorized_source_network(self):
        with TestClient(self.app, base_url="http://platform.example", client=("10.1.2.3", 50000)) as http:
            response = http.get("/api/integration/v1/systems", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        with TestClient(self.app, base_url="http://platform.example", client=("203.0.113.7", 50000)) as remote_http:
            response = remote_http.get("/api/integration/v1/systems", headers=self.headers)
        self.assertEqual(response.status_code, 403)
        with TestClient(self.app, base_url="https://platform.example", client=("203.0.113.7", 50000)) as remote:
            response = remote.get("/api/integration/v1/systems", headers=self.headers)
        self.assertEqual(response.status_code, 403)

    def test_docs_require_browser_session_and_unconfigured_integration_is_disabled(self):
        with TestClient(self.app, base_url="https://platform.example", client=("10.1.2.3", 50000)) as anonymous:
            docs = anonymous.get("/openapi.json")
            self.assertEqual(docs.status_code, 401)
            with patch.dict(os.environ, {"AUTH_REVIEW_READ_TOKENS": ""}):
                disabled = anonymous.get("/api/integration/v1/systems", headers=self.headers)
        self.assertEqual(disabled.status_code, 401)

    def test_existing_asset_ledger_token_does_not_access_integration_api(self):
        with patch.dict(os.environ, {"AUTH_ASSET_LEDGER_TOKEN": "A" * 43}):
            response = self.client.get("/api/integration/v1/systems", headers={"Authorization": f"Bearer {'A' * 43}"})
        self.assertEqual(response.status_code, 401)

    def test_asset_projection_blocks_account_and_sensitive_fields(self):
        with self.assertRaises(HTTPException):
            _visible_table("S-OS", "os_host_account")
        _, fields = _visible_table("B", "system_operations")
        codes = {field for _, field in fields}
        self.assertNotIn("vendor_contact", codes)
        self.assertNotIn("operations_owner", codes)
        self.assertIn("handover_status", codes)


if __name__ == "__main__":
    unittest.main()
