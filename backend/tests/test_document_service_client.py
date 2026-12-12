import json
import socket
import ssl
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from threading import Event, Thread
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pymupdf
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import document_service_client as client


REQUEST_ID = "a4" * 16
TOKEN = "test-document-credential"


class Request(NamedTuple):
    path: str
    headers: dict
    files: list


@contextmanager
def service(*replies, receive_upload=True, tls=None):
    requests = []
    next_reply = iter(replies)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def handle(self):
            try:
                super().handle()
            except ConnectionError:
                pass

        def handle_request(self):
            files = []
            if self.command == "POST" and receive_upload:
                data = self.rfile.read(int(self.headers["Content-Length"]))
                multipart = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode("ascii") + data,
                )
                files = [(part.get_param("name", header="Content-Disposition"), part.get_filename(),
                          part.get_payload(decode=True)) for part in multipart.iter_parts()]
            requests.append(Request(self.path, dict(self.headers), files))
            response = next(next_reply)
            if callable(response):
                response(self)
                return
            code, body, headers = response
            self.send_response(code)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except ConnectionError:
                pass

        do_GET = do_POST = handle_request

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        if tls is not None:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


def values(url, token=TOKEN):
    return {"DOCUMENT_SERVICE_URL": url, "DOCUMENT_SERVICE_TOKEN": token}


def response(payload, status=200, *, media_type="application/json", request_id=REQUEST_ID, **headers):
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    base = {"Content-Type": media_type, "Content-Length": str(len(body))}
    if request_id is not None:
        base["X-Request-ID"] = request_id
    return status, body, {**base, **headers}


def error(code, status, *, retryable=False, **headers):
    return response({"request_id": REQUEST_ID, "code": code, "message": f"diagnostics with {TOKEN}",
                     "retryable": retryable}, status, **headers)


def parsed(kind, text, blocks, *, attachments=(), warnings=(), **document_fields):
    return {"request_id": REQUEST_ID, "doc": {"file_name": f"material.{kind}", "format": kind, "text": text,
                                            **document_fields},
            "blocks": blocks, "attachments": list(attachments), "warnings": list(warnings)}


def paragraph(text, **location):
    return {"type": "paragraph", "text": text, "source_location": {"origin": "original", **location}}


@pytest.fixture
def docx(tmp_path):
    file = tmp_path / "private-original.docx"
    file.write_bytes(b"test upload")
    return file


def test_reading_never_queues_or_retries_busy(docx, monkeypatch):
    with service(error("CALLER_BUSY", 429, retryable=True)) as (url, requests):
        with pytest.raises(client.DocumentServiceError) as exc:
            client.parse_document(docx, values=values(url), include_markdown=True, fail_fast=True)
        assert exc.value.code == "CALLER_BUSY"
        monkeypatch.setattr(client, "_try_request_lock", lambda fd: False)
        with pytest.raises(client.DocumentServiceError) as exc:
            client.parse_document(docx, values=values(url), include_markdown=True, fail_fast=True)
        assert exc.value.code == "DOCUMENT_SERVICE_ADMISSION_BUSY"
        assert len(requests) == 1


def test_parse_uses_pinned_dns_and_prefix_without_environment_proxy(docx, monkeypatch, caplog):
    result = parsed("docx", "value", [paragraph("value", block_index=2)], markdown="value")
    with service(response(result, media_type="Application/JSON; charset=utf-8")) as (url, requests):
        lookup_calls = []
        raw_lookup = socket.getaddrinfo

        def lookup(host, port, *args, **kwargs):
            if host != "docs.internal":
                return raw_lookup(host, port, *args, **kwargs)
            lookup_calls.append((host, port))
            assert len(lookup_calls) == 1
            return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, port)) for ip in ("192.0.2.5", "127.0.0.1")]

        monkeypatch.setattr(socket, "getaddrinfo", lookup)
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("NO_PROXY", "")
        caplog.set_level("DEBUG")
        prefix = url.replace("127.0.0.1", "docs.internal") + "/internal-prefix/"
        assert client.parse_document(docx, values=values(prefix), include_markdown=True, parse_attachments=True) == result

    request, = requests
    target = urlsplit(request.path)
    assert target.path == "/internal-prefix/v1/office/parse"
    assert parse_qs(target.query) == {"includeMarkdown": ["true"], "parseAttachments": ["true"]}
    assert request.headers["Host"] == urlsplit(prefix).netloc
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["Accept-Encoding"] == "identity"
    assert request.files == [("file", "material.docx", b"test upload")]
    assert lookup_calls == [("docs.internal", urlsplit(prefix).port)]
    assert all(hidden not in caplog.text for hidden in (TOKEN, "docs.internal", "internal-prefix", docx.name))
    assert REQUEST_ID in caplog.text


