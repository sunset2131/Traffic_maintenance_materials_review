"""Linux-only, synthetic, no published ports. Use the phase 7 TLS peer and sealed adapter."""
import os
from pathlib import Path
import runpy
import secrets
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT.parent / "11-aios-adapter"
IMAGE = "goc-platform-tests:local"

EXERCISE = """
import os, time, httpx, threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Sink(BaseHTTPRequestHandler):
    hits = 0
    def do_POST(self):
        Sink.hits += 1
        self.send_response(200)
        self.end_headers()
    def log_message(self, *args):
        pass

def invoke(purpose):
    return create_chat_completion(messages=[dict(role='user',content='mock-material-A')],
                                  purpose=purpose).choices[0].message.content

with ThreadingHTTPServer(('127.0.0.1',0), Sink) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url = 'http://127.0.0.1:' + str(server.server_port)
    httpx.post(url, trust_env=False)
    assert Sink.hits == 1
    Sink.hits = 0
    os.environ.update(AI_API_KEY='unused', AI_BASE_URL=url, HANDOVER_PROFILE_AI_BASE_URL=url,
                      HTTP_PROXY=url, HTTPS_PROXY=url)
    from pipeline.ai_client import create_chat_completion, ModelRequestError
    from services.aios_client import PURPOSES
    if os.getenv("BROKEN"):
        try:
            invoke("scoring")
        except ModelRequestError as exc:
            assert exc.code == 'AIOS_UNAVAILABLE'
        else:
            raise AssertionError
    else:
        with ThreadPoolExecutor(4) as pool:
            assert list(pool.map(invoke, sorted(PURPOSES))) == ['结果-A']*7
    assert Sink.hits == 0
    server.shutdown()
print('PASS')
"""

QUEUES = """
import hashlib
import os
from datetime import datetime, timedelta
from services.aios_client import ModelRequestError
from unittest.mock import patch
from db.models import Base, System, ReviewRun, WorkbookExtraction, ReviewMilestoneSummary
from db.session import SessionLocal, engine
from services import workbook_extraction_service as assets, milestone_summary_service as milestones
from services.summary_lease import recover_abandoned
from services.milestone_summary_manager import MilestoneSummaryManager
from pipeline.ai_client import create_chat_completion
from sqlalchemy import select

def synthetic(**kwargs):
    try:
        return create_chat_completion(purpose=kwargs["purpose"],
                                      messages=[dict(role="user",content="mock-material-B")])
    except ModelRequestError as exc:
        if phase.startswith("crash-") and exc.code == "AIOS_UNAVAILABLE":
            # Stop this disposable consumer before any exception handler can save the failure.
            print("CRASH", flush=True)
            os._exit(0)
        raise

phase = os.environ["CHECK_PHASE"]
if phase == "first":
    Base.metadata.create_all(engine, tables=[m.__table__ for m in
        (System, ReviewRun, ReviewMilestoneSummary, WorkbookExtraction)])
    with SessionLocal.begin() as db:
        system = System(system_key="mock",system_name="mock",normalized_name="mock",domain="B")
        db.add(system)
        db.flush()
        run = ReviewRun(system_id=system.id, run_no=1, domain_run_no=1, review_type="full", status="passed",
                        result_message="ok",domain="B",review_domain="B",system_name="mock",
                        merged_report_json="{}",raw_report_json="{}")
        db.add(run)
        db.flush()
        milestones.ensure_milestone_summary(db,run)
        db.add(WorkbookExtraction(system_id=system.id, review_run_id=run.id, workbook_type="assets",
            status="ready",summary_status="pending",summary_input_json="[]",
            summary_input_hash=hashlib.sha256(b"[]").hexdigest()))
elif phase.startswith("crash-"):
    with SessionLocal() as db:
        if phase == "crash-milestone":
            milestones.retry_milestone_summary(db,1)
        else:
            assets.enqueue_summary_retry(db,1,1)
else:
    if phase == "expired":
        with SessionLocal.begin() as db:
            past = datetime.utcnow() - timedelta(days=1)
            m, a = db.scalar(select(ReviewMilestoneSummary)), db.scalar(select(WorkbookExtraction))
            assert m.status == a.summary_status == "generating"
            assert m.ai_claim_id and a.ai_claim_id
            m.lease_expires_at = m.next_attempt_at = past
            a.summary_lease_expires_at = a.summary_next_attempt_at = past
    recover_abandoned(SessionLocal)
    manager = MilestoneSummaryManager(SessionLocal)
    manager._recover_expired_claims()
    manager._upgrade_legacy_batch()
    manager._backfill_batch()
    assets.upgrade_legacy_summaries(SessionLocal)
    assert not milestones.claim_next_summary(SessionLocal)
    assert not assets.claim_summary(SessionLocal)
    if phase == "retry":
        with SessionLocal() as db:
            milestones.retry_milestone_summary(db,1)
            assets.enqueue_summary_retry(db,1,1)

if phase not in {"restart", "expired"}:
    with patch.object(milestones, "create_chat_completion", synthetic), patch("pipeline.ai_client.create_chat_completion", synthetic):
        if phase != "crash-assets":
            milestones.process_milestone_summary(SessionLocal,milestones.claim_next_summary(SessionLocal))
        if phase != "crash-milestone":
            assets.process_summary(SessionLocal,assets.claim_summary(SessionLocal))
        assert not phase.startswith("crash-")
with SessionLocal() as db:
    assert db.scalar(select(ReviewMilestoneSummary.status)) == "failed"
    assert db.scalar(select(WorkbookExtraction.summary_status)) == "failed"
    if phase == "expired":
        assert db.scalar(select(ReviewMilestoneSummary.error_code)) == "MILESTONE_WORKER_INTERRUPTED"
        assert db.scalar(select(WorkbookExtraction.summary_error_code)) == "ASSET_SUMMARY_INTERRUPTED"
print("PASS")
"""

