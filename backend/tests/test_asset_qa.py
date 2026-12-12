"""Asset facts and question queues use temporary databases and model stubs only."""
import tempfile
import time
import unittest
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import AssetConversation, AssetIndex, AssetQuestion, Base, ReviewRun, System, WorkbookExtraction
from services.asset_common import decode, encode, scrub
from services.asset_index import build_assets, ensure_indexes, publish_documents
from services.asset_search import search_assets
from services.asset_answer import answer_question
from services import asset_qa_service as service
from services.asset_runtime import AssetRuntime
import asset_router


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch("services.asset_qa_ai.configured", return_value=False).start()
        self.directory = tempfile.TemporaryDirectory()
        self.engine = create_engine("sqlite:///" + (Path(self.directory.name) / "test.db").as_posix(), connect_args={"check_same_thread": False})

        @event.listens_for(self.engine, "connect")
        def foreign_keys(connection, record):
            connection.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        self.directory.cleanup()

    def seed(self, name="甲系统", domain="B", address="10.252.10.11", port=80, system_id=None, number=1, review_type="full", status="ready", source_id=None, command="systemctl start nginx"):
        with self.Session() as db:
            system = db.get(System, system_id) if system_id else System(system_key=uuid4().hex, system_name=name, normalized_name=name, domain=domain, review_domain=domain)
            if not system_id:
                db.add(system)
                db.flush()
            run = ReviewRun(system_id=system.id, run_no=number, domain_run_no=number, review_type=review_type, status="failed", result_message="测试", domain=domain, review_domain=domain, system_name=name, merged_report_json="{}", raw_report_json="{}")
            db.add(run)
            db.flush()
            sheets = [{"name": "云主机清单", "headers": ["名称", "业务网IPV4", "CPU", "内存"], "rows": [{"row_number": 2, "values": ["host-a", address, "8核", "16GB"]}]}, {"name": "中间件清单", "headers": ["中间件名称", "服务器", "端口", "启动命令", "日志路径", "密码"], "rows": [{"row_number": 2, "values": ["Nginx", "host-a", port, command, "/var/log/nginx", "never-return-this"]}]}]
            db.add(WorkbookExtraction(system_id=system.id, review_run_id=run.id, workbook_type="assets", status=status, source_run_id=source_id or run.id, source_file="8.1 系统资产表.xlsx", sheets_json=encode(sheets), changes_json="{}"))
            db.flush()
            ensure_indexes(db, run_ids=[run.id])
            db.flush()
            index = db.scalar(select(AssetIndex).where(AssetIndex.run_id == run.id))
            build_assets(db, index)
            index.status, index.documents_status = "ready", "ready"
            db.commit()
            return system.id, run.id, index.id

    def answer(self, question, scope=None, context=None):
        return answer_question(self.Session, {"question": question, "scope": scope or {}}, context or {}, time.monotonic() + 30, lambda: False)

    def conversation(self):
        with self.Session() as db:
            return service.create_conversation(db, {})

    def submit(self, conversation, payload):
        with self.Session() as db:
            return service.submit_question(db, conversation["conversation_id"], conversation["access_token"], payload)

    def test_ip_associates_hostname_middleware_without_ai(self):
        self.seed()
        with patch("services.asset_qa_ai.request_json", side_effect=AssertionError("AI must not run")):
            result, context, status = self.answer("10.252.10.11有什么中间件？")
        self.assertEqual(status, "succeeded")
        self.assertEqual(result["tables"][0]["rows"][0]["端口"], 80)
        self.assertNotIn("never-return-this", encode(result))
        with self.Session() as db:
            self.assertEqual(search_assets(db, "10.252.10.11")["total"], 2)
            self.assertEqual(search_assets(db, "10.252.10.1")["total"], 0)

    def test_followup_reads_exact_command_and_path(self):
        system, run, index = self.seed()
        result, context, status = self.answer("Nginx启动命令是什么，日志在哪里？", context={"ip": "10.252.10.11", "system_id": system})
        self.assertIn("systemctl start nginx", result["answer"])
        self.assertIn("/var/log/nginx", result["answer"])
        self.assertFalse(result["missing_fields"])

    def test_multi_system_first_answer_grouped_then_clarify(self):
        self.seed()
        self.seed(name="乙系统")
        first, context, status = self.answer("10.252.10.11有什么中间件？")
        self.assertEqual(status, "succeeded")
        self.assertEqual(len(first["tables"][0]["rows"]), 2)
        result, context, status = self.answer("Nginx启动命令是什么？", context=context)
        self.assertEqual(status, "needs_clarification")
        self.assertEqual(len(result["ambiguities"]), 2)

    def test_cross_domain_conflict_not_overwritten(self):
        system, run, index = self.seed()
        self.seed(system_id=system, domain="S", port=8080, number=2)
        result, context, status = self.answer("10.252.10.11有什么中间件？")
        self.assertEqual(len(result["tables"][0]["rows"]), 2)
        self.assertTrue(result["conflicts"])

    def test_new_full_missing_does_not_use_old_and_history_explicit(self):
        system, old_run, index = self.seed()
        self.seed(system_id=system, number=2, status="inherited", source_id=old_run)
        result, context, status = self.answer("10.252.10.11有什么中间件？")
        self.assertFalse(result["tables"])
        historical, context, status = self.answer("10.252.10.11有什么中间件？", scope={"system_id": system, "run_ids": [old_run]})
        self.assertTrue(historical["tables"])

    def test_partial_inherits_but_stale_does_not(self):
        system, old_run, index = self.seed()
        self.seed(system_id=system, number=2, review_type="recheck", status="inherited", source_id=old_run)
        result, context, status = self.answer("10.252.10.11有什么中间件？")
        self.assertTrue(result["tables"])
        self.seed(system_id=system, number=3, review_type="recheck", status="stale", source_id=old_run)
        result, context, status = self.answer("10.252.10.11有什么中间件？")
        self.assertFalse(result["tables"])

    def test_document_pending_does_not_block_filled_fields(self):
        system, run, identifier = self.seed()
        with self.Session() as db:
            db.get(AssetIndex, identifier).documents_status = "pending"
            db.commit()
        result, context, status = self.answer("Nginx启动命令是什么？", scope={"system_id": system})
        self.assertIn("systemctl start nginx", result["answer"])

    def test_missing_field_supplements_only_evidence_substrings(self):
        system, run, identifier = self.seed(command="")
        with self.Session() as db:
            index = db.get(AssetIndex, identifier)
            publish_documents(db, index, [{"path": "部署手册.docx", "source_run_id": run, "content": "host-a Nginx 启动命令 /opt/nginx/start.sh", "source_location": {"paragraph": 2}}], {"errors": []})
            db.commit()
        with self.Session() as db:
            from db.models import AssetDocumentBlock
            block = db.scalar(select(AssetDocumentBlock))
            response = {"entries": [{"field": "启动命令", "value": "/opt/nginx/start.sh", "block_id": str(block.id), "quote": "host-a Nginx 启动命令 /opt/nginx/start.sh"}, {"field": "启动命令", "value": "invented", "block_id": str(block.id), "quote": "invented"}]}
        with patch("services.asset_qa_ai.request_json", return_value=response):
            result, context, status = self.answer("Nginx启动命令是什么？", scope={"system_id": system})
        self.assertIn("/opt/nginx/start.sh", result["answer"])
        self.assertNotIn("invented", result["answer"])
        self.assertEqual(result["supplements"][0]["applicability"], "host")

    def test_idempotency_busy_and_authentication(self):
        conversation = self.conversation()
        payload = {"client_request_id": "same", "question": "10.252.10.11有什么中间件？"}
        first = self.submit(conversation, payload)
        self.assertEqual(first["question_id"], self.submit(conversation, payload)["question_id"])
        with self.assertRaises(HTTPException) as error:
            self.submit(conversation, {"client_request_id": "same", "question": "different"})
        self.assertEqual(error.exception.status_code, 409)
        with self.assertRaises(HTTPException):
            self.submit(conversation, {"client_request_id": "new", "question": "next"})
        with self.Session() as db:
            self.assertEqual(service.authorize_question(db, first["question_id"], "invalid").id, first["question_id"])

    def test_cancel_fences_late_result(self):
        conversation = self.conversation()
        first = self.submit(conversation, {"client_request_id": "one", "question": "主机信息"})
        identifier, token, request = service.claim_question(self.Session)
        with self.Session() as db:
            question = db.get(AssetQuestion, identifier)
            question.status, question.execution_token = "cancelled", None
            db.commit()
        service.finish_question(self.Session, identifier, token, {"answer": "late"}, {}, "succeeded")
        with self.Session() as db:
            self.assertEqual(db.get(AssetQuestion, identifier).status, "cancelled")

    def test_runtime_processes_question_without_ai(self):
        self.seed()
        conversation = self.conversation()
        self.submit(conversation, {"client_request_id": "one", "question": "10.252.10.11有什么中间件？"})
        runtime = AssetRuntime(self.Session)
        runtime.run_question(*service.claim_question(self.Session))
        with self.Session() as db:
            question = db.scalar(select(AssetQuestion))
            self.assertEqual(question.status, "succeeded")
            self.assertTrue(decode(question.result_json)["tables"])

    def test_api_token_and_pagination(self):
        self.seed()
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        conversation = self.conversation()
        question = self.submit(conversation, {"client_request_id": "one", "question": "10.252.10.11有什么中间件？"})
        AssetRuntime(self.Session).run_question(*service.claim_question(self.Session))
        with patch.object(asset_router, "factory", return_value=self.Session), TestClient(app) as client:
            self.assertEqual(client.get("/api/asset-qa/questions/" + question["question_id"]).status_code, 200)
            headers = {"X-Asset-Conversation-Token": conversation["access_token"] or ""}
            response = client.get("/api/asset-qa/questions/" + question["question_id"], headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["status"], "succeeded")
            response = client.get("/api/asset-qa/questions/" + question["question_id"] + "/tables/assets/rows", headers=headers)
            self.assertEqual(response.json()["total"], 1)

    def test_secret_scrubbing_does_not_remove_ip(self):
        value = scrub({"IP": "10.252.10.11", "密码": "abc", "text": "password=abc\n正常记录"})
        self.assertEqual(value["IP"], "10.252.10.11")
        self.assertNotIn("abc", encode(value))

    def test_queue_limit_expiry_and_restart_recovery(self):
        first, second = self.conversation(), self.conversation()
        with patch.object(service, "ASSET_QA_MAX_QUEUED", 1):
            self.submit(first, {"client_request_id": "one", "question": "主机信息"})
            with self.assertRaises(HTTPException) as error:
                self.submit(second, {"client_request_id": "two", "question": "主机信息"})
            self.assertEqual(error.exception.status_code, 429)
        with self.Session() as db:
            question = db.scalar(select(AssetQuestion))
            question.created_at = datetime.utcnow() - timedelta(hours=1)
            db.commit()
        self.assertIsNone(service.claim_question(self.Session))
        with self.Session() as db:
            self.assertEqual(db.scalar(select(AssetQuestion)).error_code, "ASSET_QA_QUEUE_TIMEOUT")
        self.submit(second, {"client_request_id": "two", "question": "主机信息"})
        service.claim_question(self.Session)
        service.recover_questions(self.Session)
        with self.Session() as db:
            self.assertIn("ASSET_QA_INTERRUPTED", [row.error_code for row in db.scalars(select(AssetQuestion))])

    def test_concurrent_claim_exactly_once_and_capacity(self):
        for position in range(10):
            conversation = self.conversation()
            self.submit(conversation, {"client_request_id": str(position), "question": "主机信息"})
        with ThreadPoolExecutor(max_workers=10) as executor:
            claims = list(executor.map(lambda position: service.claim_question(self.Session), range(10)))
        actual = [claim for claim in claims if claim]
        self.assertEqual(len(actual), service.ASSET_QA_AI_CONCURRENCY)
        self.assertEqual(len({claim[0] for claim in actual}), len(actual))

    def test_same_conversation_race_accepts_one(self):
        conversation = self.conversation()

        def submit(position):
            try:
                self.submit(conversation, {"client_request_id": str(position), "question": "主机信息"})
                return 202
            except HTTPException as error:
                return error.status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(submit, range(2)))
        self.assertEqual(sorted(outcomes), [202, 409])

    def test_model_payload_protection_restores_exact_values(self):
        from services.asset_qa_ai import protect_payload, restore_payload
        original = {"text": "10.252.10.11 联系人：张三 13812345678 user@example.com"}
        safe, replacements = protect_payload(original)
        self.assertNotIn("10.252.10.11", encode(safe))
        self.assertNotIn("13812345678", encode(safe))
        self.assertEqual(restore_payload(safe, replacements), original)

    def test_index_state_reports_latest_not_yet_indexed(self):
        system, run, index = self.seed()
        with self.Session() as db:
            current = db.get(ReviewRun, run)
            db.add(ReviewRun(system_id=system, run_no=2, domain_run_no=2, review_type="full", status="failed", result_message="测试", domain="B", review_domain="B", system_name="甲系统", merged_report_json="{}", raw_report_json="{}"))
            db.commit()
        with self.Session() as db:
            result = search_assets(db, "10.252.10.11")
        self.assertFalse(result["items"])
        self.assertEqual(result["index_state"][0]["assets_status"], "pending")

    def test_clarification_creates_new_question_and_does_not_block(self):
        self.seed()
        self.seed(name="乙系统")
        conversation = self.conversation()
        first = self.submit(conversation, {"client_request_id": "one", "question": "10.252.10.11 Nginx启动命令是什么？"})
        runtime = AssetRuntime(self.Session)
        runtime.run_question(*service.claim_question(self.Session))
        with self.Session() as db:
            previous = db.get(AssetQuestion, first["question_id"])
            result = decode(previous.result_json)
            candidate = result["ambiguities"][0]
            self.assertEqual(previous.status, "needs_clarification")
        second = self.submit(conversation, {"client_request_id": "two", "reply_to_question_id": first["question_id"], "candidate_id": candidate["id"]})
        runtime.run_question(*service.claim_question(self.Session))
        with self.Session() as db:
            self.assertEqual(db.get(AssetQuestion, second["question_id"]).status, "succeeded")
            self.assertIn("systemctl start nginx", decode(db.get(AssetQuestion, second["question_id"]).result_json)["answer"])

    def test_explicit_unknown_program_never_returns_other_program(self):
        system, run, index = self.seed()
        result, context, status = self.answer("Redis启动命令是什么？", scope={"system_id": system}, context={"program": "Nginx"})
        self.assertFalse(result["tables"])
        self.assertNotIn("systemctl start nginx", result["answer"])

    def test_document_archive_overlay_and_credential_filter(self):
        import zipfile
        from services import asset_documents
        root = Path(self.directory.name)
        with zipfile.ZipFile(root / "first.zip", "w") as archive:
            archive.writestr("包装/1.部署/部署.txt", "Nginx 启动命令 old-command")
            archive.writestr("包装/1.部署/日志.txt", "Nginx 日志路径 /var/log/nginx")
            archive.writestr("包装/11.账号/账号.txt", "password=not-return")
        with zipfile.ZipFile(root / "second.zip", "w") as archive:
            archive.writestr("其他包装/1.部署/部署.txt", "Nginx 启动命令 new-command")
            archive.writestr("其他包装/1.部署/旧版说明.DOC", b"not included in this review")
        from test_document_text_service import _text_server, _values, success_response
        with patch.object(asset_documents, "UPLOAD_DIR", root), _text_server() as (url, replies, requests):
            for text in ("Nginx 启动命令 new-command", "Nginx 日志路径 /var/log/nginx"):
                replies[text.encode()] = (200, success_response(text))
            payload = asset_documents.build_document_payload([
                {"run_id": 1, "path": "first.zip"},
                {"run_id": 2, "path": "second.zip"},
            ], settings=_values(url, "test-token"), workspace=root)
        self.assertCountEqual([request[-1] for request in requests], replies.keys())
        text = encode(payload["blocks"])
        self.assertIn("new-command", text)
        self.assertNotIn("old-command", text)
        self.assertIn("/var/log/nginx", text)
        self.assertNotIn("not-return", text)
        self.assertEqual(payload["coverage"]["files"], 4)
        self.assertEqual(payload["coverage"]["errors"], [{
            "file": "其他包装/1.部署/旧版说明.DOC", "source_run_id": 2, "code": "LEGACY_OFFICE_SKIPPED",
        }])

    def test_multiple_addresses_on_one_host_are_not_ambiguous(self):
        system, run, identifier = self.seed(address="10.252.10.11;10.252.20.11")
        result, context, status = self.answer("10.252.10.11有什么中间件？")
        self.assertEqual(len(result["tables"][0]["rows"]), 1)
        self.assertNotIn("AMBIGUOUS_HOSTNAME", encode(result["warnings"]))

    def test_explicit_domain_limits_answer(self):
        system, run, index = self.seed()
        self.seed(system_id=system, domain="S", number=2, port=8080)
        result, context, status = self.answer("10.252.10.11 S域有什么中间件？")
        self.assertEqual(len(result["tables"][0]["rows"]), 1)
        self.assertEqual(result["tables"][0]["rows"][0]["端口"], 8080)

    def test_restricted_queries_and_history_do_not_guess(self):
        self.seed()
        result, context, status = self.answer("10.252.10.11密码是什么？")
        self.assertFalse(result["tables"])
        self.assertIn("不提供", result["answer"])
        result, context, status = self.answer("上一轮10.252.10.11有什么中间件？")
        self.assertEqual(status, "needs_clarification")

    def test_explicit_unknown_program_in_chinese_sentence(self):
        system, run, index = self.seed()
        result, context, status = self.answer("那Redis启动命令呢？", scope={"system_id": system}, context={"program": "Nginx"})
        self.assertFalse(result["tables"])

    def test_quoted_system_statement_not_assumed_host_specific(self):
        system, run, identifier = self.seed(command="")
        with self.Session() as db:
            publish_documents(db, db.get(AssetIndex, identifier), [{"path": "部署.txt", "source_run_id": run, "content": "host-a\nNginx 启动命令 /opt/start.sh", "source_location": {}}], {"errors": []})
            db.commit()
            from db.models import AssetDocumentBlock
            block = db.scalar(select(AssetDocumentBlock))
            response = {"entries": [{"field": "启动命令", "value": "/opt/start.sh", "block_id": str(block.id), "quote": "Nginx 启动命令 /opt/start.sh"}]}
        with patch("services.asset_qa_ai.request_json", return_value=response):
            result, context, status = self.answer("Nginx启动命令？", scope={"system_id": system})
        self.assertEqual(result["supplements"][0]["applicability"], "system_unconfirmed")

    def test_model_failure_retains_asset_results(self):
        system, run, identifier = self.seed(command="")
        with self.Session() as db:
            publish_documents(db, db.get(AssetIndex, identifier), [{"path": "部署.txt", "source_run_id": run, "content": "Nginx 启动命令 /opt/start.sh", "source_location": {}}], {"errors": []})
            db.commit()
        with patch("services.asset_qa_ai.request_json", side_effect=TimeoutError()):
            result, context, status = self.answer("Nginx启动命令？", scope={"system_id": system})
        self.assertEqual(status, "succeeded")
        self.assertTrue(result["tables"])
        self.assertIn("DOCUMENT_AI_UNAVAILABLE", encode(result["warnings"]))

    def test_progress_uses_review_status_without_document_index(self):
        system, run, index = self.seed()
        result, context, status = self.answer("甲系统交维进度怎么样？")
        self.assertEqual(status, "succeeded")
        self.assertIn("仍有未通过项", result["answer"])
        self.assertEqual(result["progress"][0]["status"], "failed")

    def test_owner_info_keeps_system_level_and_unknown_row(self):
        system, run, identifier = self.seed()
        with self.Session() as db:
            workbook = db.scalar(select(WorkbookExtraction))
            workbook.summary_input_json = encode([{"section": "operations", "headers": ["层级", "主管&部门-科室"], "rows": [["硬件层", "张三&运维部门"]]}])
            index = db.get(AssetIndex, identifier)
            index.version += 1
            build_assets(db, index)
            db.commit()
        result, context, status = self.answer("10.252.10.11主管信息有哪些？")
        self.assertEqual(len(result["tables"]), 1)
        self.assertIn("SYSTEM_LEVEL_OWNERS", encode(result["warnings"]))
        owner_sources = [source for source in result["sources"] if source.get("section")]
        self.assertIsNone(owner_sources[0]["row_number"])

    def test_deleted_source_invalidates_saved_answer(self):
        system, run, index = self.seed()
        conversation = self.conversation()
        first = self.submit(conversation, {"client_request_id": "one", "question": "10.252.10.11有什么中间件？"})
        AssetRuntime(self.Session).run_question(*service.claim_question(self.Session))
        with self.Session() as db:
            from sqlalchemy import delete
            from db.models import AssetFact
            db.execute(delete(AssetFact))
            db.commit()
            result = service.checked_result(db, db.get(AssetQuestion, first["question_id"]))
            self.assertEqual(result["source_state"], "changed")
            self.assertTrue(result["tables"])

    def test_disabled_feature_returns_503_without_database(self):
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        with patch.object(asset_router, "ASSET_QA_ENABLED", False), TestClient(app) as client:
            response = client.get("/api/asset-search?query=10.252.10.11")
            self.assertEqual(response.status_code, 503)

    def test_storage_exhaustion_returns_safe_retryable_error(self):
        from sqlalchemy.exc import TimeoutError as DatabaseTimeout
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        with patch.object(asset_router, "factory", side_effect=DatabaseTimeout("private-connection-details")), TestClient(app) as client:
            response = client.get("/api/asset-search?query=10.252.10.11")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["detail"]["code"], "ASSET_STORAGE_BUSY")
            self.assertEqual(response.headers["Retry-After"], "3")
            self.assertNotIn("private-connection-details", response.text)

    def test_maintenance_expires_queue_even_while_slots_full(self):
        conversation = self.conversation()
        first = self.submit(conversation, {"client_request_id": "one", "question": "主机信息"})
        with self.Session() as db:
            question = db.get(AssetQuestion, first["question_id"])
            question.created_at = datetime.utcnow() - timedelta(hours=1)
            db.commit()
        service.maintain_questions(self.Session)
        with self.Session() as db:
            question = db.get(AssetQuestion, first["question_id"])
            self.assertEqual(question.status, "failed")
            self.assertEqual(question.error_code, "ASSET_QA_QUEUE_TIMEOUT")

    def test_eight_running_questions_do_not_block_asset_search(self):
        self.seed()
        claims = []
        for position in range(8):
            conversation = self.conversation()
            self.submit(conversation, {"client_request_id": str(position), "question": "主机信息"})
            claims.append(service.claim_question(self.Session))
        barrier, release = threading.Barrier(9), threading.Event()

        def slow_answer(*arguments):
            barrier.wait(timeout=10)
            release.wait(timeout=10)
            return {"answer": "测试完成", "tables": [], "sources": []}, {}, "succeeded"

        runtime = AssetRuntime(self.Session)
        with patch("services.asset_runtime.answer_question", side_effect=slow_answer), ThreadPoolExecutor(max_workers=8) as executor:
            futures = [executor.submit(runtime.run_question, *claim) for claim in claims]
            try:
                barrier.wait(timeout=10)
                with self.Session() as db:
                    self.assertTrue(search_assets(db, "10.252.10.11")["items"])
                extra = self.conversation()
                queued = self.submit(extra, {"client_request_id": "waiting", "question": "主机信息"})
                self.assertEqual(queued["status"], "queued")
                self.assertIsNone(service.claim_question(self.Session))
            finally:
                release.set()
            for future in futures:
                future.result(timeout=15)

    def test_hostname_association_uses_batched_queries(self):
        system, run, identifier = self.seed()
        with self.Session() as db:
            workbook = db.scalar(select(WorkbookExtraction))
            sheets = decode(workbook.sheets_json, [])
            for position in range(12):
                host = f"host-{position}"
                sheets[0]["rows"].append({"row_number": position + 3, "values": [host, "10.252.10.11", "8核", "16GB"]})
                sheets[1]["rows"].append({"row_number": position + 3, "values": ["Nginx", host, 80, "nginx", "/logs", ""]})
            workbook.sheets_json = encode(sheets)
            build_assets(db, db.get(AssetIndex, identifier))
            db.commit()
        statements = []

        def track_queries(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", track_queries)
        try:
            from services.asset_search import associated_facts
            with self.Session() as db:
                rows, warnings = associated_facts(db, "10.252.10.11", {})
            self.assertEqual(len(rows), 26)
            self.assertFalse(warnings)
            self.assertLessEqual(len(statements), 8)
        finally:
            event.remove(self.engine, "before_cursor_execute", track_queries)

    def test_explicit_scope_change_persists_for_followup(self):
        system, run, identifier = self.seed()
        conversation = self.conversation()
        first = self.submit(conversation, {"client_request_id": "scoped", "question": "主机信息", "scope": {"system_id": system, "review_domain": "B"}})
        runtime = AssetRuntime(self.Session)
        runtime.run_question(*service.claim_question(self.Session))
        second = self.submit(conversation, {"client_request_id": "followup", "question": "有哪些程序？"})
        with self.Session() as db:
            request = decode(db.get(AssetQuestion, second["question_id"]).request_json)
            self.assertEqual(request["scope"], {"system_id": system, "review_domain": "B"})

    def test_real_owned_ai_process_uses_only_independent_endpoint(self):
        import json
        import os
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from services import asset_qa_ai
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append({"authorization": self.headers.get("Authorization"), "payload": payload})
                response = {"id": "test", "object": "chat.completion", "created": 1, "model": "asset-test", "choices": [{"index": 0, "message": {"role": "assistant", "content": '{"intent":"middleware"}'}, "finish_reason": "stop"}]}
                content = json.dumps(response).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *arguments):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        try:
            import config
            with patch.dict(os.environ, {"ASSET_QA_AI_BASE_URL": endpoint, "ASSET_QA_AI_API_KEY": "local-test-key", "ASSET_QA_AI_MODEL": "asset-test"}), patch.object(asset_qa_ai, "ASSET_QA_AI_BASE_URL", endpoint), patch.object(asset_qa_ai, "ASSET_QA_AI_API_KEY", "local-test-key"), patch.object(asset_qa_ai, "ASSET_QA_AI_MODEL", "asset-test"), patch.object(asset_qa_ai, "MATERIAL_PRIVACY_REDACTION_ENABLED", True), patch.object(asset_qa_ai, "configured", return_value=True), patch.object(config, "ASSET_QA_AI_THINKING_TYPE", "enabled"), patch.object(config, "ASSET_QA_AI_REASONING_EFFORT", "high"):
                result = asset_qa_ai.request_json("返回意图", {"question": "10.252.10.11有什么中间件"}, time.monotonic() + 30, lambda: False, [0])
            self.assertEqual(result["intent"], "middleware")
            self.assertEqual(calls[0]["authorization"], "Bearer local-test-key")
            self.assertEqual(calls[0]["payload"]["model"], "asset-test")
            self.assertEqual(calls[0]["payload"]["thinking"], {"type": "enabled"})
            self.assertEqual(calls[0]["payload"]["reasoning_effort"], "high")
            self.assertNotIn("10.252.10.11", encode(calls[0]["payload"]))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_asset_thinking_config_is_independent_and_can_be_omitted(self):
        import config
        with patch.object(config, "AI_REASONING_EFFORT", "max"), patch.object(config, "ASSET_QA_AI_THINKING_TYPE", "enabled"), patch.object(config, "ASSET_QA_AI_REASONING_EFFORT", "low"):
            self.assertEqual(config.asset_qa_chat_extra_body(), {"thinking": {"type": "enabled"}, "reasoning_effort": "low"})
        with patch.object(config, "ASSET_QA_AI_THINKING_TYPE", ""), patch.object(config, "ASSET_QA_AI_REASONING_EFFORT", ""):
            self.assertEqual(config.asset_qa_chat_extra_body(), {})
        with patch.object(config, "ASSET_QA_AI_THINKING_TYPE", ""), patch.object(config, "ASSET_QA_AI_REASONING_EFFORT", "high"):
            self.assertEqual(config.asset_qa_chat_extra_body(), {"reasoning_effort": "high"})

    def add_user_and_owner(self, identifier):
        with self.Session() as db:
            index = db.get(AssetIndex, identifier)
            workbook = db.scalar(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == index.run_id, WorkbookExtraction.workbook_type == "assets"))
            sheets = decode(workbook.sheets_json, [])
            sheets.append({"name": "用户规划", "headers": ["主机名/主机组", "帐号名", "用途", "密码"], "rows": [{"row_number": 2, "values": ["host-a", "appuser", "运行应用", "private-password"]}]})
            workbook.sheets_json = encode(sheets)
            workbook.summary_input_json = encode([{"section": "operations", "headers": ["层级", "主管&部门-科室"], "rows": [["应用层", "张三&运维"]]}])
            build_assets(db, index)
            db.commit()

    def test_composite_question_answers_each_requested_topic(self):
        system, run, identifier = self.seed()
        self.add_user_and_owner(identifier)
        result, context, status = self.answer("10.252.10.11属于什么系统？有什么中间件、用户，主管是谁？")
        self.assertEqual(status, "succeeded")
        self.assertEqual({table["title"] for table in result["tables"]}, {"所属系统", "中间件", "用户与账号", "负责人"})
        self.assertIn("appuser", encode(result))
        self.assertIn("张三", encode(result))
        self.assertNotIn("private-password", encode(result))
        self.assertEqual(len({table["id"] for table in result["tables"]}), 4)

    def test_system_followup_clears_previous_ip(self):
        system, run, identifier = self.seed()
        with self.Session() as db:
            workbook = db.scalar(select(WorkbookExtraction))
            sheets = decode(workbook.sheets_json, [])
            sheets[0]["rows"].append({"row_number": 3, "values": ["host-b", "10.252.10.12", "4核", "8GB"]})
            workbook.sheets_json = encode(sheets)
            build_assets(db, db.get(AssetIndex, identifier))
            db.commit()
        result, context, status = self.answer("那么这个系统有哪些主机？", context={"system_id": system, "ip": "10.252.10.11"})
        self.assertEqual(len(result["tables"][0]["rows"]), 2)
        self.assertIsNone(context.get("ip"))

    def test_users_missing_never_returns_cpu(self):
        self.seed()
        result, context, status = self.answer("10.252.10.11有哪些用户？")
        self.assertFalse(result["tables"])
        self.assertNotIn("CPU", encode(result))

    def test_model_plans_multiple_queries_and_cannot_drop_users(self):
        system, run, identifier = self.seed()
        self.add_user_and_owner(identifier)
        with patch("services.asset_qa_ai.configured", return_value=True), patch("services.asset_qa_ai.request_json", return_value={"queries": ["middleware"], "target": "host"}) as model:
            result, context, status = self.answer("10.252.10.11中间件和用户有哪些？")
        self.assertEqual(model.call_count, 2)
        self.assertEqual({table["title"] for table in result["tables"]}, {"中间件", "用户与账号"})

    def test_invalid_plan_falls_back_without_wrong_category(self):
        self.seed()
        with patch("services.asset_qa_ai.configured", return_value=True), patch("services.asset_qa_ai.request_json", return_value={"queries": ["execute_sql"], "target": "host"}):
            result, context, status = self.answer("10.252.10.11用户有哪些？")
        self.assertFalse(result["tables"])
        self.assertIn("ASSET_PLAN_UNAVAILABLE", encode(result["warnings"]))

    def test_model_unavailable_unknown_question_needs_clarification(self):
        self.seed()
        result, context, status = self.answer("今天开心吗？", context={"ip": "10.252.10.11"})
        self.assertEqual(status, "needs_clarification")
        self.assertFalse(result["tables"])

    def test_multi_system_query_does_not_narrow_later_topics(self):
        for name in ("甲系统", "乙系统"):
            system, run, identifier = self.seed(name=name)
            self.add_user_and_owner(identifier)
        result, context, status = self.answer("10.252.10.11有哪些中间件和用户？")
        self.assertEqual([len(table["rows"]) for table in result["tables"]], [2, 2])
        self.assertNotIn("system_id", context)

    def test_history_returns_question_text_and_total_with_token(self):
        conversation = self.conversation()
        self.submit(conversation, {"client_request_id": "history", "question": "主机有哪些？"})
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        with patch.object(asset_router, "factory", return_value=self.Session), TestClient(app) as client:
            path = "/api/asset-qa/conversations/" + conversation["conversation_id"]
            self.assertEqual(client.get(path).status_code, 200)
            response = client.get(path, headers={"X-Asset-Conversation-Token": conversation["access_token"] or ""})
        self.assertEqual(response.json()["total"], 1)
        self.assertEqual(response.json()["questions"][0]["question"], "主机有哪些？")

    def test_projection_rebuild_preserves_document_coverage(self):
        system, run, identifier = self.seed()
        with self.Session() as db:
            index = db.get(AssetIndex, identifier)
            index.coverage_json = encode({"documents": {"files": 3, "errors": []}, "truncated": True})
            build_assets(db, index)
            coverage = decode(index.coverage_json)
            self.assertEqual(coverage["documents"]["files"], 3)
            self.assertEqual(coverage["projection_version"], 6)
            self.assertNotIn("truncated", coverage)

    def test_owner_question_requires_system_or_ip(self):
        system, run, identifier = self.seed()
        self.add_user_and_owner(identifier)
        result, context, status = self.answer("主管是谁？")
        self.assertEqual(status, "needs_clarification")
        self.assertFalse(result["tables"])
        self.assertNotIn("张三", encode(result))

    def test_model_highlights_cannot_invent_command_values(self):
        system, run, identifier = self.seed()
        responses = [{"queries": ["details"], "target": "host"}, {"highlights": [{"fact_id": "99999", "fields": ["invented"]}]}]
        with patch("services.asset_qa_ai.configured", return_value=True), patch("services.asset_qa_ai.request_json", side_effect=responses):
            result, context, status = self.answer("10.252.10.11 Nginx启动命令是什么？")
        self.assertEqual(status, "succeeded")
        self.assertIn("systemctl start nginx", result["answer"])
        self.assertNotIn("invented", result["answer"])

    def test_empty_context_host_question_does_not_return_all_system_users(self):
        self.seed()
        result, context, status = self.answer("有哪些用户？")
        self.assertEqual(status, "needs_clarification")
        self.assertFalse(result["tables"])

    def test_os_accounts_index_keeps_username_and_removes_password(self):
        system, run, identifier = self.seed(domain="S-OS")
        with self.Session() as db:
            db.add(WorkbookExtraction(system_id=system, review_run_id=run, workbook_type="accounts", status="ready", source_run_id=run, source_file="11.1 主机账号清单.xlsx", sheets_json=encode([{"name": "主机账号", "headers": ["主机名", "用户名", "用途", "密码"], "rows": [{"row_number": 2, "values": ["host-a", "appuser", "业务运行", "never-return-account-secret"]}]}]), changes_json="{}"))
            db.flush()
            build_assets(db, db.get(AssetIndex, identifier))
            db.commit()
        result, context, status = self.answer("10.252.10.11有哪些账号？")
        self.assertEqual(result["tables"][0]["rows"][0]["用户名"], "appuser")
        self.assertNotIn("never-return-account-secret", encode(result))

    def tool_answer(self, question, responses, scope=None, context=None):
        with patch("services.asset_qa_ai.configured", return_value=True), patch("services.asset_qa_ai.request_json", side_effect=responses):
            return self.answer(question, scope, context)

    def test_tool_person_reverse_lookup_ignores_previous_system(self):
        first, run, identifier = self.seed(name="甲系统")
        self.add_user_and_owner(identifier)
        second, second_run, second_index = self.seed(name="乙系统")
        result, context, status = self.tool_answer("张三是什么系统的负责人？", [
            {"action": "tools", "calls": [{"id": "owners", "tool": "search", "target": "all", "person": "张三"}]},
            {"action": "finish", "results": ["owners"]},
        ], context={"system_id": second, "ip": "10.0.0.1"})
        self.assertEqual(status, "succeeded")
        self.assertEqual({row["system_name"] for row in result["tables"][0]["rows"]}, {"甲系统"})
        self.assertEqual(context["system_ids"], [first])
        self.assertNotIn("ip", context)

    def test_tool_person_does_not_match_note_or_substring(self):
        system, run, identifier = self.seed()
        self.add_user_and_owner(identifier)
        from services.asset_query_tools import AssetTools
        tools = AssetTools(self.Session, {}, {})
        tools.execute({"id": "owners", "tool": "search", "target": "all", "person": "张"})
        self.assertFalse(tools.results["owners"]["records"])

    def test_reverse_lookup_fallback_works_without_ai(self):
        system, run, identifier = self.seed()
        self.add_user_and_owner(identifier)
        result, context, status = self.answer("有哪些系统存在Nginx？", context={"system_id": 999, "ip": "10.0.0.1"})
        self.assertEqual(status, "succeeded")
        self.assertEqual(result["tables"][0]["rows"][0]["name"], "Nginx")
        result, context, status = self.answer("张三是什么系统的负责人？", context={"system_id": 999})
        self.assertEqual(status, "succeeded")
        self.assertIn("张三", encode(result["sources"]))

    def test_tool_version_change_rejects_mixed_snapshot(self):
        system, run, identifier = self.seed()
        from services.asset_query_tools import AssetTools
        tools = AssetTools(self.Session, {}, {})
        with self.Session() as db:
            db.get(AssetIndex, identifier).version += 1
            db.commit()
        with self.assertRaises(ValueError):
            tools.execute({"id": "s1", "tool": "search"})

    def test_tool_program_reverse_groups_and_preserves_sources(self):
        for name in ("甲系统", "乙系统"):
            self.seed(name=name)
        result, context, status = self.tool_answer("有哪些系统存在Nginx？", [
            {"action": "tools", "calls": [{"id": "programs", "tool": "search", "target": "all", "kind": "middleware", "name": "Nginx"}, {"id": "systems", "tool": "group", "input": "programs", "group_by": "system"}]},
            {"action": "finish", "results": ["systems"]},
        ], context={"ip": "10.0.0.1"})
        self.assertEqual(status, "succeeded")
        self.assertEqual(len(result["tables"][0]["rows"]), 2)
        self.assertEqual(len(result["sources"]), 2)
        self.assertEqual(len(context["system_ids"]), 2)

    def test_tool_hard_scope_cannot_be_escaped_by_all(self):
        first, run, index = self.seed(name="甲系统")
        self.seed(name="乙系统")
        result, context, status = self.tool_answer("有哪些系统存在Nginx？", [
            {"action": "tools", "calls": [{"id": "s1", "tool": "search", "target": "all", "kind": "middleware", "name": "Nginx"}]},
            {"action": "finish", "results": ["s1"]},
        ], scope={"system_id": first})
        self.assertEqual({source["system_id"] for source in result["sources"]}, {first})

    def test_tool_arbitrary_original_field_filter(self):
        self.seed()
        result, context, status = self.tool_answer("查CPU为8核的主机", [
            {"action": "tools", "calls": [{"id": "fields", "tool": "fields", "kind": "host"}]},
            {"action": "tools", "calls": [{"id": "hosts", "tool": "search", "kind": "host", "filters": [{"field": "CPU", "op": "eq", "value": "8核"}]}]},
            {"action": "finish", "results": ["hosts"]},
        ])
        self.assertEqual(status, "succeeded")
        self.assertEqual(result["tables"][0]["rows"][0]["CPU"], "8核")

    def test_tool_program_to_host_relation(self):
        self.seed()
        result, context, status = self.tool_answer("Nginx部署在哪些主机？", [
            {"action": "tools", "calls": [{"id": "programs", "tool": "search", "kind": "middleware", "name": "Nginx"}, {"id": "hosts", "tool": "related", "input": "programs", "target": "host"}]},
            {"action": "finish", "results": ["hosts"]},
        ])
        self.assertEqual(status, "succeeded")
        self.assertEqual(result["tables"][0]["rows"][0]["业务网IPV4"], "10.252.10.11")

    def test_tool_previous_set_progress_replays_latest_selection(self):
        first, run, identifier = self.seed(name="甲系统")
        result, context, status = self.tool_answer("有哪些系统存在Nginx？", [
            {"action": "tools", "calls": [{"id": "programs", "tool": "search", "target": "all", "kind": "middleware", "name": "Nginx"}]},
            {"action": "finish", "results": ["programs"]},
        ])
        second, run, identifier = self.seed(name="乙系统")
        result, context, status = self.tool_answer("这些系统哪些没通过？", [
            {"action": "tools", "calls": [{"id": "progress", "tool": "progress", "target": "previous", "status": "failed"}]},
            {"action": "finish", "results": ["progress"]},
        ], context=context)
        self.assertEqual({entry["system_id"] for entry in result["progress"]}, {first, second})

    def test_tool_previous_empty_set_is_not_all_systems(self):
        self.seed()
        result, context, status = self.tool_answer("这些系统哪些没通过？", [
            {"action": "tools", "calls": [{"id": "progress", "tool": "progress", "target": "previous"}]},
            {"action": "finish", "results": ["progress"]},
        ], context={"system_ids": []})
        self.assertFalse(result["sources"])
        self.assertFalse(result["progress"])

    def test_tool_previous_progress_subset_stays_filtered_on_next_turn(self):
        failed_system, run, identifier = self.seed(name="未通过系统")
        passed_system, passed_run, identifier = self.seed(name="已通过系统")
        with self.Session() as db:
            db.get(ReviewRun, passed_run).status = "passed"
            db.commit()
        context = {}
        for question, responses in [
            ("哪些系统存在Nginx？", [{"action": "tools", "calls": [{"id": "s1", "tool": "search", "target": "all", "kind": "middleware", "name": "Nginx"}]}, {"action": "finish", "results": ["s1"]}]),
            ("这些系统哪些没通过？", [{"action": "tools", "calls": [{"id": "p1", "tool": "progress", "target": "previous", "status": "failed"}]}, {"action": "finish", "results": ["p1"]}]),
            ("这些系统有哪些主机？", [{"action": "tools", "calls": [{"id": "h1", "tool": "search", "target": "previous", "kind": "host"}]}, {"action": "finish", "results": ["h1"]}]),
        ]:
            result, context, status = self.tool_answer(question, responses, context=context)
        self.assertEqual({source["system_id"] for source in result["sources"]}, {failed_system})

    def test_tool_invalid_sql_and_secret_filter_rejected(self):
        self.seed()
        from services.asset_query_tools import AssetTools
        tools = AssetTools(self.Session, {}, {})
        for call in ({"id": "sql", "tool": "sql", "query": "DELETE FROM systems"}, {"id": "secret", "tool": "search", "filters": [{"field": "密码", "op": "contains", "value": "x"}]}):
            with self.assertRaises(ValueError):
                tools.execute(call)
        with self.Session() as db:
            self.assertIsNotNone(db.scalar(select(System)))

    def test_tool_failure_keeps_obtained_facts(self):
        self.seed()
        result, context, status = self.tool_answer("哪些系统存在Nginx？", [
            {"action": "tools", "calls": [{"id": "s1", "tool": "search", "target": "all", "kind": "middleware", "name": "Nginx"}]},
            TimeoutError(),
        ])
        self.assertTrue(result["tables"])
        self.assertTrue(result["sources"])
        self.assertIn("ASSET_PLAN_UNAVAILABLE", encode(result["warnings"]))

    def test_tool_answer_rejects_invented_highlights(self):
        self.seed()
        result, context, status = self.tool_answer("哪些系统存在Nginx？", [
            {"action": "tools", "calls": [{"id": "s1", "tool": "search", "kind": "middleware", "name": "Nginx"}]},
            {"action": "finish", "results": ["s1"], "highlights": [{"fact_id": "999", "fields": ["invented"]}], "answer": "invented-command"},
        ])
        self.assertNotIn("invented", encode(result))

    def test_semantic_vendor_explanation_can_omit_tables(self):
        system, run, identifier = self.seed()
        from db.models import AssetFact
        with self.Session() as db:
            fact = db.scalar(select(AssetFact).where(AssetFact.index_id == identifier, AssetFact.kind == "middleware"))
            fact.data_json = encode({**decode(fact.data_json), "厂商": "红帽软件（北京）有限公司"})
            fact_id = str(fact.id)
            db.commit()
        responses = [
            {"action": "tools", "calls": [{"id": "vendor", "tool": "search", "filters": [{"field": "厂商", "op": "eq", "value": "红帽软件（北京）有限公司"}]}]},
            {"action": "finish", "results": ["vendor"], "presentation": {"paragraphs": [{"template": "根据台账，{{vendor}}被登记为{{product}}的厂商，相关登记属于{{system}}。", "bindings": {"vendor": {"result_id": "vendor", "fact_id": fact_id, "field": "厂商"}, "product": {"result_id": "vendor", "fact_id": fact_id, "field": "name"}, "system": {"result_id": "vendor", "fact_id": fact_id, "field": "system_name"}}}], "tables": []}},
        ]
        with patch("services.asset_qa_ai.configured", return_value=True), patch("services.asset_qa_ai.request_json", side_effect=responses) as model:
            result, context, status = self.answer("红帽软件（北京）有限公司是什么的厂商？")
        self.assertEqual(model.call_count, 2)
        self.assertIn("红帽软件（北京）有限公司被登记为Nginx的厂商", result["answer"])
        self.assertNotIn("找到", result["answer"])
        self.assertEqual(result["tables"], [])
        self.assertTrue(result["sources"])
        self.assertEqual(result["presentation"]["mode"], "text")

    def test_semantic_tables_select_only_existing_fields(self):
        self.seed()
        result, context, status = self.tool_answer("列出中间件端口", [
            {"action": "tools", "calls": [{"id": "programs", "tool": "search", "kind": "middleware"}]},
            {"action": "finish", "results": ["programs"], "presentation": {"paragraphs": [{"template": "以下是台账中登记的{{count}}条中间件及端口信息。", "bindings": {"count": {"result_id": "programs", "field": "count"}}}], "tables": [{"result_id": "programs", "fields": ["端口"]}]}},
        ])
        self.assertEqual(result["tables"][0]["rows"][0]["端口"], 80)
        self.assertNotIn("启动命令", encode(result["tables"][0]["columns"]))
        self.assertEqual(result["presentation"]["mode"], "text_and_tables")

    def test_semantic_invalid_presentation_falls_back_atomically(self):
        self.seed()
        for presentation in [
            {"paragraphs": [None], "tables": []},
            {"paragraphs": [{"template": "{{value}}", "bindings": {"value": {"result_id": "programs", "fact_id": "999999", "field": "name"}}}], "tables": []},
            {"paragraphs": [{"template": "共{{count}}条。", "bindings": {"count": {"result_id": "programs", "field": "count"}}}], "tables": [{"result_id": "programs", "fields": ["密码"]}]},
            {"paragraphs": [{"template": "默认端口是6379，{{count}}条。", "bindings": {"count": {"result_id": "programs", "field": "count"}}}], "tables": []},
            {"paragraphs": [{"template": "{{count}}", "bindings": {"count": {"result_id": "unselected", "field": "count"}}}], "tables": []},
        ]:
            with self.subTest(presentation=presentation):
                result, context, status = self.tool_answer("中间件有哪些？", [
                    {"action": "tools", "calls": [{"id": "programs", "tool": "search", "kind": "middleware"}]},
                    {"action": "finish", "results": ["programs"], "presentation": presentation},
                ])
                self.assertTrue(result["tables"])
                self.assertNotIn("6379", result["answer"])
                self.assertNotIn("never-return-this", encode(result))
                self.assertIn("ASSET_PRESENTATION_INVALID", encode(result["warnings"]))

    def test_system_overview_uses_preserved_system_information(self):
        system, run, identifier = self.seed(name="广东移动AI应用平台")
        with self.Session() as db:
            workbook = db.scalar(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run))
            workbook.summary_input_json = encode([{"section": "system", "headers": ["系统名称", "系统功能", "使用状态", "密码"], "rows": [["广东移动AI应用平台", "提供内部应用服务", "在用", "never-system-secret"]]}])
            build_assets(db, db.get(AssetIndex, identifier))
            db.commit()
        from db.models import AssetFact
        with self.Session() as db:
            fact = db.scalar(select(AssetFact).where(AssetFact.index_id == identifier, AssetFact.kind == "system"))
            fact_id = str(fact.id)
        result, context, status = self.tool_answer("简单介绍一下广东移动AI应用平台", [
            {"action": "tools", "calls": [{"id": "overview", "tool": "overview", "system_name": "广东移动AI应用平台"}]},
            {"action": "finish", "results": ["overview"], "presentation": {"paragraphs": [{"template": "{{system}}在材料中登记的功能为：{{purpose}}。", "bindings": {"system": {"result_id": "overview", "fact_id": fact_id, "field": "system_name"}, "purpose": {"result_id": "overview", "fact_id": fact_id, "field": "系统功能"}}}, {"template": "部署台账中有{{hosts}}条{{label}}登记。", "bindings": {"hosts": {"result_id": "overview", "kind": "host", "field": "count"}, "label": {"result_id": "overview", "kind": "host", "field": "label"}}}], "tables": []}},
        ])
        self.assertEqual(result["tables"], [])
        self.assertIn("提供内部应用服务", result["answer"])
        self.assertIn("1条主机登记", result["answer"])
        self.assertNotIn("never-system-secret", encode(result))
        self.assertTrue(any(source["sheet"] == "系统信息" for source in result["sources"]))

    def test_overview_fallback_is_readable_without_presentation(self):
        self.seed()
        result, context, status = self.tool_answer("简单介绍甲系统", [
            {"action": "tools", "calls": [{"id": "overview", "tool": "overview", "system_name": "甲系统"}]},
            {"action": "finish", "results": ["overview"]},
        ])
        self.assertFalse(result["tables"])
        self.assertIn("不推测业务用途", result["answer"])
        self.assertIn("主机", result["answer"])
        self.assertNotIn("host", result["answer"])
        self.assertIn("SYSTEM_DESCRIPTION_UNAVAILABLE", encode(result["warnings"]))

    def test_group_kind_labels_are_chinese(self):
        self.seed()
        result, context, status = self.tool_answer("统计各类资产", [
            {"action": "tools", "calls": [{"id": "all", "tool": "search"}, {"id": "groups", "tool": "group", "input": "all", "group_by": "kind"}]},
            {"action": "finish", "results": ["groups"]},
        ])
        self.assertEqual({row["group"] for row in result["tables"][0]["rows"]}, {"主机", "中间件"})

    def test_overview_respects_scope_and_requires_single_system(self):
        first, run, identifier = self.seed()
        self.seed(name="乙系统")
        from services.asset_query_tools import AssetTools
        tools = AssetTools(self.Session, {"system_id": first}, {})
        tools.execute({"id": "summary", "tool": "overview", "target": "all"})
        self.assertEqual(tools.results["summary"]["system_ids"], [first])
        tools = AssetTools(self.Session, {}, {})
        with self.assertRaises(ValueError):
            tools.execute({"id": "summary", "tool": "overview"})

    def test_overview_filters_explicit_material_domain(self):
        system, run, identifier = self.seed(domain="B")
        self.seed(name="甲系统", domain="S", system_id=system, number=2, port=8080)
        from services.asset_query_tools import AssetTools
        tools = AssetTools(self.Session, {"system_id": system}, {})
        tools.execute({"id": "summary", "tool": "overview", "review_domain": "S"})
        self.assertEqual({row["review_domain"] for row in tools.results["summary"]["records"]}, {"S"})

    def test_semantic_zero_count_and_empty_table_are_valid(self):
        self.seed()
        result, context, status = self.tool_answer("有Redis吗？", [
            {"action": "tools", "calls": [{"id": "programs", "tool": "search", "kind": "middleware", "name": "Redis"}]},
            {"action": "finish", "results": ["programs"], "presentation": {"paragraphs": [{"template": "当前可查询范围内匹配登记为{{count}}条，未检索到明确记录。", "bindings": {"count": {"result_id": "programs", "field": "count"}}}], "tables": []}},
        ])
        self.assertIn("0条", result["answer"])
        self.assertEqual(result["tables"], [])
        self.assertTrue(result["presentation"]["values_verified"])

    def test_semantic_text_does_not_hide_truncation_warning(self):
        from services.asset_presentation import apply_presentation
        from types import SimpleNamespace
        tools = SimpleNamespace(results={"limited": {"records": [], "system_ids": [], "truncated": True}})
        result = {"answer": "原始结果", "tables": [], "warnings": [{"code": "RESULT_LIMIT"}]}
        self.assertTrue(apply_presentation(result, tools, ["limited"], {"paragraphs": [{"template": "已返回{{count}}条登记。", "bindings": {"count": {"result_id": "limited", "field": "count"}}}], "tables": []}))
        self.assertEqual(result["warnings"], [{"code": "RESULT_LIMIT"}])

    def test_tool_details_keeps_original_commands(self):
        self.seed()
        result, context, status = self.tool_answer("Nginx启动命令和日志路径？", [
            {"action": "tools", "calls": [{"id": "s1", "tool": "search", "kind": "middleware", "name": "Nginx"}]},
            {"action": "finish", "results": ["s1"]},
        ])
        self.assertIn("systemctl start nginx", result["answer"])
        self.assertIn("/var/log/nginx", result["answer"])

    def test_tool_budget_is_bounded_and_keeps_results(self):
        self.seed()
        result, context, status = self.tool_answer("哪些系统存在Nginx？", [
            {"action": "tools", "calls": [{"id": "s1", "tool": "search", "kind": "middleware", "name": "Nginx"}]},
            {"action": "tools", "calls": [{"id": "s2", "tool": "group", "input": "s1"}]},
            {"action": "tools", "calls": [{"id": "s3", "tool": "source", "input": "s1", "fact_id": "999"}]},
        ])
        self.assertEqual(status, "succeeded")
        self.assertTrue(result["tables"])
        self.assertIn("QUERY_BUDGET_EXHAUSTED", encode(result["warnings"]))

    def test_tool_filter_domain_does_not_mix_materials(self):
        system, run, identifier = self.seed()
        self.seed(system_id=system, domain="S", number=2)
        result, context, status = self.tool_answer("S域有哪些Nginx？", [
            {"action": "tools", "calls": [{"id": "s1", "tool": "search", "kind": "middleware", "name": "Nginx", "review_domain": "S"}]},
            {"action": "finish", "results": ["s1"]},
        ])
        self.assertEqual({row["review_domain"] for row in result["tables"][0]["rows"]}, {"S"})

    def test_tool_cancelled_before_start_has_no_model_calls(self):
        self.seed()
        from services.asset_query_tools import AssetTools
        tools = AssetTools(self.Session, {}, {}, cancelled=lambda: True)
        with self.assertRaises(TimeoutError):
            tools.execute({"id": "s1", "tool": "search"})

    def test_tool_does_not_check_cancel_with_open_query_connection(self):
        self.seed()
        from services.asset_query_tools import AssetTools
        state = {"connections": 0, "checks": 0}

        def checked_out(connection, record, proxy):
            state["connections"] += 1

        def checked_in(connection, record):
            state["connections"] -= 1

        def cancelled():
            self.assertEqual(state["connections"], 0)
            state["checks"] += 1
            return False

        tools = AssetTools(self.Session, {}, {}, cancelled=cancelled)
        event.listen(self.engine, "checkout", checked_out)
        event.listen(self.engine, "checkin", checked_in)
        try:
            tools.execute({"id": "s1", "tool": "search", "ip": "10.252.10.11", "kind": "middleware"})
        finally:
            event.remove(self.engine, "checkout", checked_out)
            event.remove(self.engine, "checkin", checked_in)
        self.assertGreaterEqual(state["checks"], 2)

    def test_tool_result_source_deletion_expires_answer(self):
        system, run, identifier = self.seed()
        result, context, status = self.tool_answer("哪些系统存在Nginx？", [
            {"action": "tools", "calls": [{"id": "s1", "tool": "search", "kind": "middleware", "name": "Nginx"}]},
            {"action": "finish", "results": ["s1"]},
        ])
        conversation = self.conversation()
        resource = self.submit(conversation, {"client_request_id": "source-check", "question": "哪些系统存在Nginx？"})
        with self.Session() as db:
            question = db.get(AssetQuestion, resource["question_id"])
            question.result_json = encode(result)
            db.delete(db.get(ReviewRun, run))
            db.commit()
            snapshot = service.checked_result(db, question)
            self.assertEqual(snapshot["source_state"], "deleted")
            self.assertTrue(snapshot["tables"])

    def test_system_scope_from_model_removes_old_host_filter(self):
        system, run, identifier = self.seed()
        self.add_user_and_owner(identifier)
        with patch("services.asset_qa_ai.configured", return_value=True), patch("services.asset_qa_ai.request_json", return_value={"queries": ["users"], "target": "system", "system_name": "甲系统"}):
            result, context, status = self.answer("甲系统有哪些用户？", context={"system_id": system, "ip": "10.252.10.99"})
        self.assertEqual(status, "succeeded")
        self.assertIn("appuser", encode(result["tables"]))
        self.assertIsNone(context.get("ip"))

    def test_live_progress_visible_before_answer_and_preserved_at_finish(self):
        self.seed()
        conversation = self.conversation()
        resource = self.submit(conversation, {"client_request_id": "progress", "question": "Nginx有哪些？"})
        claimed = service.claim_question(self.Session)
        from services.asset_progress import ProgressPublisher
        publisher = ProgressPublisher(self.Session, claimed[0], claimed[1])
        publisher("started")
        publisher("tool_started", tool="search")
        publisher("tool_finished", tool="search", rows=1, systems=1)
        with self.Session() as db:
            question = db.get(AssetQuestion, resource["question_id"])
            data = service.question_resource(question)
            self.assertIsNone(data["result"])
            self.assertEqual(len(data["progress"]["events"]), 3)
            self.assertIn("1 条登记", data["progress"]["events"][-1]["message"])
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        with patch.object(asset_router, "factory", return_value=self.Session), TestClient(app) as client:
            path = "/api/asset-qa/questions/" + resource["question_id"]
            self.assertEqual(client.get(path).status_code, 200)
            response = client.get(path, headers={"X-Asset-Conversation-Token": conversation["access_token"] or ""})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()["progress"]["events"]), 3)
        publisher("assembling")
        service.finish_question(self.Session, claimed[0], claimed[1], {"answer": "完成", "tables": [], "sources": []}, {}, "succeeded")
        publisher("planning")
        with self.Session() as db:
            question = db.get(AssetQuestion, claimed[0])
            data = service.question_resource(question)
            self.assertEqual(data["status"], "succeeded")
            self.assertEqual(len(data["progress"]["events"]), 5)
            self.assertEqual(data["progress"]["events"][-1]["stage"], "succeeded")

    def test_live_progress_late_write_cannot_revive_cancelled_task(self):
        conversation = self.conversation()
        resource = self.submit(conversation, {"client_request_id": "cancel-progress", "question": "主机有哪些？"})
        claimed = service.claim_question(self.Session)
        from services.asset_progress import ProgressPublisher
        publisher = ProgressPublisher(self.Session, claimed[0], claimed[1])
        publisher("started")
        with self.Session() as db:
            question = db.get(AssetQuestion, claimed[0])
            question.status, question.execution_token = "cancelled", None
            db.commit()
        publisher("assembling")
        with self.Session() as db:
            question = db.get(AssetQuestion, claimed[0])
            self.assertEqual(question.status, "cancelled")
            self.assertEqual(len(decode(question.result_json)["processing_events"]), 1)
            self.assertEqual(service.question_resource(question)["progress"]["events"][-1]["stage"], "cancelled")

    def test_live_progress_bounded_and_rejects_arbitrary_messages(self):
        conversation = self.conversation()
        self.submit(conversation, {"client_request_id": "bounded-progress", "question": "主机有哪些？"})
        claimed = service.claim_question(self.Session)
        from services.asset_progress import ProgressPublisher
        publisher = ProgressPublisher(self.Session, claimed[0], claimed[1])
        publisher("password=do-not-show")
        wrong = ProgressPublisher(self.Session, claimed[0], "wrong-token")
        wrong("started")
        with self.Session() as db:
            self.assertIsNone(db.get(AssetQuestion, claimed[0]).result_json)
        for position in range(70):
            publisher("planning")
        with self.Session() as db:
            events = service.question_resource(db.get(AssetQuestion, claimed[0]))["progress"]["events"]
            self.assertEqual(len(events), 64)
            self.assertEqual(events[-1]["seq"], 64)

    def test_runtime_publishes_processing_events_without_extra_model_calls(self):
        self.seed()
        conversation = self.conversation()
        resource = self.submit(conversation, {"client_request_id": "runtime-progress", "question": "哪些系统存在Nginx？"})
        responses = [{"action": "tools", "calls": [{"id": "s1", "tool": "search", "target": "all", "kind": "middleware", "name": "Nginx"}]}, {"action": "finish", "results": ["s1"]}]
        with patch("services.asset_qa_ai.configured", return_value=True), patch("services.asset_qa_ai.request_json", side_effect=responses) as model:
            AssetRuntime(self.Session).run_question(*service.claim_question(self.Session))
        self.assertEqual(model.call_count, 2)
        with self.Session() as db:
            question = db.get(AssetQuestion, resource["question_id"])
            stages = [entry["stage"] for entry in service.question_resource(question)["progress"]["events"]]
            self.assertEqual(question.status, "succeeded")
            self.assertIn("tool_started", stages)
            self.assertIn("tool_finished", stages)
            self.assertIn("assembling", stages)
            self.assertEqual(stages[-1], "succeeded")

    def test_old_question_without_processing_events_stays_compatible(self):
        conversation = self.conversation()
        resource = self.submit(conversation, {"client_request_id": "old-progress", "question": "主机有哪些？"})
        with self.Session() as db:
            data = service.question_resource(db.get(AssetQuestion, resource["question_id"]))
            self.assertEqual(data["progress"]["events"], [])

    def test_shared_list_read_continue_and_delete_without_token(self):
        self.seed()
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        with patch.object(asset_router, "factory", return_value=self.Session), TestClient(app) as first, TestClient(app) as second:
            conversation = first.post("/api/asset-qa/conversations", json={}).json()
            path = "/api/asset-qa/conversations/" + conversation["conversation_id"]
            self.assertIsNone(conversation["access_token"])
            posted = first.post(path + "/questions", json={"client_request_id": "shared", "question": "主机有哪些？"})
            self.assertEqual(posted.status_code, 202)
            listed = second.get("/api/asset-qa/conversations").json()
            self.assertEqual(listed["items"][0]["title"], "主机有哪些？")
            self.assertEqual(listed["items"][0]["question_count"], 1)
            self.assertEqual(listed["items"][0]["active_question_id"], posted.json()["question_id"])
            self.assertNotIn("token_hash", encode(listed))
            self.assertNotIn("result_json", encode(listed))
            self.assertEqual(second.get(path).status_code, 200)
            self.assertEqual(second.delete(path).status_code, 409)
            self.assertEqual(second.post(path + "/questions", json={"client_request_id": "other", "question": "下一问"}).status_code, 409)
            second.delete("/api/asset-qa/questions/" + posted.json()["question_id"])
            self.assertEqual(second.delete(path).status_code, 204)
            self.assertEqual(first.get(path).status_code, 404)
            self.assertEqual(first.get("/api/asset-qa/questions/" + posted.json()["question_id"]).status_code, 404)
            self.assertEqual(first.delete(path).status_code, 204)
        with self.Session() as db:
            self.assertIsNotNone(db.scalar(select(System)))
            self.assertIsNotNone(db.scalar(select(ReviewRun)))

    def test_shared_old_history_survives_recovery_and_cleanup(self):
        conversation = self.conversation()
        resource = self.submit(conversation, {"client_request_id": "old-shared", "question": "历史问题"})
        with self.Session() as db:
            row = db.get(AssetConversation, conversation["conversation_id"])
            row.expires_at = datetime.utcnow() - timedelta(days=365)
            question = db.get(AssetQuestion, resource["question_id"])
            question.created_at = datetime.utcnow() - timedelta(days=365)
            question.status = "succeeded"
            question.result_json = encode({"answer": "历史回答", "tables": [], "sources": []})
            db.commit()
        service.recover_questions(self.Session)
        service.cleanup_history(self.Session)
        with self.Session() as db:
            self.assertIsNotNone(service.authenticate(db, conversation["conversation_id"], ""))
            question = service.authorize_question(db, resource["question_id"], "")
            self.assertEqual(service.checked_result(db, question)["answer"], "历史回答")
            self.assertEqual(service.checked_result(db, question)["source_state"], "unknown")
        self.assertEqual(self.submit(conversation, {"client_request_id": "continue-old", "question": "继续追问"})["status"], "queued")

    def test_shared_list_stable_pagination_and_metadata_only(self):
        conversations = [self.conversation() for position in range(3)]
        with self.Session() as db:
            for item in conversations:
                db.get(AssetConversation, item["conversation_id"]).updated_at = datetime(2026, 1, 1)
            db.commit()
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        with patch.object(asset_router, "factory", return_value=self.Session), TestClient(app) as client:
            first = client.get("/api/asset-qa/conversations?limit=2").json()
            second = client.get("/api/asset-qa/conversations?limit=2&offset=2").json()
            identifiers = [entry["conversation_id"] for entry in first["items"] + second["items"]]
            self.assertEqual(identifiers, sorted(identifiers, reverse=True))
            self.assertEqual(first["total"], 3)
            resource = self.submit(conversations[0], {"client_request_id": "metadata", "question": "测试元数据"})
            with self.Session() as db:
                db.get(AssetQuestion, resource["question_id"]).result_json = encode({"answer": "LARGE_ANSWER_NOT_IN_METADATA", "processing_events": [{"seq": 1}]})
                db.commit()
            data = client.get("/api/asset-qa/conversations/" + conversations[0]["conversation_id"] + "?metadata_only=true").json()
            self.assertIsNone(data["questions"][0]["progress"])
            self.assertNotIn("LARGE_ANSWER", encode(data))

    def test_shared_deleted_source_snapshot_and_reference_remain_readable(self):
        system, run, identifier = self.seed()
        conversation = self.conversation()
        posted = self.submit(conversation, {"client_request_id": "snapshot", "question": "10.252.10.11有什么中间件？"})
        AssetRuntime(self.Session).run_question(*service.claim_question(self.Session))
        with self.Session() as db:
            saved = decode(db.get(AssetQuestion, posted["question_id"]).result_json)
            source_id = saved["sources"][0]["id"]
            db.delete(db.get(System, system))
            db.commit()
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        with patch.object(asset_router, "factory", return_value=self.Session), TestClient(app) as client:
            path = "/api/asset-qa/questions/" + posted["question_id"]
            result = client.get(path).json()["result"]
            self.assertEqual(result["source_state"], "deleted")
            self.assertEqual(result["answer"], saved["answer"])
            self.assertEqual(client.get(path + "/sources/" + source_id).json()["source_state"], "deleted")

    def test_shared_delete_fences_late_completion(self):
        conversation = self.conversation()
        posted = self.submit(conversation, {"client_request_id": "late-shared", "question": "主机有哪些？"})
        claimed = service.claim_question(self.Session)
        with self.Session() as db:
            question = db.get(AssetQuestion, posted["question_id"])
            question.status, question.execution_token = "cancelled", None
            db.commit()
        with self.Session() as db:
            service.delete_conversation(db, conversation["conversation_id"])
        service.finish_question(self.Session, claimed[0], claimed[1], {"answer": "late"}, {}, "succeeded")
        with self.Session() as db:
            self.assertIsNone(db.get(AssetConversation, conversation["conversation_id"]))
            self.assertIsNone(db.get(AssetQuestion, posted["question_id"]))

    def test_shared_old_candidate_is_readable_but_cannot_be_confirmed(self):
        self.seed()
        self.seed(name="乙系统")
        conversation = self.conversation()
        posted = self.submit(conversation, {"client_request_id": "candidate-before", "question": "10.252.10.11 Nginx启动命令是什么？"})
        AssetRuntime(self.Session).run_question(*service.claim_question(self.Session))
        with self.Session() as db:
            question = db.get(AssetQuestion, posted["question_id"])
            result = decode(question.result_json)
            candidate = result["ambiguities"][0]
            db.delete(db.get(System, candidate["system_id"]))
            db.commit()
        with self.Session() as db:
            snapshot = service.checked_result(db, db.get(AssetQuestion, posted["question_id"]))
            self.assertTrue(snapshot["ambiguities"])
            self.assertIn(snapshot["source_state"], ("changed", "deleted"))
        with self.assertRaises(HTTPException) as raised:
            self.submit(conversation, {"client_request_id": "candidate-after", "reply_to_question_id": posted["question_id"], "candidate_id": candidate["id"]})
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(raised.exception.detail["code"], "ASSET_CANDIDATE_EXPIRED")

    def test_shared_delete_and_submit_are_atomic(self):
        conversation = self.conversation()

        def remove():
            try:
                with self.Session() as db:
                    service.delete_conversation(db, conversation["conversation_id"])
                return 204
            except HTTPException as exc:
                return exc.status_code

        def post():
            try:
                self.submit(conversation, {"client_request_id": "race", "question": "查询"})
                return 202
            except HTTPException as exc:
                return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            removed = executor.submit(remove)
            posted = executor.submit(post)
            outcome = (removed.result(), posted.result())
        self.assertIn(outcome, {(204, 404), (409, 202)})


if __name__ == "__main__":
    unittest.main()