def test_probe_checks_ready_then_synthetic_docx():
    marker = client._PROBE_TEXT
    result = parsed("docx", marker, [paragraph(marker, block_index=1)])
    with service(response({"status": "ok"}, request_id=None), response(result)) as (url, requests):
        assert client.probe_document_service(values(url + "/prefix/")) == {
            "status": "ok", "message": "文档解析服务就绪，合成 DOCX 解析通过。", "request_id": REQUEST_ID,
        }

    ready, upload = requests
    assert ready.path == "/prefix/health/ready"
    assert "Authorization" not in ready.headers
    assert upload.headers["Authorization"] == f"Bearer {TOKEN}"
    field, name, content = upload.files[0]
    assert (field, name, len(upload.files)) == ("file", "material.docx", 1)
    with ZipFile(BytesIO(content)) as synthetic:
        assert marker.encode() in synthetic.read("word/document.xml")


def test_pinned_https_validates_certificate_and_original_host(docx, tmp_path, monkeypatch):
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "docs.internal")])
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
                   .not_valid_after(now + timedelta(minutes=10))
                   .add_extension(x509.SubjectAlternativeName([x509.DNSName("docs.internal")]), critical=False)
                   .sign(key, hashes.SHA256()))
    cert_path, key_path = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))

    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(cert_path, key_path)
    sni_names = []
    server_tls.set_servername_callback(lambda _socket, host, _context: sni_names.append(host))
    raw_lookup = socket.getaddrinfo

    def resolve(host, port, *args, **kwargs):
        return raw_lookup("127.0.0.1" if host.endswith(".internal") else host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    monkeypatch.setattr(client.httpx, "create_ssl_context", lambda **kwargs: trust)
    result = parsed("docx", "value", [paragraph("value", block_index=1)])
    with service(response(result), tls=server_tls) as (url, requests):
        address = url.replace("http://127.0.0.1", "https://docs.internal")
        with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_UNREACHABLE"):
            client.parse_document(docx, values=values(address))
        trust.load_verify_locations(cafile=cert_path)
        assert client.parse_document(docx, values=values(address)) == result
        with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_UNREACHABLE"):
            client.parse_document(docx, values=values(address.replace("docs.internal", "alternate.internal")))

    assert len(requests) == 1
    assert sni_names == ["docs.internal", "docs.internal", "alternate.internal"]


@pytest.mark.parametrize("reply,expected,count", [
    (response({"status": "unavailable", "code": "SERVICE_UNAVAILABLE"}, 503, request_id=None), "unavailable", 1),
    (error("UNAUTHORIZED", 401), "auth_failed", 2),
    (response(parsed("docx", client._PROBE_TEXT, [paragraph(client._PROBE_TEXT, block_index=2)])), "protocol_error", 2),
])
def test_probe_reports_failure_safely(reply, expected, count, caplog):
    replies = [reply] if count == 1 else [response({"status": "ok"}, request_id=None), reply]
    with service(*replies) as (url, requests):
        caplog.set_level("DEBUG")
        result = client.probe_document_service(values(url))

    assert result["status"] == expected
    assert ("request_id" in result) == (count == 2)
    assert len(requests) == count
    assert TOKEN not in str(result) + caplog.text


def test_probe_distinguishes_unconfigured_invalid_and_unreachable(monkeypatch):
    assert client.probe_document_service({})["status"] == "not_configured"
    assert client.probe_document_service({"_DOCUMENT_SERVICE_CONFIG_INVALID": True})["status"] == "invalid_config"
    assert client.probe_document_service(values("http://127.0.0.1", token=""))["status"] == "invalid_config"

    def unknown_host(*args, **kwargs):
        raise socket.gaierror("redacted address")

    monkeypatch.setattr(socket, "getaddrinfo", unknown_host)
    assert client.probe_document_service(values("https://docs.internal"))["status"] == "unreachable"

    def public_only(host, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("192.0.2.7", port))]

    monkeypatch.setattr(socket, "getaddrinfo", public_only)
    assert client.probe_document_service(values("http://docs.internal"))["status"] == "invalid_config"
    assert client.probe_document_service(values("https://docs.internal"))["status"] == "invalid_config"


