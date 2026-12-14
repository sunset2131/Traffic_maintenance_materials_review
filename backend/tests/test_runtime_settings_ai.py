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
        process_control.start_process_runtime()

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
        setting('AI_API_KEY'),
        setting('MATERIAL_CLASSIFICATION_ENABLED'),
        sys.stdin.buffer.closed,
        any(k in os.environ for k in ('AI_API_KEY', 'AIOS_CLIENT_KEY', 'AIOS_SDK_API_KEY', 'AI_BASE_URL')),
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
            envfile = Path(temporary) / ".env"
            envfile.write_text("AI_API_KEY=obsolete\nAIOS_SDK_API_KEY=secret\nAIOS_CLIENT_KEY=internal\n")
            with process_control.OwnedProcess("test", [str(output)],
                    env={"PLATFORM_ENV_FILE":str(envfile), "AIOS_SDK_API_KEY":secret}) as process:
                self.assertEqual(process.wait(10), 0)
            self.assertEqual(
                json.loads(output.read_text()),
                [None, False, True, False, {}],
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
