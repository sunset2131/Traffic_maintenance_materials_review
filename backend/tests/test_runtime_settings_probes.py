import json
import os
import smtplib
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import create_autospec, patch

import httpcore
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.runtime_settings import boundary, probes


class RuntimeSettingsProbeTests(unittest.TestCase):
    def setUp(self):
        self.mail_values = {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": 465,
            "SMTP_FROM": "sender@example.test",
            "SMTP_USERNAME": "test-user",
            "SMTP_PASSWORD": "test-secret",
            "SMTP_TIMEOUT": 30,
            "NOTIFICATION_ENABLED": False,
        }
        self.review_values = {
            "AI_BASE_URL": "https://review.example.test/v1/",
            "AI_API_KEY": "review-test-key",
            "AI_MODEL": "review-test-model",
            "AI_THINKING_TYPE": "enabled",
            "AI_REASONING_EFFORT": "low",
            "AI_TIMEOUT": 9,
            "AI_TOTAL_TIMEOUT": 3,
        }
        self.enterContext(patch.dict(os.environ, {
            "SETTINGS_TEST_RECIPIENTS": "allowed@example.test, backup@example.test",
            "SETTINGS_ALLOWED_TARGETS": "unused.example.test:443",
        }))
        self.enterContext(patch.object(probes, "_last_started", {}))
        self.enterContext(patch.object(boundary, "_BOOTSTRAP_TARGETS", {}))
        self.dns = self.enterContext(patch.object(
            boundary.socket, "getaddrinfo",
            return_value=[(2, 1, 6, "", ("192.0.2.2", 0))],
        ))
        self.smtp = self.enterContext(patch.object(smtplib, "SMTP_SSL"))
        self.smtp.return_value.connect.return_value = 220, b"OK"

    def test_default_smtp_probe_connects_to_validated_ip_and_authenticates(self):
        result = probes.probe("mail", self.mail_values)
        self.assertEqual(result["status"], "ok")
        smtp = self.smtp.return_value
        self.dns.assert_called_once_with("smtp.example.test", 465, type=boundary.socket.SOCK_STREAM)
        smtp.connect.assert_called_once_with("192.0.2.2", 465)
        self.assertEqual(smtp._host, "smtp.example.test")
        self.assertTrue(self.smtp.call_args.kwargs["context"].check_hostname)
        self.assertEqual(self.smtp.call_args.kwargs["timeout"], 10)
        smtp.login.assert_called_once_with("test-user", "test-secret")
        smtp.send_message.assert_not_called()
        self.assertEqual(probes.probe("notifications", self.mail_values)["status"], "rate_limited")
        self.smtp.assert_called_once()

    def test_smtp_delivery_requires_an_explicit_allowed_address(self):
        for recipient in ("", "other@example.test", "Allowed <allowed@example.test>", "allowed@example.test\r\n"):
            with self.subTest(recipient=recipient):
                result = probes.probe("mail", self.mail_values, recipient)
                self.assertEqual(result["status"], "invalid_recipient")
        self.smtp.assert_not_called()
        self.dns.assert_not_called()

        result = probes.probe("notifications", self.mail_values, "Allowed@example.test")
        self.assertEqual(result["status"], "ok")
        call = self.smtp.return_value.send_message.call_args
        self.assertEqual(call.args[0]["To"], "Allowed@example.test")
        self.assertEqual(call.kwargs["to_addrs"], ["Allowed@example.test"])
        self.assertNotIn("test-secret", call.args[0].get_content())

    def test_invalid_smtp_port_is_rejected_before_opening_session(self):
        self.mail_values["SMTP_PORT"] = 65536
        result = probes.probe("mail", self.mail_values)
        self.assertEqual(result["status"], "invalid_target")
        self.dns.assert_not_called()
        self.smtp.assert_not_called()

    def test_smtp_auth_error_and_timeout_are_sanitized(self):
        self.smtp.return_value.login.side_effect = smtplib.SMTPAuthenticationError(535, b"test-secret")
        result = probes.probe("mail", self.mail_values)
        self.assertEqual(result["status"], "auth_failed")
        self.assertNotIn("test-secret", result["message"])
        self.smtp.return_value.send_message.assert_not_called()

        probes._last_started.clear()
        self.smtp.return_value.connect.side_effect = TimeoutError("test-secret")
        result = probes.probe("mail", self.mail_values)
        self.assertEqual(result["status"], "timeout")
        self.assertNotIn("test-secret", result["message"])

    def test_fixed_probe_verifies_value_and_sanitizes_errors(self):
        from types import SimpleNamespace
        from services.aios_client import ModelRequestError
        for content, status in [('{"sum":42}', "ok"), ('{"sum":42.0}', "failed"),
                                ('{"sum":41}', "failed"), ('private-answer', "failed"),
                                (ModelRequestError("BUDGET_EXHAUSTED"), "timeout"),
                                (ModelRequestError("INTERNAL_AUTH"), "failed")]:
            probes._last_started.clear()
            answer = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
            with patch("pipeline.ai_client.create_chat_completion", return_value=answer,
                       side_effect=content if isinstance(content, Exception) else None) as send:
                before = time.monotonic()
                result = probes.probe("review_ai", self.review_values)
                self.assertLessEqual(before + 20, send.call_args.kwargs["deadline"])
                self.assertLessEqual(send.call_args.kwargs["deadline"], time.monotonic() + 20)
                self.assertEqual(result["status"], status)
                self.assertEqual(probes.aios_status()["last_probe"]["status"], status)
                self.assertTrue(probes.aios_status()["last_probe"]["checked_at"])
                self.assertNotIn("private-answer", str(result))
                self.assertEqual(send.call_args.kwargs["purpose"], "probe")
                self.assertNotIn("review-test-key", str(send.call_args))
                self.assertEqual(probes.probe("review_ai", {})["status"], "rate_limited")
                send.assert_called_once()