def test_redirect_is_rejected_before_following(docx):
    with service() as (other, redirected), service(response({}, status=307, Location=other)) as (url, requests):
        with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_RESPONSE_INVALID") as raised:
            client.parse_document(docx, values=values(url))
    assert raised.value.status == 307
    assert len(requests) == 1
    assert not redirected


@pytest.mark.parametrize("reply,expected_id", [
    (response(b"not a JSON document"), REQUEST_ID),
    (response({}, media_type="text/html"), REQUEST_ID),
    (response({}, **{"Content-Encoding": "gzip"}), REQUEST_ID),
    (response({"request_id": "b" * 32}), None),
    (response({"request_id": REQUEST_ID}, request_id="unsafe"), None),
    (response({"request_id": "unsafe"}, request_id=None), None),
    (response({"request_id": REQUEST_ID, "code": "UNAUTHORIZED"}, status=401), REQUEST_ID),
    (error("DOCUMENT_TEXT_ENCODING_UNSUPPORTED", 415), REQUEST_ID),
])
def test_rejects_invalid_response(docx, reply, expected_id):
    with service(reply) as (url, _):
        with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_RESPONSE_INVALID") as raised:
            client.parse_document(docx, values=values(url))
    assert raised.value.request_id == expected_id
    assert raised.value.category == "service"


def test_bounds_known_and_streamed_response_lengths(docx, monkeypatch):
    def streamed(request):
        request.send_response(200)
        request.send_header("Content-Type", "application/json")
        request.send_header("Transfer-Encoding", "chunked")
        request.end_headers()
        request.wfile.write(b"50\r\n" + b"x" * 80 + b"\r\n50\r\n" + b"y" * 80 + b"\r\n0\r\n\r\n")

    monkeypatch.setattr(client, "PARSE_RESPONSE_LIMIT", 100)
    length = response(b"{}", **{"Content-Length": "101", "Connection": "close"})
    short = response(b"{}", **{"Content-Length": "20", "Connection": "close"})
    with service(length, streamed, short) as (url, _):
        for _ in range(3):
            with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_RESPONSE_INVALID"):
                client.parse_document(docx, values=values(url))


def test_health_error_and_probe_responses_use_small_limit(docx, monkeypatch):
    monkeypatch.setattr(client, "SMALL_RESPONSE_LIMIT", 256)
    marker = client._PROBE_TEXT
    over_limit = parsed("docx", marker, [paragraph(marker, block_index=1)],
                        warnings=[{"code": "NOTICE", "message": "x" * 300}])
    ready = response({"status": "ok"}, request_id=None)
    large_ready = response({"status": "ok", "padding": "x" * 300}, request_id=None)
    large_error = response({"request_id": REQUEST_ID, "code": "UNAUTHORIZED", "message": "x" * 300,
                            "retryable": False}, 401)
    with service(large_ready, ready, response(over_limit), large_error) as (url, requests):
        assert client.probe_document_service(values(url))["status"] == "protocol_error"
        assert client.probe_document_service(values(url))["status"] == "protocol_error"
        with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_RESPONSE_INVALID"):
            client.parse_document(docx, values=values(url))
    assert len(requests) == 4


