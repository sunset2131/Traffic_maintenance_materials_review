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
from unittest.mock import MagicMock, patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from pipeline import ai_client, orchestrator
from services import process_control, process_worker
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
                   MATERIAL_CLASSIFICATION_ENABLED=False)
        new = {**old, "AI_MODEL": "new", "AI_BASE_URL": "https://new.invalid/v1", "AI_TIMEOUT": 45,
               "AI_REASONING_EFFORT": "high", "MATERIAL_CLASSIFICATION_ENABLED": True}
        self.values = old
        calls = queue.Queue()
        done = threading.Event()
        first_claimed = threading.Event()
        resume = threading.Event()
        task_ids = iter([1, 2])

        def create(**kwargs):
            calls.put((config.setting("AI_BASE_URL"), config.setting("AI_TIMEOUT"),
                       config.setting("MATERIAL_CLASSIFICATION_ENABLED"), kwargs))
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

    def test_owned_worker_reads_and_closes_private_stdin(self):
        secret = "private-test-测试-key"
        self.values = {"AI_API_KEY": secret, "MATERIAL_CLASSIFICATION_ENABLED": False}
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
        setting('MATERIAL_CLASSIFICATION_ENABLED'),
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
