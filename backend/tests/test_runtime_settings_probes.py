import json
import os
import smtplib
import sys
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

    def fake_ai_client(self, handler):
        return self.enterContext(patch.object(
            boundary, "ai_http_client", side_effect=lambda endpoint: httpx.Client(
                transport=httpx.MockTransport(handler), follow_redirects=True,
            )
        ))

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

    def test_each_ai_group_uses_its_own_model_prompt_credentials_and_limits(self):
        requests = []

        def reply(request):
            requests.append(request)
            return httpx.Response(
                200, stream=httpx.ByteStream(b'{"choices":[{"message":{"content":"OK"}}]}')
            )

        client = self.fake_ai_client(reply)
        asset_values = {
            "ASSET_QA_AI_BASE_URL": "https://assets.example.test/v1",
            "ASSET_QA_AI_API_KEY": "asset-test-key",
            "ASSET_QA_AI_MODEL": "asset-test-model",
            "ASSET_QA_AI_THINKING_TYPE": "disabled",
            "ASSET_QA_AI_REQUEST_TIMEOUT_SECONDS": 12,
        }
        self.assertEqual(probes.probe("review_ai", self.review_values)["status"], "ok")
        self.assertEqual(probes.probe("asset_qa", {**self.review_values, **asset_values})["status"], "ok")

        review, asset = requests
        self.assertEqual(str(review.url), "https://review.example.test/v1/chat/completions")
        self.assertEqual(str(asset.url), "https://assets.example.test/v1/chat/completions")
        self.assertEqual(review.headers["Authorization"], "Bearer review-test-key")
        self.assertEqual(asset.headers["Authorization"], "Bearer asset-test-key")
        self.assertNotIn("x-opencode-session", review.headers)
        self.assertNotIn("x-opencode-session", asset.headers)
        review_body = json.loads(review.content)
        asset_body = json.loads(asset.content)
        self.assertEqual(review_body["messages"], [{"role": "user", "content": "Reply with OK."}])
        self.assertEqual(asset_body["messages"], review_body["messages"])
        self.assertEqual(review_body["model"], "review-test-model")
        self.assertEqual(asset_body["model"], "asset-test-model")
        self.assertEqual(review_body["thinking"], {"type": "enabled"})
        self.assertEqual(review_body["reasoning_effort"], "low")
        self.assertEqual(asset_body["thinking"], {"type": "disabled"})
        self.assertNotIn("reasoning_effort", asset_body)
        self.assertEqual(review.extensions["timeout"]["read"], 3)
        self.assertEqual(asset.extensions["timeout"]["read"], 10)
        self.assertEqual(client.call_args.args[0], boundary.Endpoint("assets.example.test", 443, "192.0.2.2"))

    def test_opencode_go_probe_sends_session_and_reports_payment_required(self):
        def reply(request):
            self.assertEqual(request.headers["User-Agent"], "RegulatoryReview/1.0")
            self.assertRegex(request.headers["x-opencode-session"], r"^[0-9a-f]{32}$")
            return httpx.Response(402, text="private upstream billing details")

        self.fake_ai_client(reply)
        result = probes.probe("review_ai", {
            **self.review_values,
            "AI_BASE_URL": "https://opencode.ai/inference/go/openai/v1/",
        })
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("账户余额", result["message"])
        self.assertNotIn("private upstream", result["message"])

    def test_ai_rejects_disallowed_protocol_and_never_follows_redirects(self):
        targets = []

        def redirect(request):
            targets.append(str(request.url))
            return httpx.Response(307, headers={"Location": "https://unapproved.example.test/chat"})

        client = self.fake_ai_client(redirect)
        result = probes.probe("review_ai", {**self.review_values, "AI_BASE_URL": "http://review.example.test/v1"})
        self.assertEqual(result["status"], "invalid_target")
        client.assert_not_called()
        probes._last_started.clear()
        self.assertEqual(probes.probe("review_ai", self.review_values)["status"], "unavailable")
        self.assertEqual(targets, ["https://review.example.test/v1/chat/completions"])

    def test_ai_uses_pinned_ip_and_keeps_hostname_for_tls(self):
        stream = create_autospec(httpcore.NetworkStream, instance=True)
        stream.start_tls.return_value = stream
        stream.get_extra_info.return_value = None
        body = b'{"choices":[{"message":{"content":"OK"}}]}'
        stream.read.return_value = (
            b"HTTP/1.1 200 server-controlled status\r\nContent-Length: "
            + str(len(body)).encode("ascii") + b"\r\n\r\n" + body
        )
        with (
            patch.object(httpcore.SyncBackend, "connect_tcp", return_value=stream) as connect,
            patch.object(probes, "time") as clock,
        ):
            clock.monotonic.return_value = 0
            with self.assertNoLogs("httpcore", level="DEBUG"):
                result = probes.probe("review_ai", self.review_values)
        self.assertEqual(result["status"], "ok")
        self.dns.assert_called_once_with("review.example.test", 443, type=boundary.socket.SOCK_STREAM)
        self.assertEqual(connect.call_args.args[:2], ("192.0.2.2", 443))
        self.assertEqual(stream.start_tls.call_args.kwargs["server_hostname"], "review.example.test")
        self.assertTrue(stream.start_tls.call_args.kwargs["ssl_context"].check_hostname)

    def test_ai_probe_never_returns_remote_error_content(self):
        def reject(request):
            return httpx.Response(
                401, text="review-test-key and remote details",
                extensions={"reason_phrase": b"review-test-key"},
            )

        self.fake_ai_client(reject)
        with self.assertNoLogs("httpx", level="DEBUG"):
            result = probes.probe("review_ai", self.review_values)
        self.assertEqual(result["status"], "auth_failed")
        self.assertNotIn("review-test-key", result["message"])
        self.assertNotIn("remote details", result["message"])
        self.assertEqual(probes.probe("deployment", self.review_values)["status"], "unsupported")

    def test_ai_probe_timeout_releases_admission_and_can_retry(self):
        def reply(request):
            if reply.fail:
                raise httpx.ReadTimeout("review-test-key")
            return httpx.Response(200, stream=httpx.ByteStream(b'{"choices":[{"message":{"content":"OK"}}]}'))

        reply.fail = True
        self.fake_ai_client(reply)
        with patch.object(probes, "_MIN_INTERVAL", 0):
            result = probes.probe("review_ai", self.review_values)
            self.assertEqual(result["status"], "timeout")
            self.assertNotIn("review-test-key", result["message"])
            reply.fail = False
            self.assertEqual(probes.probe("review_ai", self.review_values)["status"], "ok")


if __name__ == "__main__":
    unittest.main()