@pytest.mark.parametrize("status,code,retryable,count,budget", [
    (429, "CALLER_BUSY", True, 2, 3),
    (503, "SERVICE_BUSY", True, 2, 3),
    (503, "SERVICE_BUSY", False, 1, 3),
    (503, "SERVICE_BUSY", True, 1, 0.3),
    (503, "SERVICE_UNAVAILABLE", True, 1, 3),
    (408, "UPLOAD_TIMEOUT", True, 1, 3),
])
def test_retries_only_verified_busy_and_reopens_file(docx, monkeypatch, status, code, retryable, count, budget):
    opened = []
    raw_open = Path.open

    def track_open(path, *args, **kwargs):
        file = raw_open(path, *args, **kwargs)
        if path == docx:
            assert all(previous.closed for previous in opened)
            opened.append(file)
        return file

    monkeypatch.setattr(Path, "open", track_open)
    monkeypatch.setattr(client.random, "uniform", lambda low, high: low)
    reply = error(code, status, retryable=retryable)
    with service(*([reply] * count)) as (url, requests):
        with pytest.raises(client.DocumentServiceError, match=code) as raised:
            client.parse_document(docx, values=values(url), remaining_budget=budget)
    assert (raised.value.status, raised.value.request_id) == (status, REQUEST_ID)
    assert len(opened) == len(requests) == count
    assert all(file.closed for file in opened)
    assert all(request.files == [("file", "material.docx", b"test upload")] for request in requests)


def test_deadline_does_not_wait_for_synchronous_dns(docx, monkeypatch):
    started, release = Event(), Event()

    def resolve(_url):
        started.set()
        release.wait(3)
        raise OSError("sensitive DNS diagnostics")

    monkeypatch.setattr(client, "resolve_endpoint", resolve)
    before = time.monotonic()
    try:
        with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_TIMEOUT"):
            client.parse_document(docx, values=values("https://docs.internal"), remaining_budget=0.15)
        assert started.is_set()
        assert time.monotonic() - before < 1.2
    finally:
        release.set()


def test_total_deadline_cancels_dripping_response_and_closes_upload(docx, monkeypatch):
    disconnected = Event()
    opened = []
    raw_open = Path.open

    def track_open(path, *args, **kwargs):
        file = raw_open(path, *args, **kwargs)
        if path == docx:
            opened.append(file)
        return file

    def drip(request):
        request.send_response(200)
        request.send_header("Content-Type", "application/json")
        request.send_header("X-Request-ID", REQUEST_ID)
        request.send_header("Transfer-Encoding", "chunked")
        request.end_headers()
        try:
            for _ in range(55):
                request.wfile.write(b"1\r\nx\r\n")
                time.sleep(0.04)
        except ConnectionError:
            disconnected.set()

    monkeypatch.setattr(Path, "open", track_open)
    with service(drip) as (url, _):
        started = time.monotonic()
        with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_TIMEOUT") as raised:
            client.parse_document(docx, values=values(url), remaining_budget=0.35)
        assert time.monotonic() - started < 1.5
        assert raised.value.request_id == REQUEST_ID
        assert len(opened) == 1 and opened[0].closed
        assert disconnected.wait(1)


def test_total_deadline_also_bounds_upload(docx):
    ready, release = Event(), Event()

    def block_upload(_request):
        ready.set()
        release.wait(3)

    with docx.open("wb") as sparse:
        sparse.truncate(client.UPLOAD_LIMIT)
    with service(block_upload, receive_upload=False) as (url, _):
        try:
            before = time.monotonic()
            with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_TIMEOUT"):
                client.parse_document(docx, values=values(url), remaining_budget=0.35)
            assert ready.is_set()
            assert time.monotonic() - before < 1.5
        finally:
            release.set()


def test_probe_steps_share_the_deadline(monkeypatch):
    def slow_reply(payload):
        def send(request):
            time.sleep(0.45)
            _, body, headers = response(payload)
            request.send_response(200)
            for key, value in headers.items():
                request.send_header(key, value)
            request.end_headers()
            try:
                request.wfile.write(body)
            except ConnectionError:
                pass
        return send

    monkeypatch.setattr(client, "PROBE_BUDGET", 0.75)
    mark = client._PROBE_TEXT
    with service(slow_reply({"status": "ok"}), slow_reply(parsed("docx", mark, [paragraph(mark, block_index=1)]))) as (url, requests):
        assert client.probe_document_service(values(url))["status"] == "timeout"
    assert len(requests) == 2


