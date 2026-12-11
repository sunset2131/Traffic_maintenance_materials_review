"""Exercise admission with real HTTP connections, processes, and threads."""

import asyncio
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from test_document_service_client import client, error, paragraph, parsed, response, service, values
from settings_router import _run_document_probe


RESULT = parsed("docx", "value", [paragraph("value", block_index=1)])


@pytest.fixture(autouse=True)
def upload_directory(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    monkeypatch.setattr(client.config, "UPLOAD_DIR", uploads)
    return uploads


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "material.docx"
    path.write_bytes(b"first document")
    return path


_PARSE_PROCESS = """
import json
import logging
import sys
from pathlib import Path

from services import document_service_client as client

source, queued = map(Path, sys.argv[1:])
try_lock = client._try_request_lock

def signal_queue(fd):
    acquired = try_lock(fd)
    if not acquired and not queued.exists():
        queued.touch()
    return acquired

client._try_request_lock = signal_queue
logging.basicConfig(level=logging.INFO)
print(json.dumps(client.parse_document(source, values=json.load(sys.stdin), remaining_budget=20)))
"""


@contextmanager
def parse_process(source, settings, queued):
    with subprocess.Popen(
        [sys.executable, "-B", "-c", _PARSE_PROCESS, str(source), str(queued)],
        cwd=client.config.BACKEND_DIR, env={**os.environ, "UPLOAD_DIR": str(client.config.UPLOAD_DIR)},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
    ) as process:
        try:
            with process.stdin as stream:
                json.dump(settings, stream)
            yield process
        finally:
            if process.poll() is None:
                process.kill()


def wait_for_queue(queued, process):
    deadline = time.monotonic() + 10
    while not queued.is_file() and process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert queued.is_file()


def check_process(process, *, queued):
    code = process.wait(timeout=10)
    log = process.stderr.read()
    assert code == 0, log
    assert json.load(process.stdout) == RESULT
    assert f"queued={int(queued)} " in log
    assert "upstream_retries=0 " in log


def held_reply(entered, release):
    def send(handler):
        entered.set()
        assert release.wait(20)
        status, body, headers = response(RESULT)
        handler.send_response(status)
        for key, value in headers.items():
            handler.send_header(key, value)
        handler.end_headers()
        handler.wfile.write(body)

    return send


@pytest.mark.parametrize("cancel", [None, "holder", "waiter"])
def test_processes_share_one_target_and_release_when_killed(source, tmp_path, cancel):
    entered, release = Event(), Event()
    queued = tmp_path / "queued"
    with service(held_reply(entered, release), response(RESULT)) as (url, requests):
        try:
            with parse_process(source, values(url), tmp_path / "holder") as holder:
                assert entered.wait(10)
                with parse_process(source, values(url + "/", "rotated-test-token"), queued) as waiter:
                    wait_for_queue(queued, waiter)
                    assert len(requests) == 1
                    if cancel is None:
                        with service(response(RESULT)) as (other_url, _):
                            while client._request_lock_path(other_url) == client._request_lock_path(url):
                                other_url += "/other"
                            assert client.parse_document(source, values=values(other_url), remaining_budget=2) == RESULT
                        release.set()
                        check_process(holder, queued=False)
                        check_process(waiter, queued=True)
                    elif cancel == "holder":
                        holder.kill()
                        assert holder.wait(timeout=5) != 0
                        check_process(waiter, queued=True)
                    else:
                        waiter.kill()
                        assert waiter.wait(timeout=5) != 0
                        next_queue = tmp_path / "next-queued"
                        with parse_process(source, values(url), next_queue) as follower:
                            wait_for_queue(next_queue, follower)
                            assert len(requests) == 1
                            release.set()
                            check_process(holder, queued=False)
                            check_process(follower, queued=True)
        finally:
            release.set()
    assert len(requests) == 2


def test_preview_and_probe_timeout_without_releasing_thread_holder(source, monkeypatch, caplog):
    entered, release = Event(), Event()
    monkeypatch.setattr(client, "PROBE_BUDGET", 0.2)
    caplog.set_level("INFO", logger=client.__name__)
    with service(held_reply(entered, release)) as (url, requests), ThreadPoolExecutor() as executor:
        settings = values(url)
        holder = executor.submit(client.parse_document, source, values=settings)
        try:
            assert entered.wait(5)
            started = time.monotonic()
            with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_TIMEOUT") as raised:
                client.preview_pdf(source, values=settings, remaining_budget=0.2)
            assert raised.value.request_id is None
            assert client.probe_document_service(settings)["status"] == "timeout"
            assert time.monotonic() - started < 1.5
            assert len(requests) == 1
            assert not holder.done()
        finally:
            release.set()
        assert holder.result(timeout=5) == RESULT
    assert sum("queued=1 " in record.message and "upstream_retries=0 " in record.message for record in caplog.records) == 2


def test_disconnected_settings_probe_leaves_the_active_request_alone(source, monkeypatch, caplog):
    entered, release = Event(), Event()
    caplog.set_level("INFO", logger=client.__name__)

    async def disconnect_while_waiting(settings):
        waiting, disconnected = asyncio.Event(), asyncio.Event()
        try_lock = client._try_request_lock

        def signal_queue(fd):
            acquired = try_lock(fd)
            if not acquired:
                waiting.set()
            return acquired

        async def receive():
            await disconnected.wait()
            return {"type": "http.disconnect"}

        monkeypatch.setattr(client, "_try_request_lock", signal_queue)
        runtime = SimpleNamespace(document_probe_values=lambda _payload: settings)
        task = asyncio.create_task(_run_document_probe(
            "document_tools", {"probe": "document_service"}, "cancel-test", runtime, SimpleNamespace(receive=receive),
        ))
        await asyncio.wait_for(waiting.wait(), timeout=5)
        disconnected.set()
        assert (await asyncio.wait_for(task, timeout=1)).status_code == 204

    marker = client._PROBE_TEXT
    probe_result = response(parsed("docx", marker, [paragraph(marker, block_index=1)]))
    with service(held_reply(entered, release), response({"status": "ok"}), probe_result) as (url, requests), \
            ThreadPoolExecutor() as executor:
        settings = values(url)
        holder = executor.submit(client.parse_document, source, values=settings)
        try:
            assert entered.wait(5)
            asyncio.run(disconnect_while_waiting(settings))
            assert len(requests) == 1 and not holder.done()
        finally:
            release.set()
        assert holder.result(timeout=5) == RESULT
        assert client.probe_document_service(settings)["status"] == "ok"
    assert any("upstream_retries=0 result=cancelled" in record.message for record in caplog.records)


def test_failed_send_releases_admission(source, monkeypatch):
    handle_request = client.httpx.AsyncHTTPTransport.handle_async_request

    async def failed_send(transport, request):
        monkeypatch.setattr(client.httpx.AsyncHTTPTransport, "handle_async_request", handle_request)
        raise client.httpx.WriteError("private transport diagnostic", request=request)

    monkeypatch.setattr(client.httpx.AsyncHTTPTransport, "handle_async_request", failed_send)
    with service(response(RESULT)) as (url, requests):
        with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_UNREACHABLE"):
            client.parse_document(source, values=values(url))
        assert client.parse_document(source, values=values(url), remaining_budget=2) == RESULT
    assert len(requests) == 1


def test_external_busy_backoff_releases_the_slot_between_attempts(source, tmp_path, monkeypatch, caplog):
    backoff = Event()
    other = tmp_path / "other.docx"
    other.write_bytes(b"other document")
    caplog.set_level("INFO", logger=client.__name__)

    def retry_delay(_low, high):
        backoff.set()
        return high

    monkeypatch.setattr(client.random, "uniform", retry_delay)
    busy = error("CALLER_BUSY", 429, retryable=True)
    with service(busy, response(RESULT), busy) as (url, requests), ThreadPoolExecutor() as executor:
        settings = values(url)
        first = executor.submit(client.parse_document, source, values=settings)
        assert backoff.wait(5)
        assert client.parse_document(other, values=settings, remaining_budget=1) == RESULT
        with pytest.raises(client.DocumentServiceError, match="CALLER_BUSY"):
            first.result(timeout=5)
    assert [request.files[0][2] for request in requests] == [source.read_bytes(), other.read_bytes(), source.read_bytes()]
    assert any("upstream_retries=1 result=CALLER_BUSY" in record.message for record in caplog.records)


def test_unavailable_lock_has_a_safe_infrastructure_error(source, upload_directory, caplog):
    assert client.probe_document_service({})["status"] == "not_configured"
    assert not upload_directory.exists()
    caplog.set_level("INFO", logger=client.__name__)
    with service() as (url, requests):
        lock_dir = client._request_lock_path(url).parent
        lock_dir.parent.mkdir()
        lock_dir.touch()
        settings = values(url, "private-token")
        with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_ADMISSION_UNAVAILABLE") as raised:
            client.parse_document(source, values=settings)
        assert raised.value.category == "service"
        probe = client.probe_document_service(settings)
    assert (probe["status"], probe["code"]) == ("unavailable", "DOCUMENT_SERVICE_ADMISSION_UNAVAILABLE")
    assert not requests
    assert all(private not in caplog.text for private in (str(lock_dir), url, "private-token"))