CONTROL = """
import os, ssl, httpx
with httpx.Client(verify=ssl.create_default_context(cafile='/ca.crt'),trust_env=False) as client:
    data=client.post('https://mock-aios:8443/control',headers={'X-Control-Key':os.environ['TEST_CONTROL']},
                     json={'mode':os.environ['MODE']}).json()
    print(data['exchange'],data['conversations'],data['chat'],data['consumed'],data['invalid'])
"""


def check(folder):
    harness = runpy.run_path(str(ADAPTER / "tests/run_mock.py"))
    harness["certificates"](folder)
    empty = folder/"empty"
    empty.touch()
    override = folder/"override.yaml"
    override.write_text("services:\n  adapter:\n    networks:\n      isolated:\n        aliases: [aios-adapter]\n")
    project = "aios-platform-" + secrets.token_hex(5)
    env = {**os.environ, "TEST_CLIENT":secrets.token_hex(32), "TEST_SDK":secrets.token_hex(32),
           "TEST_CONTROL":secrets.token_hex(32), "TEST_PKI":str(folder),
           "TEST_ORIGIN":"https://mock-aios:8443", "TEST_LIMIT":"2"}
    env.pop("COMPOSE_PROFILES",None)

    def run(*args, extra=None):
        result = subprocess.run(["docker", *args], cwd=ADAPTER, env={**env, **(extra or {})},
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        if result.returncode:
            import re
            raise RuntimeError(f"docker {args[0]} failed, lines " + str(re.findall(r'line (\d+)',result.stderr)))
        return result.stdout.strip()

    def compose(*args):
        return run("compose","--env-file",str(empty),"-p",project,"-f","compose.mock.yaml",
                   "-f",str(override), *args)

    def control(mode):
        return run("run","--rm","--pull","never","--network",project+"_isolated",
                   "-v",str(folder/"ca.crt")+":/ca.crt:ro","-e","TEST_CONTROL","-e","MODE",
                   "aios-adapter:1.0.0","python","-c",CONTROL,extra={"MODE":mode})

    # Only tracked source and explicitly included new code, no checkout secrets.
    source = folder/"backend"
    for base in ("pipeline", "services", "db", "migrations", "utils", "scripts"):
        for path in (ROOT/"backend"/base).rglob("*"):
            if path.suffix not in (".py", ".sql"):
                continue
            dest = source/path.relative_to(ROOT/"backend")
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(path.read_bytes())
    for path in (ROOT/"backend").glob("*.py"):
        (source/path.name).write_bytes(path.read_bytes())
    (source/"rules.json").write_bytes((ROOT/"backend/rules.json").read_bytes())
    (source/"check_entries.py").write_bytes((ROOT/"deploy/check_aios_entrypoints.py").read_bytes())

    def invoke(limit, broken=""):
        result = run("run","--rm","--pull","never","--network",project+"_isolated",
                     "-v",str(source)+":/app/backend:ro","-e","AIOS_CLIENT_KEY","-e","AIOS_MAX_CONCURRENCY",
                     "-e","DATABASE_URL=postgresql+psycopg://localhost/unused","-e","BROKEN",IMAGE,"python","-B","-c", EXERCISE,
                     extra={"AIOS_CLIENT_KEY":env["TEST_CLIENT"], "AIOS_MAX_CONCURRENCY":str(limit), "BROKEN":broken})
        assert result.endswith("PASS")

    try:
        compose("up","--build","-d","--wait","--wait-timeout","45","mock-aios","adapter")
        assert control("normal") == "0 0 0 0 0"
        for limit in (1,2):
            invoke(limit)
            n = 7*limit
            assert control("normal") == f"1 {n} {n} {n} 0"
            print("PASS seven purposes, global limit",limit,flush=True)
        control("broken")
        invoke(1,"yes")
        assert control("normal") == "1 15 15 15 0"
        # Carry only synthetic queue rows across independent backend processes.
        party = project+"-db"
        pg = secrets.token_hex(24)
        run("run","-d","--pull","never","--name",party,"--network",project+"_isolated",
            "--tmpfs","/var/lib/postgresql/data","-e","POSTGRES_PASSWORD","postgres:15.9",
            extra={"POSTGRES_PASSWORD":pg})
        try:
            run("exec",party,"sh","-c","until pg_isready -h 127.0.0.1 -U postgres; do sleep 0.3; done")
            run("exec",party,"createdb","-U","postgres","entry_test")
            out = run("run","--rm","--pull","never","--network",project+"_isolated",
                      "--add-host","aios-adapter:127.0.0.1","-v",str(source)+":/app/backend:ro",
                      "-e","AIOS_CLIENT_KEY","-e","DATABASE_URL","-e","ISOLATED_ENTRY_TEST=1",
                      IMAGE,"python","-B","check_entries.py",
                      extra={"AIOS_CLIENT_KEY":env["TEST_CLIENT"],
                             "DATABASE_URL":f"postgresql+psycopg://postgres:{pg}@{party}/entry_test"})
            assert out.startswith("PASS seven business entries")
            print(out,flush=True)
            control("broken")
            for phase, count in (("first",17),("restart",17),("retry",19),
                                 ("crash-milestone",20),("crash-assets",21),("expired",21)):
                out = run("run","--rm","--pull","never","--network",project+"_isolated",
                          "-v",str(source)+":/app/backend:ro","-e","AIOS_CLIENT_KEY","-e","DATABASE_URL",
                          "-e","CHECK_PHASE",IMAGE,"python","-B","-c",QUEUES,
                          extra={"AIOS_CLIENT_KEY":env["TEST_CLIENT"], "CHECK_PHASE":phase,
                                 "DATABASE_URL":f"postgresql+psycopg://postgres:{pg}@{party}/postgres"})
                assert out.endswith("CRASH" if phase.startswith("crash-") else "PASS")
                assert control("broken") == f"1 {count} {count} {count} 0"
                print("PASS both summary queues",phase,count,flush=True)
        finally:
            run("rm","-f",party)
        logs = compose("logs","--no-color","adapter")
        assert all(secret not in logs for secret in (env["TEST_CLIENT"],env["TEST_SDK"],"mock-material-"))
        print("PASS broken stream and consumer exits without replay, 21 chats including explicit retries, zero legacy hits")
    finally:
        compose("down","--volumes","--rmi","local","--remove-orphans","--timeout","3")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(2)
    with tempfile.TemporaryDirectory() as temporary:
        check(Path(temporary))
