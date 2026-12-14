"""Docker-only isolated PostgreSQL and HTTP contract checks, launched by check_aios_platform."""
import base64
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx


class Recorder(BaseHTTPRequestHandler):
    legacy = 0
    calls = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.server.server_port != 8000:
            Recorder.legacy += 1
            self.send_response(200)
            self.end_headers()
            return
        assert self.path == "/v1/chat/completions"
        assert self.headers["Authorization"] == "Bearer " + os.environ["AIOS_CLIENT_KEY"]
        assert 0 < int(self.headers["X-Timeout-Ms"]) <= 120000
        purpose = self.headers["X-AI-Purpose"]
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert payload["model"] == "aios" and payload["stream"] is False
        assert "retired-marker" not in str(payload)
        assert payload["messages"][-1]["role"] == "user"
        content = {
            "probe": '{"sum":42}',
            "classification": '{"blocks":[{"id":0,"categories":["program"],"concrete":true}]}',
            "extract": '{"name":{"found":false}}',
            "scoring": '{"reason":"ok","score_detail":{"compliance":30,"evidence_quality":15,"defect_risk":15},"missing_fields":[],"suggestions":[]}',
            "handover_prefill": '{"index":1}',
            "asset_summary": "模拟资产。\n\n运行环境。",
            "milestone_summary": "当前材料：模拟材料。\n\n已通过项：检查完成。\n\n未通过项：无。\n\n整改要求：无。",
        }[purpose]
        Recorder.calls.append(purpose)
        raw = json.dumps(dict(id="chatcmpl-" + secrets.token_hex(8), created=int(time.time()),
            object="chat.completion", model="aios", choices=[dict(index=0, finish_reason="stop",
            message=dict(role="assistant", content=content))])).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST


def exercise(stage):
    # Every import, including first configuration load, happens after the trap is live.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from db.models import System, ReviewRun, WorkbookExtraction
    from db.runtime_settings_models import groups
    from db.schema import upgrade_schema
    from db.session import engine, SessionLocal
    from services.runtime_settings.store import encrypt_value
    from services.runtime_settings.runtime import SettingsRuntime
    from services import workbook_extraction_service as assets, milestone_summary_service as milestones
    from services.handover_profile import _resolve_with_internal_ai
    from pipeline.ai_extractor import extract_fields
    from pipeline.ai_decision import make_decision, scoring_evidence
    from pipeline.material_index import MaterialIndex
    from services.aios_client import ModelRequestError
    import config
    import settings_router

    if stage == "restricted":
        from datetime import datetime, timedelta
        from scripts.manage_database import pending
        import main

        with SessionLocal.begin() as db:
            row = db.scalars(select(milestones.ReviewMilestoneSummary)).one()
            row.status = "generating"
            row.lease_expires_at = datetime.utcnow() - timedelta(minutes=2)
            row.notification_requested = True
            row.notification_dispatched = False
            previous = row.summary_text
            db.get(ReviewRun, row.review_run_id).ai_quarantined = True
        counts = pending(engine)
        assert counts["notifications"] == counts["expired_leases"] == counts["quarantined_runs"] == 1
        assert counts["blocking"] == 0 and previous
        with TestClient(main.app) as client:
            for delay in (0, 16, 16):
                time.sleep(delay)
                assert client.get("/api/health").json()["mode"] == "restricted"
                for path in ("auth/goc", "review-uploads", "settings/groups/review_ai/test"):
                    response = client.post("/api/" + path, json={})
                    assert response.status_code == 503 and response.json()["detail"]["code"] == "UPGRADE_RESTRICTED"
                assert not hasattr(main.app.state, "runtime_settings")
                assert pending(engine) == counts
                with SessionLocal() as db:
                    assert db.scalar(select(milestones.ReviewMilestoneSummary.summary_text)) == previous
        return

    target = os.environ["AI_BASE_URL"]
    if stage == "boot":
        upgrade_schema(engine)
        with SessionLocal.begin() as db:
            db.execute(groups.insert().values(key="review_ai", version=1,
                values_json={"AI_BASE_URL": target, "HANDOVER_PROFILE_AI_BASE_URL": target},
                secrets_json={"AI_API_KEY": encrypt_value("AI_API_KEY", "retired-marker",
                                                         os.environ["SETTINGS_ENCRYPTION_KEY"])}))
    runtime = SettingsRuntime(SessionLocal, config.ENV_FILE, os.environ)
    config.configure_settings_provider(runtime.live)
    app = FastAPI()
    app.state.runtime_settings = runtime
    app.include_router(settings_router.router, prefix="/api")
    headers = {"Origin": "http://10.10.0.10:8000"}
    with TestClient(app, base_url=headers["Origin"], client=("10.10.0.20", 50900)) as client:
        root = "/api/settings"
        before = client.get(root)
        assert before.status_code == 200 and target not in before.text and "retired-marker" not in before.text
        assert before.json()["aios"]["last_probe"]["status"] == "untested"
        changes = {key: {"action": "set", "value": value} for key, value in
                   (("AI_BASE_URL", target), ("AI_API_KEY", "retired-marker"))}
        assert client.patch(root+"/groups/review_ai", headers=headers, json={"changes":changes}).status_code == 422
        probe = root+"/groups/review_ai/test"
        assert client.post(probe, headers=headers, json={"mode":"draft","changes":changes}).status_code == 422
        with config.ENV_FILE.open("a") as f:
            f.write("\n# change\nAI_MODEL=retired-marker\n")
        runtime.refresh(force=True)
        assert not any(k.startswith(("AI_", "OPENAI_", "HANDOVER_PROFILE_AI_")) for k in runtime.live())
        if stage == "boot":
            return
        # Even a rejected draft consumes the per-client probe interval.
        time.sleep(2.1)
        expected = "failed" if stage == "offline" else "ok"
        assert client.post(probe, headers=headers, json={"mode":"saved"}).json()["status"] == expected

    doc = dict(file_name="test.txt", path="test.txt", content="sample", block_id="block")
    index = MaterialIndex("/tmp", [], [doc])
    if stage == "offline":
        try:
            index.classify_with_ai()
        except ModelRequestError as exc:
            assert exc.code == "AIOS_UNAVAILABLE"
            return
        raise AssertionError("missing adapter did not fail")
    index.classify_with_ai()
    assert index.classified_batches == 1 and "program" in index.blocks[0]["categories"]
    rule = dict(name="example", required_fields=["name"])
    result = extract_fields(rule, [doc])
    assert not result["name"]["found"]
    make_decision(rule, result, ["name"], scoring_evidence([doc]))
    choices = [{"value":"一级"}, {"value":"三级"}]
    assert _resolve_with_internal_ai(choices, "system_level") == choices[1]
    with SessionLocal.begin() as db:
        s = System(system_key="x", system_name="x", normalized_name="x", domain="B")
        db.add(s)
        db.flush()
        run = ReviewRun(system_id=s.id, run_no=1, domain_run_no=1, review_type="full", status="passed",
            result_message="ok", domain="B", review_domain="B", system_name="x",
            merged_report_json="{}", raw_report_json="{}")
        db.add(run)
        db.flush()
        milestones.ensure_milestone_summary(db, run)
        db.add(WorkbookExtraction(system_id=s.id, review_run_id=run.id, workbook_type="assets",
            status="ready", summary_status="pending", summary_input_json="[]",
            summary_input_hash=hashlib.sha256(b"[]").hexdigest()))
    milestones.process_milestone_summary(SessionLocal, milestones.claim_next_summary(SessionLocal))
    assets.process_summary(SessionLocal, assets.claim_summary(SessionLocal))
    with SessionLocal() as db:
        assert db.scalar(select(milestones.ReviewMilestoneSummary.status)) == "ready"
        assert db.scalar(select(WorkbookExtraction.summary_status)) == "ready"


