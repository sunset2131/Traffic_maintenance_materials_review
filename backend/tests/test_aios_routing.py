"""All network observations in this file use synthetic data and loopback only."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from services import aios_client as client


def success(content='{"ok":true}'):
    return dict(id="chatcmpl-test", created=10, object="chat.completion", model="aios",
                choices=[dict(index=0, finish_reason="stop", message=dict(role="assistant", content=content))])


def test_routes(monkeypatch):
    hits = []

    class Sink(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(1)
            self.send_response(200)
            self.end_headers()

        do_POST = do_GET

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Sink) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            target = f"http://127.0.0.1:{server.server_port}"
            assert httpx.get(target, trust_env=False).status_code == 200 and hits == [1]
            hits.clear()
            for name in ["AI_BASE_URL", "HANDOVER_PROFILE_AI_BASE_URL", "AIOS_HOST", "HTTP_PROXY"]:
                monkeypatch.setenv(name, target)
            seen = []

            def check(request):
                assert str(request.url) == "http://aios-adapter:8000/v1/chat/completions"
                assert request.headers["authorization"] == "Bearer " + "a" * 64
                assert 0 < int(request.headers["x-timeout-ms"]) <= 5000
                assert json.loads(request.content) == dict(messages=messages, stream=False, model="aios")
                seen.append(request.headers["x-ai-purpose"])
                return httpx.Response(200, json=success())

            messages = [dict(role="user", content="synthetic")]
            for p in sorted(client.PURPOSES):
                assert client.send(messages, p, time.monotonic()+5, "a"*64,
                                   transport=httpx.MockTransport(check))["model"] == "aios"
            assert sorted(seen) == sorted(["classification", "extract", "scoring", "asset_summary",
                                           "milestone_summary", "handover_prefill", "probe"])
            assert not hits
        finally:
            server.shutdown()
            worker.join()
