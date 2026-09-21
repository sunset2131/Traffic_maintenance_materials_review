import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import ai_client


class _FakeTimeoutError(Exception):
    pass


class _FakeRateLimitError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.status_code = 429


class _FakeBadRequestError(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


def _response(content="{}"):
    message = type("Message", (), {"content": content})()
    choice = type("Choice", (), {"message": message})()
    return type("Response", (), {"choices": [choice]})()


class _FakeClient:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.handler(kwargs)


class AiClientTests(unittest.TestCase):
    def setUp(self):
        ai_client.reset_runtime_state()

    def tearDown(self):
        ai_client.reset_runtime_state()

    def test_json_object_unsupported_is_cached_and_not_retried(self):
        def handler(kwargs):
            if kwargs.get("response_format") == {"type": "json_object"}:
                raise _FakeBadRequestError("invalid parameter: response_format")
            return _response('{"ok": true}')

        client = _FakeClient(handler)
        with patch.object(ai_client, "get_client", return_value=client):
            first = ai_client.create_chat_completion(
                messages=[{"role": "user", "content": "a"}],
                json_object=True,
            )
            second = ai_client.create_chat_completion(
                messages=[{"role": "user", "content": "b"}],
                json_object=True,
            )

        self.assertEqual(first.choices[0].message.content, '{"ok": true}')
        self.assertEqual(second.choices[0].message.content, '{"ok": true}')
        self.assertFalse(ai_client.json_object_supported())
        self.assertEqual(len(client.calls), 3)
        self.assertEqual(client.calls[0].get("response_format"), {"type": "json_object"})
        self.assertNotIn("response_format", client.calls[1])
        self.assertNotIn("response_format", client.calls[2])

    def test_json_object_supported_is_cached(self):
        client = _FakeClient(lambda _kwargs: _response('{"ok": true}'))
        with patch.object(ai_client, "get_client", return_value=client):
            ai_client.create_chat_completion(
                messages=[{"role": "user", "content": "a"}],
                json_object=True,
            )
            ai_client.create_chat_completion(
                messages=[{"role": "user", "content": "b"}],
                json_object=True,
            )

        self.assertTrue(ai_client.json_object_supported())
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(client.calls[0].get("response_format"), {"type": "json_object"})
        self.assertEqual(client.calls[1].get("response_format"), {"type": "json_object"})

    def test_timeout_does_not_disable_json_object_or_double_call(self):
        def handler(_kwargs):
            raise _FakeTimeoutError("Request timed out")

        client = _FakeClient(handler)
        with patch.object(ai_client, "get_client", return_value=client):
            with self.assertRaises(_FakeTimeoutError):
                ai_client.create_chat_completion(
                    messages=[{"role": "user", "content": "a"}],
                    json_object=True,
                )

        self.assertIsNone(ai_client.json_object_supported())
        self.assertEqual(len(client.calls), 1)

    def test_rate_limit_does_not_disable_json_object(self):
        def handler(_kwargs):
            raise _FakeRateLimitError("rate limited")

        client = _FakeClient(handler)
        with patch.object(ai_client, "get_client", return_value=client):
            with self.assertRaises(_FakeRateLimitError):
                ai_client.create_chat_completion(
                    messages=[{"role": "user", "content": "a"}],
                    json_object=True,
                )

        self.assertIsNone(ai_client.json_object_supported())
        self.assertEqual(len(client.calls), 1)
