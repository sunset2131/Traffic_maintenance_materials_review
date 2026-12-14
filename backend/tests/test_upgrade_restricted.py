"""Restricted HTTP traffic and local PostgreSQL inventory are separate surfaces."""
import os
import secrets
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
from db.models import ReviewRun, System, ReviewMilestoneSummary
from db.schema import upgrade_schema


@pytest.mark.parametrize("name,value", [
    ("AIOS_MAX_CONCURRENCY", "0"), ("AIOS_MAX_CONCURRENCY", "129"),
    ("AIOS_MAX_CONCURRENCY", "two"), ("AIOS_TIMEOUT_SECONDS", "-1"),
    ("AIOS_TIMEOUT_SECONDS", "1.5"), ("AIOS_HANDOVER_ENABLED", "maybe"),
    ("AIOS_CLIENT_KEY", "not-a-secret"), ("AIOS_CLIENT_KEY", "A"*64),
])
def test_bad_environment_is_explicit(name, value):
    env = dict(os.environ, PLATFORM_ENV_FILE=os.devnull, **{name: value})
    ret = subprocess.run([sys.executable, "-B", "-c", "import config"], env=env,
                         capture_output=True, cwd=Path(__file__).resolve().parents[1])
    assert ret.returncode and name.encode() in ret.stderr
    assert b"not-a-secret" not in ret.stderr


def test_restricted_http_guard(monkeypatch):
    monkeypatch.setenv("REVIEW_ACTIVATION_MODE", "restricted")
    client = TestClient(main.app)
    try:
        assert client.get("/").status_code == 200
        for method, path in [
            ("GET", "auth/session"), ("GET", "systems"), ("GET", "settings"),
            ("GET", "upgrade/pending"), ("POST", "auth/goc"), ("POST", "auth/logout"),
            ("POST", "review-uploads"), ("POST", "settings/groups/review_ai/test"),
            ("PATCH", "settings/groups/review_ai"), ("DELETE", "review-uploads/1"),
        ]:
            response = client.request(method, "/api/" + path)
            assert response.status_code == 503
            assert response.json() == {"detail": {"code": "UPGRADE_RESTRICTED"}}
            assert response.headers["cache-control"] == "no-store"
    finally:
        client.close()


@pytest.mark.skipif(not os.getenv("POSTGRES_TEST_ADMIN_URL"), reason="requires an isolated PostgreSQL")
def test_pending_uses_read_only_transaction_and_distinguishes_quarantine():
    from scripts.manage_database import pending
    admin = create_engine(os.environ["POSTGRES_TEST_ADMIN_URL"], isolation_level="AUTOCOMMIT",
                          hide_parameters=True)
    name = "review_test_" + secrets.token_hex(12)
    with admin.connect() as conn:
        conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(admin.url.set(database=name), hide_parameters=True)
    try:
        upgrade_schema(engine)
        assert not any(pending(engine).values())
        with Session(engine) as db:
            system = System(system_key="x", system_name="x", normalized_name="x", domain="B")
            db.add(system)
            db.flush()
            run = ReviewRun(system_id=system.id, run_no=1, domain_run_no=1, review_type="full",
                            status="passed", result_message="ok", domain="B", review_domain="B",
                            system_name="x", merged_report_json="{}", raw_report_json="{}",
                            ai_quarantined=True)
            db.add(run)
            db.flush()
            db.add(ReviewMilestoneSummary(review_run_id=run.id, source_report_hash="0"*64,
                status="generating", summary_text="historical", notification_requested=True,
                lease_expires_at=datetime.utcnow()-timedelta(minutes=5)))
            db.commit()
            counts = pending(engine)
            assert counts["quarantined_runs"] == counts["expired_leases"] == 1
            assert counts["notifications"] == counts["milestones"] == 1
            assert counts["blocking"] == 0
            run.ai_quarantined = False
            db.commit()
            assert pending(engine)["blocking"] > 0
            assert db.scalar(select(ReviewMilestoneSummary.summary_text)) == "historical"
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.exec_driver_sql(f'DROP DATABASE "{name}"')
        admin.dispose()