def test_pdf_preview_requires_readable_complete_pdf(docx):
    with pymupdf.open() as document:
        document.new_page()
        pdf = document.tobytes()
    valid = response(pdf, media_type="application/pdf")
    truncated = response(pdf[:len(pdf) // 2], media_type="application/pdf")
    invalid_xref = response(pdf[:len(pdf) // 2] + b"\n%%EOF\n", media_type="application/pdf")
    missing_id = response(pdf, media_type="application/pdf", request_id=None)
    mislabeled = response(pdf)
    with service(valid, truncated, invalid_xref, missing_id, mislabeled) as (url, requests):
        assert client.preview_pdf(docx, values=values(url), render_attachments=True, download=True) == (pdf, REQUEST_ID)
        for _ in range(4):
            with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_RESPONSE_INVALID"):
                client.preview_pdf(docx, values=values(url))
    assert requests[0].path == "/v1/office/preview.pdf?renderAttachments=true&download=true"


@pytest.mark.parametrize("kind,blocks,attachments", [
    ("docx", [
        {"type": "image", "source_location": None},
        {"type": "cell", "column_span": 2, "row_span": 3, "source_location": {
            "origin": "original", "block_index": 2,
            "word_part": {"kind": "header", "path": "word/header1.xml", "section_number": 1, "variant": "default"},
            "word_table_path": [{"row_number": 4, "column_number": 6}],
            "word_textbox_path": [{"textbox_index": 1, "block_index": 2, "anchor_table_path": []}],
        }, "children": [paragraph("Evidence", word_xml_path=[1, 2], word_paragraph_xml_paths=[[1, 2], [1, 4]])]},
    ], [{"id": "att_1", "source_location": None, "status": "metadata_only", "blocks": [], "warnings": []}]),
    ("xlsx", [{"type": "sheet", "source_location": {"origin": "original", "sheet_name": "Hidden"},
               "hidden": True, "merge_ranges": ["A1:B2"], "children": [
                   {"type": "cell", "source_location": {"origin": "original", "row_number": 8, "cell_address": "A8"},
                    "value": None, "formula": "=B8"},
                   {"type": "attachment", "source_location": {"origin": "original", "sheet_name": "Hidden"}},
               ]}], []),
    ("pdf", [{"type": "pdf_page", "page_width": 800, "page_height": 600, "source_location": {
        "origin": "original", "page_number": 1,
    }, "children": [{"type": "text", "text": "evidence", "source_location": {
        "origin": "original", "page_number": 1, "bbox": [-1.2, 2, 30, 40.5],
    }}]}], []),
])
def test_valid_structured_contract_preserves_original_coordinates(tmp_path, kind, blocks, attachments):
    source = tmp_path / f"sample.{kind}"
    source.write_bytes(b"sample")
    result = parsed(kind, "", blocks, attachments=attachments,
                    warnings=[{"code": "NOTICE", "message": "Evidence block present"}])
    with service(response(result, request_id=None)) as (url, _):
        assert client.parse_document(source, values=values(url), parse_attachments=True) == result


@pytest.mark.parametrize("child", [
    paragraph("Bad", block_index=0), paragraph("Bad", page_number=True),
    paragraph("Bad", word_table_path=[{"column_number": -1}]),
    {"type": "paragraph", "text": [], "source_location": None},
    {"type": "paragraph", "text": "Bad"},
])
def test_rejects_invalid_nested_block_contract(docx, child):
    result = parsed("docx", "value", [{**paragraph("value", block_index=1), "children": [child]}])
    with service(response(result)) as (url, _):
        with pytest.raises(client.DocumentServiceError, match="DOCUMENT_SERVICE_RESPONSE_INVALID"):
            client.parse_document(docx, values=values(url))
