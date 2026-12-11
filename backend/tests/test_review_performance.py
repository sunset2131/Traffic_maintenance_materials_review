import asyncio
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch

import httpx
from docx import Document
from fastapi import FastAPI, File, UploadFile
from openpyxl import Workbook
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import Base, ReviewRun, ReviewTask, System
from pipeline.doc_parser import parse_file, parse_file_bundle
from services.milestone_timeline_service import list_milestone_feed, list_milestones
from services.process_control import InstanceLock, OwnedProcess, start_process_runtime
from services.request_runtime import RequestRuntimeMiddleware, run_heavy
import services.request_runtime as runtime
import main


class ReviewPerformanceTest(unittest.TestCase):
    def setUp(self):
        start_process_runtime()

    def test_owned_worker_parses_and_timeout_reaps_process(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.txt"
            output = Path(directory) / "output.json"
            source.write_text("主机 IP: 192.168.1.2", encoding="utf-8")
            with OwnedProcess("parse", [str(source), source.name, str(output)]) as worker:
                self.assertEqual(worker.wait(30), 0)
            self.assertIn("192.168.1.2", json.loads(output.read_text(encoding="utf-8"))["doc"]["content"])
            with self.assertRaises(subprocess.TimeoutExpired):
                with OwnedProcess("parse", [str(source), source.name, str(output)]) as worker:
                    worker.wait(0.00001)
            self.assertIsNotNone(worker.poll())

    def test_mutex_recovers_after_owner_process_exits(self):
        purpose = "test-" + uuid.uuid4().hex
        source = "import sys,time; from services.process_control import InstanceLock; lock=InstanceLock(sys.argv[1]); print(lock.acquire(),flush=True); time.sleep(30)"
        process = subprocess.Popen([sys.executable, "-c", source, purpose], cwd=Path(__file__).resolve().parents[1], stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        try:
            self.assertEqual(process.stdout.readline().strip(), "True")
            lock = InstanceLock(purpose)
            self.assertFalse(lock.acquire())
            lock.close()
            process.kill()
            process.wait(10)
            self.assertTrue(lock.acquire())
            duplicate = InstanceLock(purpose)
            self.assertFalse(duplicate.acquire())
            duplicate.close()
            lock.close()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(10)
            process.stdout.close()

    def test_chunked_oversize_returns_413_and_frees_upload_slot(self):
        app = FastAPI()
        app.add_middleware(RequestRuntimeMiddleware)

        @app.post("/upload")
        async def upload(file: UploadFile = File(...)):
            return {"size": len(await file.read())}

        async def exercise():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                async def chunks():
                    yield b'--boundary\r\nContent-Disposition: form-data; name="file"; filename="file.zip"\r\nContent-Type: application/zip\r\n\r\n'
                    yield b"a" * (1024 * 1024 + 100)
                    yield b"\r\n--boundary--\r\n"
                with patch.object(runtime, "REVIEW_MAX_UPLOAD_BYTES", 10):
                    response = await client.post("/upload", headers={"Content-Type": "multipart/form-data; boundary=boundary"}, content=chunks())
                    self.assertEqual(response.status_code, 413)
                    self.assertEqual(response.json()["detail"]["code"], "REVIEW_UPLOAD_TOO_LARGE")
                    response = await client.post("/upload", files={"file": ("ok.zip", b"ok")})
                    self.assertEqual(response.status_code, 200)
        asyncio.run(exercise())

    def test_upload_admission_precedes_receive_and_disconnect_releases(self):
        async def exercise():
            entered = asyncio.Event()
            release = asyncio.Event()
            calls = 0

            async def application(scope, receive, send):
                nonlocal calls
                calls += 1
                entered.set()
                await release.wait()
                from starlette.formparsers import MultiPartException
                try:
                    await receive()
                except MultiPartException:
                    pass
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"ok"})

            middleware = RequestRuntimeMiddleware(application)
            scope = {"type": "http", "method": "POST", "path": "/upload", "headers": [(b"content-type", b"multipart/form-data")]}
            messages = []

            async def receive():
                return {"type": "http.disconnect"}

            async def send(message):
                messages.append(message)

            first = asyncio.create_task(middleware(scope, receive, send))
            await entered.wait()
            rejected = []

            async def rejected_send(message):
                rejected.append(message)

            async def forbidden_receive():
                raise AssertionError("rejected upload must not consume multipart body")

            await middleware(scope, forbidden_receive, rejected_send)
            self.assertEqual(rejected[0]["status"], 429)
            self.assertEqual(calls, 1)
            release.set()
            await first
            await middleware(scope, receive, send)
            self.assertEqual(calls, 2)

        with patch.object(runtime, "API_UPLOAD_CONCURRENCY", 1):
            asyncio.run(exercise())

    def test_busy_heavy_pool_does_not_block_queries(self):
        app = FastAPI()
        started = threading.Event()
        release = threading.Event()

        def heavy():
            started.set()
            release.wait(10)
            return {"status": "done"}

        @app.get("/heavy")
        async def heavy_route():
            return await run_heavy(heavy)

        @app.get("/query")
        def query():
            return {"status": "ok"}

        async def exercise():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                requests = [asyncio.create_task(client.get("/heavy")) for position in range(runtime.API_HEAVY_CONCURRENCY)]
                try:
                    while not started.is_set():
                        await asyncio.sleep(0.01)
                    await asyncio.sleep(0.05)
                    rejected = await client.get("/heavy")
                    self.assertEqual(rejected.status_code, 429)
                    started_at = time.monotonic()
                    responses = await asyncio.gather(*[client.get("/query") for position in range(10)])
                    self.assertTrue(all(response.status_code == 200 for response in responses))
                    self.assertLess(time.monotonic() - started_at, 2)
                finally:
                    release.set()
                    await asyncio.gather(*requests)
        asyncio.run(exercise())

    def test_real_report_routes_keep_serialization_off_loop_and_busy_pool_releases(self):
        from contextlib import nullcontext
        from fastapi.responses import JSONResponse
        from services.authentication import Session
        started = threading.Event()
        release = threading.Event()
        threads = []
        large_report = {"report": {"fields": [{"value": "material" * 40} for _ in range(16000)]}}

        def encode(payload, **kwargs):
            if payload in ({"system_id": 1}, {"items": []}):
                self.assertNotEqual(threading.current_thread().name, "MainThread")
                return JSONResponse(payload, **kwargs)
            threads.append(threading.current_thread().name)
            started.set()
            release.wait(10)
            return JSONResponse(payload, **kwargs)

        paths = ("/api/review-runs/1", "/api/review-runs/1/raw", "/api/milestones?limit=1", "/api/systems/1/milestones?limit=1")

        async def exercise():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="https://test",
                                         cookies={"review_session": "fixture"}) as client:
                pending = [asyncio.create_task(client.get(paths[position % len(paths)])) for position in range(runtime.API_HEAVY_CONCURRENCY)]
                try:
                    deadline = time.monotonic() + 3
                    while not started.is_set() and time.monotonic() < deadline:
                        await asyncio.sleep(0.005)
                    self.assertTrue(started.is_set())
                    rejected = await client.get(paths[0])
                    self.assertEqual(rejected.status_code, 429)
                    started_at = time.monotonic()
                    with patch.object(main, "list_systems", return_value={"items": []}):
                        queries = await asyncio.gather(*[client.get("/api/systems") for _ in range(10)])
                    self.assertTrue(all(response.status_code == 200 for response in queries))
                    with patch.object(main, "get_system_review_summary", return_value={"system_id": 1}):
                        summary = await client.get("/api/systems/1/review-summary")
                    self.assertEqual(summary.status_code, 200)
                    self.assertLess(time.monotonic() - started_at, 1)
                finally:
                    release.set()
                    responses = await asyncio.gather(*pending)
                self.assertTrue(all(response.status_code == 200 for response in responses))
                for path in paths:
                    self.assertEqual((await client.get(path)).status_code, 200)

        with patch.object(main, "SessionLocal", return_value=nullcontext(None)), \
             patch("auth_router.auth.read_session", return_value=Session("fixture", False)), \
             patch.object(main, "get_review_run_detail", return_value=large_report), \
             patch.object(main, "get_review_run_raw", return_value=large_report), \
             patch.object(main, "list_milestones", return_value={"items": [], "total": 0}), \
             patch.object(main, "JSONResponse", side_effect=encode):
            asyncio.run(exercise())
        self.assertTrue(threads)
        self.assertTrue(all(name.startswith("api-heavy") for name in threads))

    def test_short_heavy_wait_is_bounded_cancellable_and_uses_released_slot(self):
        async def exercise():
            with patch.object(runtime, "_heavy_slots", threading.BoundedSemaphore(1)), \
                 patch.object(runtime, "_heavy_waiters", threading.BoundedSemaphore(1)):
                self.assertTrue(await runtime._acquire_heavy_slot(0))
                waiting = asyncio.create_task(runtime._acquire_heavy_slot(1))
                await asyncio.sleep(0.02)
                started = time.monotonic()
                self.assertFalse(await runtime._acquire_heavy_slot(1))
                self.assertLess(time.monotonic() - started, 0.1)
                waiting.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await waiting
                waiting = asyncio.create_task(runtime._acquire_heavy_slot(1))
                await asyncio.sleep(0.02)
                runtime._heavy_slots.release()
                self.assertTrue(await waiting)
                self.assertFalse(await runtime._acquire_heavy_slot(0.02))
                runtime._heavy_slots.release()
                self.assertEqual(await runtime.run_heavy(lambda: "done", wait_timeout=1), "done")
                self.assertTrue(runtime._heavy_waiters.acquire(blocking=False))
                runtime._heavy_waiters.release()
        asyncio.run(exercise())

    def test_bundle_preserves_docx_and_xlsx_flat_text(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "material.docx"
            document = Document()
            document.add_heading("主机说明", 1)
            document.add_paragraph("更新日期：2026-10-12")
            table = document.add_table(rows=3, cols=3)
            table.cell(0, 0).text = "主机名称"
            table.cell(0, 1).text = "IP地址"
            table.cell(0, 2).text = "端口"
            table.cell(1, 0).merge(table.cell(2, 0)).text = "server1"
            table.cell(1, 1).text = "192.168.1.2"
            document.sections[0].header.paragraphs[0].text = "交维页眉"
            document.save(path)
            bundle = parse_file_bundle(str(path), path.name)
            self.assertEqual(bundle["doc"]["content"], parse_file(str(path))["content"])
            self.assertTrue(any(block.get("source_location", {}).get("part") == "header" for block in bundle["blocks"]))
            path = Path(directory) / "material.xlsx"
            workbook = Workbook()
            workbook.active.append(["主机名称", "IP地址"])
            workbook.active.append(["server1", "192.168.1.2"])
            sheet = workbook.create_sheet("中间件")
            sheet.append(["程序名称", "端口"])
            sheet.append(["nginx", 80])
            workbook.save(path)
            bundle = parse_file_bundle(str(path), path.name)
            self.assertEqual(bundle["doc"]["content"], parse_file(str(path))["content"])

    def test_timeline_only_loads_paginated_run_facts(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = create_engine(f"sqlite:///{Path(directory).as_posix()}/test.db")
            Base.metadata.create_all(engine)
            factory = sessionmaker(engine)
            with factory() as db:
                system = System(system_key="test", system_name="test", normalized_name="test", domain="S")
                db.add(system)
                db.flush()
                for number in range(30):
                    db.add(ReviewRun(system_id=system.id, run_no=number + 1, review_type="full", status="failed", result_message="failed", domain="S", system_name="test", merged_report_json=json.dumps({"check_results": []}), raw_report_json="{}", summary_cache_json="{}"))
                db.commit()
            statements = []

            @event.listens_for(engine, "after_cursor_execute")
            def collect(connection, cursor, statement, parameters, context, executemany):
                statements.append(statement)

            with factory() as db:
                result = list_milestones(db, limit=2, offset=10)
                self.assertEqual(result["total"], 30)
                self.assertEqual(len(result["items"]), 2)
                loaded_runs = [instance for instance in db.identity_map.values() if isinstance(instance, ReviewRun)]
                self.assertLessEqual(len(loaded_runs), 2)
            fact_queries = [statement for statement in statements if "review_runs.merged_report_json" in statement and "SELECT" in statement]
            self.assertEqual(len(fact_queries), 1)
            statements.clear()
            with factory() as db:
                self.assertEqual(len(list_milestone_feed(db, limit=2)["items"]), 2)
            self.assertFalse(any("review_runs.merged_report_json" in statement for statement in statements))
            engine.dispose()

    def test_interrupted_multipart_closes_spooled_file(self):
        import starlette.formparsers as formparsers
        files = []
        original = formparsers.SpooledTemporaryFile

        def spool(*arguments, **keywords):
            result = original(*arguments, **keywords)
            files.append(result)
            return result

        app = FastAPI()
        app.add_middleware(RequestRuntimeMiddleware)

        @app.post("/upload")
        async def upload(file: UploadFile = File(...)):
            return {"size": len(await file.read())}

        async def exercise():
            received = False
            messages = []

            async def receive():
                nonlocal received
                if received:
                    return {"type": "http.disconnect"}
                received = True
                return {"type": "http.request", "more_body": True, "body": b'--boundary\r\nContent-Disposition: form-data; name="file"; filename="file.zip"\r\n\r\npartial'}

            async def send(message):
                messages.append(message)

            await app({"type": "http", "method": "POST", "path": "/upload", "query_string": b"", "headers": [(b"content-type", b"multipart/form-data; boundary=boundary")], "scheme": "http", "server": ("test", 80), "client": ("test", 80), "root_path": "", "http_version": "1.1"}, receive, send)
            self.assertEqual(messages[0]["status"], 400)
            self.assertEqual(len(files), 1)
            self.assertTrue(files[0].closed)

        with patch.object(formparsers, "SpooledTemporaryFile", side_effect=spool):
            asyncio.run(exercise())

    def test_model_format_fallback_consumes_physical_request_budget(self):
        from pipeline import ai_client
        from tests.test_ai_client import _FakeClient, _FakeBadRequestError

        client = _FakeClient(lambda kwargs: (_ for _ in ()).throw(_FakeBadRequestError("response_format unsupported")))
        ai_client.reset_runtime_state()
        try:
            with patch.object(ai_client, "get_client", return_value=client):
                budget = [1]
                with self.assertRaisesRegex(RuntimeError, "预算"):
                    ai_client.create_chat_completion(messages=[], json_object=True, request_budget=budget)
                self.assertEqual(len(client.calls), 1)
                self.assertEqual(budget, [0])
        finally:
            ai_client.reset_runtime_state()

    def test_lazy_expansion_preserves_ai_categories(self):
        from pipeline.material_index import MaterialIndex
        index = MaterialIndex("/tmp", [], [{"path": "selected/a.txt", "content": "gateway", "categories": ["program"], "block_id": "1"}])
        index._pending_paths = [Path("/tmp/new.txt")]
        with patch("pipeline.material_index.parse_material_directory", return_value=([], [{"path": "new.txt", "content": "新材料", "block_id": "1"}])):
            index.expand()
        self.assertIn("program", index.blocks[0]["categories"])
        self.assertIn("program", index.files["selected/a.txt"]["categories"])

    def test_progress_migration_is_additive_and_idempotent(self):
        import importlib
        from sqlalchemy import inspect, text
        initializer = importlib.import_module("db.init_db")
        with tempfile.TemporaryDirectory() as directory:
            engine = create_engine(f"sqlite:///{Path(directory).as_posix()}/old.db")
            with engine.begin() as connection:
                connection.exec_driver_sql("CREATE TABLE review_tasks (id INTEGER PRIMARY KEY, status TEXT)")
                connection.exec_driver_sql("CREATE TABLE review_runs (id INTEGER PRIMARY KEY, merged_report_json TEXT)")
                connection.execute(text("INSERT INTO review_runs VALUES (1, :report)"), {"report": '{"summary":{"warning":2}}'})
                connection.exec_driver_sql("INSERT INTO review_tasks VALUES (1, 'succeeded')")
            with patch.object(initializer, "engine", engine):
                initializer._migrate_review_progress()
                initializer._migrate_review_progress()
            with engine.connect() as connection:
                self.assertEqual(json.loads(connection.exec_driver_sql("SELECT summary_cache_json FROM review_runs").scalar_one()), {"warning": 2})
                self.assertEqual(connection.exec_driver_sql("SELECT status FROM review_tasks").scalar_one(), "succeeded")
            self.assertIn("heartbeat_at", {column["name"] for column in inspect(engine).get_columns("review_tasks")})
            engine.dispose()

    def test_review_domain_migration_is_additive_and_idempotent(self):
        import importlib
        from sqlalchemy import inspect
        initializer = importlib.import_module("db.init_db")
        with tempfile.TemporaryDirectory() as directory:
            engine = create_engine(f"sqlite:///{Path(directory).as_posix()}/domains.db")
            with engine.begin() as connection:
                connection.exec_driver_sql("CREATE TABLE review_uploads (id TEXT PRIMARY KEY)")
                connection.exec_driver_sql("CREATE TABLE review_tasks (id INTEGER PRIMARY KEY)")
                connection.exec_driver_sql("CREATE TABLE systems (id INTEGER PRIMARY KEY, domain TEXT)")
                connection.exec_driver_sql("CREATE TABLE review_runs (id INTEGER PRIMARY KEY, domain TEXT)")
            with patch.object(initializer, "engine", engine):
                initializer._migrate_review_domains()
                initializer._migrate_review_domains()
            for table in ("review_uploads", "review_tasks"):
                columns = {column["name"] for column in inspect(engine).get_columns(table)}
                self.assertTrue({"requested_domain", "previous_domain"}.issubset(columns))
            engine.dispose()

    def test_model_wall_timeout_kills_worker_and_releases_slot(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import services.ai_execution as execution
        entered = threading.Event()
        release = threading.Event()

        class WaitingHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                entered.set()
                release.wait(10)
                self.send_response(200)
                self.end_headers()

            def log_message(self, format, *arguments):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), WaitingHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        environment = {"AI_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1", "AI_API_KEY": "isolated-test", "REVIEW_TASK_ID": "", "REVIEW_WORKSPACE_PARENT": ""}
        try:
            environment.pop("REVIEW_WORKSPACE_PARENT")
            with tempfile.TemporaryDirectory() as workspace:
                environment["REVIEW_WORKSPACE_PARENT"] = workspace
                with patch.dict(os.environ, environment), patch.object(execution, "AI_TOTAL_TIMEOUT", 3):
                    started = time.monotonic()
                    with self.assertRaises(TimeoutError):
                        execution.execute_model_request({"model": "isolated", "messages": [{"role": "user", "content": "test"}]}, purpose="timeout-test")
                    self.assertLess(time.monotonic() - started, 6)
                    self.assertTrue(entered.is_set())
                    slot = InstanceLock("ai-summary")
                    try:
                        self.assertTrue(slot.acquire())
                    finally:
                        slot.close()
                    self.assertEqual(list(Path(workspace).iterdir()), [])
        finally:
            release.set()
            server.shutdown()
            server.server_close()
            thread.join(5)


if __name__ == "__main__":
    unittest.main()