def run():
    assert socket.gethostbyname("aios-adapter") == "127.0.0.1"
    with tempfile.TemporaryDirectory() as folder, ThreadingHTTPServer(("127.0.0.1",0),Recorder) as trap:
        threading.Thread(target=trap.serve_forever, daemon=True).start()
        target = "http://127.0.0.1:" + str(trap.server_port)
        assert httpx.post(target, trust_env=False).status_code == 200 and Recorder.legacy == 1
        Recorder.legacy = 0
        path = Path(folder)/".env"
        path.write_text(f"AI_BASE_URL={target}\nAI_API_KEY=retired-marker\n")
        os.environ.update(AI_BASE_URL=target, AI_API_KEY="retired-marker", OPENAI_BASE_URL=target,
            HANDOVER_PROFILE_AI_BASE_URL=target, HANDOVER_PROFILE_AI_API_KEY="retired-marker",
            PLATFORM_ENV_FILE=str(path), HTTP_PROXY=target, HTTPS_PROXY=target, AIOS_HANDOVER_ENABLED="true",
            SETTINGS_ENCRYPTION_KEY=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())

        def step(stage):
            proc = subprocess.run([sys.executable, "-B", __file__, stage],
                                  env=dict(os.environ, REVIEW_ACTIVATION_MODE="restricted" if stage == "restricted" else "active"),
                                  capture_output=True, text=True, timeout=85)
            if proc.returncode:
                import re
                lines = re.findall(r'line (\d+)', proc.stderr)
                raise RuntimeError(f"{stage} verification failed at lines {lines}, calls={Recorder.calls}")
            assert Recorder.legacy == 0 and "retired-marker" not in proc.stdout + proc.stderr

        with ThreadingHTTPServer(("127.0.0.1",8000),Recorder) as peer:
            threading.Thread(target=peer.serve_forever, daemon=True).start()
            step("boot")
            assert not Recorder.calls
            step("restart")
            step("restricted")
            assert Recorder.calls == ["probe","classification","extract","scoring","handover_prefill",
                                      "milestone_summary","asset_summary"]
            peer.shutdown()
        step("offline")
        trap.shutdown()
        print("PASS seven business entries, old environment/file/cipher/draft, restart, restricted inventory and outage")


if __name__ == "__main__":
    if not __debug__ or os.environ.get("ISOLATED_ENTRY_TEST") != "1":
        raise SystemExit(2)
    if len(sys.argv) == 1:
        run()
    else:
        exercise(sys.argv[1])
