import hashlib
import json
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from db.models import AssetQuestion, Base
from pipeline import ai_client, orchestrator
from services import asset_qa_service, process_control, process_worker
from services.asset_runtime import AssetRuntime
from services.review_task_manager import ReviewTaskManager
from services.runtime_settings import boundary


class RuntimeSettingsAITest(unittest.TestCase):
    def setUp(self):
        self.values = {}
        config.configure_settings_provider(lambda: self.values)
        self.addCleanup(config.configure_settings_provider, None)
        ai_client.reset_runtime_state()
        self.addCleanup(ai_client.reset_runtime_state)
        process_control.start_process_runtime()

    def test_review_claim_snapshots_reach_threads_and_format_retry(self):
        old = dict(AI_MODEL="old", AI_BASE_URL="https://old.invalid/v1", AI_TIMEOUT=17,
                   AI_REASONING_EFFORT="low", AI_THINKING_TYPE="enabled", REVIEW_ITEM_CONCURRENCY=2,
                   MATERIAL_PRIVACY_REDACTION_ENABLED=False)
        new = {**old, "AI_MODEL": "new", "AI_BASE_URL": "https://new.invalid/v1", "AI_TIMEOUT": 45,
               "AI_REASONING_EFFORT": "high", "MATERIAL_PRIVACY_REDACTION_ENABLED": True}
        self.values = old
        calls = queue.Queue()
        done = threading.Event()
        first_claimed = threading.Event()
        resume = threading.Event()
        task_ids = iter([1, 2])

        def create(**kwargs):
            calls.put((config.setting("AI_BASE_URL"), config.setting("AI_TIMEOUT"),
                       config.setting("MATERIAL_PRIVACY_REDACTION_ENABLED"), kwargs))
            if kwargs["model"] == "old" and "response_format" in kwargs:
                raise ValueError("response_format unsupported")
            return kwargs["model"]

        def review_item(item, synonyms, index):
            return ai_client.create_chat_completion(messages=[], json_object=item["structured"]), [], []

        def run_task(factory, task_id, **kwargs):
            if task_id == 1:
                first_claimed.set()
                resume.wait(10)
            orchestrator._run_check_items([{"structured": True}, {"structured": False}], {})
            if task_id == 2:
                done.set()

        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        manager = ReviewTaskManager(None, task_runner=run_task)
        with patch.object(ai_client, "get_client", return_value=client), \
                patch.object(orchestrator, "_review_one_item", side_effect=review_item), \
                patch("services.review_task_manager.claim_next_task", side_effect=lambda _: next(task_ids, None)):
            manager.start()
            try:
                self.assertTrue(first_claimed.wait(10))
                self.values = new
                resume.set()
                self.assertTrue(done.wait(10))
            finally:
                resume.set()
                manager.stop(wait=True)

        observed = [calls.get_nowait() for _ in range(calls.qsize())]
        self.assertCountEqual(
            [(url, timeout, office, request["model"], request["extra_body"]["reasoning_effort"], "response_format" in request)
             for url, timeout, office, request in observed],
            [
                (old["AI_BASE_URL"], 17, False, "old", "low", True),
                (old["AI_BASE_URL"], 17, False, "old", "low", False),
                (old["AI_BASE_URL"], 17, False, "old", "low", False),
                (new["AI_BASE_URL"], 45, True, "new", "high", True),
                (new["AI_BASE_URL"], 45, True, "new", "high", False),
            ],
        )

    def test_qa_dispatch_resizes_and_preserves_claimed_deadlines(self):
        self.values = {"ASSET_QA_AI_CONCURRENCY": 2, "ASSET_QA_ANSWER_TIMEOUT_SECONDS": 30, "ASSET_QA_AI_MODEL": "old"}
        started = queue.Queue()
        release = {name: threading.Event() for name in "abcde"}

        def answer(factory, request, context, deadline, cancelled):
            name = request["question"]
            started.put((name, config.setting("ASSET_QA_AI_MODEL"), config.setting("ASSET_QA_ANSWER_TIMEOUT_SECONDS")))
            release[name].wait(10)
            return {"answer": name}, {}, "succeeded"

        with tempfile.TemporaryDirectory() as temporary:
            engine = create_engine("sqlite:///" + (Path(temporary) / "qa.db").as_posix())
            try:
                Base.metadata.create_all(engine)
                factory = sessionmaker(engine)
                with factory() as db:
                    for name in release:
                        conversation = asset_qa_service.create_conversation(db, {})
                        asset_qa_service.submit_question(db, conversation["conversation_id"], conversation["access_token"],
                                                         {"question": name, "client_request_id": name})
                runtime = AssetRuntime(factory)
                with patch("services.asset_runtime.answer_question", side_effect=answer):
                    runtime.start()
                    try:
                        self.assertCountEqual([started.get(timeout=10), started.get(timeout=10)],
                                              [("a", "old", 30), ("b", "old", 30)])
                        self.values = {"ASSET_QA_AI_CONCURRENCY": 1, "ASSET_QA_ANSWER_TIMEOUT_SECONDS": 1, "ASSET_QA_AI_MODEL": "new"}
                        with self.assertRaises(queue.Empty):
                            started.get(timeout=1.3)
                        release["a"].set()
                        with self.assertRaises(queue.Empty):
                            started.get(timeout=0.7)
                        release["b"].set()
                        self.assertEqual(started.get(timeout=10), ("c", "new", 1))
                        self.values = {**self.values, "ASSET_QA_AI_CONCURRENCY": 3, "ASSET_QA_ANSWER_TIMEOUT_SECONDS": 30}
                        self.assertCountEqual([started.get(timeout=10), started.get(timeout=10)],
                                              [("d", "new", 30), ("e", "new", 30)])
                        with factory() as db:
                            rows = {row.client_request_id: row.status for row in db.query(AssetQuestion)}
                        self.assertEqual((rows["a"], rows["b"]), ("succeeded", "succeeded"))
                    finally:
                        for event in release.values():
                            event.set()
                        runtime.stop(wait=True)
            finally:
                engine.dispose()

    def test_owned_worker_reads_and_closes_private_stdin(self):
        secret = "private-test-测试-key"
        self.values = {"AI_API_KEY": secret, "MATERIAL_PRIVACY_REDACTION_ENABLED": False}
        launch = subprocess.Popen
        command_seen = []
        child_code = """
import hashlib, json, os, sys
from pathlib import Path
from services import process_worker
def check(operation, path):
    from config import setting
    from services.runtime_settings.boundary import capture_bootstrap_targets
    Path(path).write_text(json.dumps([
        hashlib.sha256(setting('AI_API_KEY').encode()).hexdigest(),
        setting('MATERIAL_PRIVACY_REDACTION_ENABLED'),
        sys.stdin.buffer.closed,
        os.environ.get('AI_API_KEY') == setting('AI_API_KEY'),
        capture_bootstrap_targets(),
    ]))
process_worker._run = check
process_worker.main()
"""

        def spawn(command, **kwargs):
            command_seen.extend(command)
            return launch([command[0], "-B", "-c", child_code, *command[4:]], **kwargs)

        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(boundary, "_BOOTSTRAP_TARGETS", None), \
                patch.dict("os.environ", {"AI_BASE_URL": "https://inherited.invalid/v1"}), \
                patch.object(process_control.subprocess, "Popen", side_effect=spawn):
            boundary.configure_bootstrap_targets({"AI_BASE_URL": "https://baseline.invalid/v1"})
            output = Path(temporary) / "result.json"
            with process_control.OwnedProcess("test", [str(output)]) as process:
                self.assertEqual(process.wait(10), 0)
            self.assertEqual(
                json.loads(output.read_text()),
                [hashlib.sha256(secret.encode()).hexdigest(), False, True, False, {"AI_BASE_URL": ["baseline.invalid", 443, "https"]}],
            )
        self.assertNotIn(secret, " ".join(command_seen))

    def test_stalled_stdin_transfer_reaps_owned_process(self):
        launch = subprocess.Popen
        children = []
        before = set(process_control._processes)

        def spawn(command, **kwargs):
            child = launch([command[0], "-c", "import time; time.sleep(30)"], **kwargs)
            children.append(child)
            return child

        with patch.object(process_control.subprocess, "Popen", side_effect=spawn):
            with self.assertRaises(TimeoutError):
                process_control.OwnedProcess("test", [], settings={"padding": "x" * 2_000_000}, input_timeout=0.2)
        self.assertIsNotNone(children[0].poll())
        self.assertEqual(process_control._processes, before)

    def test_review_worker_terminates_at_claimed_timeout(self):
        self.values = {"REVIEW_TASK_TIMEOUT": 2}
        manager = ReviewTaskManager(None)
        child = MagicMock()
        child.__enter__.return_value = child
        child.poll.return_value = None

        def launch(*args, **kwargs):
            self.values = {"REVIEW_TASK_TIMEOUT": 90}
            self.assertEqual(config.setting("REVIEW_TASK_TIMEOUT"), 2)
            self.assertEqual(kwargs["input_timeout"], 2)
            return child

        with patch("services.review_task_manager.OwnedProcess", side_effect=launch), \
                patch("services.review_task_manager.mark_task_failed") as mark_failed, \
                patch("services.review_task_manager.time.monotonic", side_effect=[0, 3]), \
                patch.object(manager._stopping, "wait", return_value=False):
            manager._run_process(12)
        child.terminate.assert_called_once_with()
        self.assertEqual(mark_failed.call_args.args[:3], (None, 12, "REVIEW_TASK_TIMEOUT"))

    def test_direct_review_client_is_lazy_and_uses_pinned_transport(self):
        url = "https://review.invalid/v1"
        self.values = {"AI_BASE_URL": url, "AI_API_KEY": "review-test-key", "AI_TIMEOUT": 17}
        with patch.object(ai_client, "build_openai_client") as build, \
                patch("services.ai_execution.execute_model_request", return_value="worker-result"):
            self.assertEqual(ai_client.create_chat_completion(messages=[]), "worker-result")
            build.assert_not_called()
        requests = []

        def reply(request):
            requests.append(request)
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        endpoint = boundary.Endpoint("review.invalid", 443, "192.0.2.1")
        with httpx.Client(transport=httpx.MockTransport(reply), trust_env=False) as http_client, \
                patch.object(boundary, "validate_target", return_value=endpoint) as validate, \
                patch.object(boundary, "ai_http_client", return_value=http_client) as make_transport:
            response = ai_client.get_client().chat.completions.create(model="direct-review", messages=[])
            self.assertEqual(response.choices[0].message.content, "ok")
            validate.assert_called_once_with("AI_BASE_URL", url)
            make_transport.assert_called_once_with(endpoint)
        request, = requests
        self.assertEqual(str(request.url), url + "/chat/completions")
        self.assertEqual(request.headers["Authorization"], "Bearer review-test-key")
        self.assertEqual(request.extensions["timeout"]["read"], 17)
        self.assertEqual(json.loads(request.content)["model"], "direct-review")

    def test_managed_worker_uses_real_openai_constructor_with_retries_disabled(self):
        url = "https://qa.invalid/v1"
        self.values = {"ASSET_QA_AI_API_KEY": "qa-test-key", "ASSET_QA_AI_BASE_URL": url, "ASSET_QA_AI_MODEL": "qa"}
        requests = []

        def reply(request):
            requests.append(request)
            return httpx.Response(503, json={"error": {"message": "qa-test-key"}})

        with tempfile.TemporaryDirectory() as temporary, \
                httpx.Client(transport=httpx.MockTransport(reply), trust_env=False) as http_client, \
                patch.object(boundary, "validate_target", return_value=boundary.Endpoint("qa.invalid", 443, "192.0.2.1")), \
                patch.object(boundary, "ai_http_client", return_value=http_client), \
                patch.dict("os.environ", {"ASSET_QA_WORKER_TIMEOUT": "4.5"}), \
                config.settings_scope():
            source = Path(temporary) / "request.json"
            output = Path(temporary) / "response.json"
            source.write_text('{"model":"qa","messages":[]}')
            process_worker._run("asset-qa-ai", str(source), str(output))
            self.assertEqual(json.loads(output.read_text()), {"error_type": "InternalServerError", "status_code": 503})
        request, = requests
        self.assertEqual(str(request.url), url + "/chat/completions")
        self.assertEqual(request.headers["Authorization"], "Bearer qa-test-key")
        self.assertEqual(request.extensions["timeout"]["read"], 4.5)
        self.assertEqual(json.loads(request.content)["model"], "qa")

    def test_review_worker_sends_opencode_go_session_headers(self):
        url = "https://opencode.ai/inference/go/openai/v1"
        self.values = {"AI_API_KEY": "go-test-key", "AI_BASE_URL": url}
        requests = []

        def reply(request):
            requests.append(request)
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        with tempfile.TemporaryDirectory() as temporary, \
                httpx.Client(transport=httpx.MockTransport(reply), trust_env=False) as http_client, \
                patch.object(boundary, "validate_target", return_value=boundary.Endpoint("opencode.ai", 443, "192.0.2.1")), \
                patch.object(boundary, "ai_http_client", return_value=http_client), \
                config.settings_scope():
            source = Path(temporary) / "request.json"
            output = Path(temporary) / "response.json"
            source.write_text('{"model":"glm-5.3-flash","messages":[]}')
            process_worker._run("ai", str(source), str(output))
            self.assertEqual(json.loads(output.read_text())["response"]["choices"][0]["message"]["content"], "ok")

        request, = requests
        self.assertEqual(str(request.url), url + "/chat/completions")
        self.assertEqual(request.headers["Authorization"], "Bearer go-test-key")
        self.assertEqual(request.headers["User-Agent"], "RegulatoryReview/1.0")
        self.assertRegex(request.headers["x-opencode-session"], r"^[0-9a-f]{32}$")

    def test_managed_worker_uses_pinned_transport_and_sanitizes_errors(self):
        secret = "test-key-from-runtime"
        url = "https://qa.invalid/v1"
        self.values = {"ASSET_QA_AI_API_KEY": secret, "ASSET_QA_AI_BASE_URL": url, "ASSET_QA_AI_MODEL": "qa"}
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "request.json"
            output = Path(temporary) / "response.json"
            source.write_text('{"model":"qa"}')
            client = Mock()
            client.chat.completions.create.side_effect = RuntimeError(secret)
            response = MagicMock()
            response.__enter__.return_value = client
            transport = Mock()
            endpoint = object()
            with patch.object(ai_client, "OpenAI", return_value=response) as sdk, \
                    patch("services.runtime_settings.boundary.validate_target", return_value=endpoint) as validate, \
                    patch("services.runtime_settings.boundary.ai_http_client", return_value=transport) as http_client, \
                    patch.dict("os.environ", {"ASSET_QA_WORKER_TIMEOUT": "4.5"}):
                with config.settings_scope():
                    process_worker._run("asset-qa-ai", str(source), str(output))
            validate.assert_called_once_with("ASSET_QA_AI_BASE_URL", url)
            http_client.assert_called_once_with(endpoint)
            sdk.assert_called_once_with(api_key=secret, base_url=url, timeout=4.5, max_retries=0, http_client=transport)
            client.chat.completions.create.assert_called_once_with(model="qa")
            self.assertEqual(json.loads(output.read_text()), {"error_type": "RuntimeError", "status_code": None})
