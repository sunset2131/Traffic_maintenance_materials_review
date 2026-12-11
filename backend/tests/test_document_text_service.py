import json
import sys
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from pipeline import orchestrator
from pipeline.doc_parser import parse_file_bundle, parse_material_directory
from pipeline.material_index import build_material_index
from services import document_text_service
from services.process_control import OwnedProcess


@contextmanager
def _text_server():
    replies = {}
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            message = BytesParser(policy=policy.default).parsebytes(
                f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode("ascii") + data
            )
            file = next(message.iter_parts())
            payload = file.get_payload(decode=True)
            requests.append((self.path, self.headers["Authorization"], file.get_filename(), payload))
            status, result = replies[payload]
            body = json.dumps(result).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Request-ID", "f" * 32)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield url, replies, requests
        finally:
            server.shutdown()
            thread.join()


def _values(url, token):
    return {"DOCUMENT_SERVICE_URL": url, "DOCUMENT_SERVICE_TOKEN": token, "_DOCUMENT_SERVICE_DEPLOYMENT_URL": url}


@pytest.fixture
def text_http():
    with _text_server() as (url, replies, requests), config.settings_scope(_values(url, "test-token")):
        yield replies, requests


def error_response(code, *, retryable=False):
    return {"request_id": "f" * 32, "code": code, "message": "Upstream diagnostic", "retryable": retryable}


def test_txt_encoding_hint_reaches_review_reason_through_parse_worker(tmp_path, text_http, monkeypatch):
    replies, requests = text_http
    monkeypatch.setenv("REVIEW_TASK_ID", "text-hint-test")
    check_dir = tmp_path / "监控服务"
    check_dir.mkdir()
    western = check_dir / "西文.TXT"
    invalid = check_dir / "伪装.txt"
    empty = check_dir / "空文件.txt"
    empty.write_bytes(b"\n")
    western.write_bytes("“Audit owner”: André".encode("cp1252"))
    invalid.write_bytes(b"%PDF-1.4")
    replies[western.read_bytes()] = (422, error_response("DOCUMENT_TEXT_ENCODING_UNSUPPORTED"))
    replies[invalid.read_bytes()] = (415, error_response("UNSUPPORTED_FORMAT"))
    replies[empty.read_bytes()] = (422, error_response("DOCUMENT_NO_USABLE_CONTENT"))

    index = build_material_index(str(tmp_path))
    by_path = {block["path"]: block for block in index.blocks}
    assert by_path["监控服务/西文.TXT"]["parse_error"] == "DOCUMENT_TEXT_ENCODING_UNSUPPORTED"
    assert by_path["监控服务/伪装.txt"]["parse_error"] == "UNSUPPORTED_FORMAT"
    assert index.docs == []
    assert requests == [
        ("/v1/office/parse?includeMarkdown=false&parseAttachments=false", "Bearer test-token", "material.txt", path.read_bytes())
        for path in sorted((western, invalid, empty))
    ]

    item = {"rule": {"name": "监控服务", "domains": ["BM"]}, "dir": {"path": str(check_dir), "name": "监控服务"}}
    with (
        patch.object(orchestrator, "_collect_coverage_docs", return_value=[]),
        patch.object(orchestrator, "extract_fields", return_value={}),
        patch.object(orchestrator, "prescreen", return_value={}),
        patch.object(orchestrator, "make_decision", return_value={"pass": True, "reason": "原审核结论"}),
    ):
        decision, _, _ = orchestrator._review_one_item(item, {}, index)
    assert decision["parse_errors"] == sorted(by_path)
    assert decision["review_status"] == "warning"
    assert "监控服务/西文.TXT（请另存为 UTF-8 后重新上传）" in decision["reason"]
    assert "监控服务/伪装.txt（文件格式不受支持）" in decision["reason"]
    assert "监控服务/空文件.txt（文件中没有可提取的文字）" in decision["reason"]
    assert decision["reason"].count("请另存为 UTF-8 后重新上传") == 1
    assert decision["reason"].endswith("原审核结论")


def test_txt_remote_success_preserves_original_line_numbers_and_columns(tmp_path, text_http):
    replies, _ = text_http
    path = tmp_path / "sample.txt"
    text = "\n\nHost\tIP\napp\t10.0.0.1\n\n\nJosé’s café"
    payload = text.replace("\n", "\r\n").encode("utf-8")
    path.write_bytes(payload)
    replies[payload] = (200, success_response(text))
    result = parse_file_bundle(str(path), "材料/sample.txt")
    assert result["doc"]["path"] == "材料/sample.txt"
    assert result["doc"]["content"] == "Host\tIP\napp\t10.0.0.1\n\nJosé’s café"
    assert [block["source_location"]["line"] for block in result["blocks"]] == [3, 4, 7]
    assert result["blocks"][1]["source_headers"] == ["Host", "IP"]


def success_response(text):
    return {
        "request_id": "f" * 32,
        "doc": {"file_name": "material.txt", "format": "txt", "text": text},
        "blocks": [
            {"type": "text", "text": line, "source_location": {"origin": "original", "line_number": number}}
            for number, line in enumerate(text.split("\n"), 1) if line.strip()
        ],
        "attachments": [], "warnings": [],
    }


def test_invalid_txt_success_stops_review(tmp_path, text_http):
    replies, _ = text_http
    (tmp_path / "input.txt").write_bytes(b"value")
    valid = success_response("value")
    for result in (
        {"doc": {"format": "txt", "text": ""}},
        success_response("  "), success_response("value\r\nnext"),
        {**valid, "blocks": []}, {**valid, "attachments": None},
        {**valid, "request_id": "other-request"},
        {**valid, "doc": {"format": "txt", "text": "value"}},
        {**valid, "blocks": [{**valid["blocks"][0], "source_location": {"origin": "original", "line_number": 2}}]},
        {k: v for k, v in valid.items() if k != "warnings"},
    ):
        replies[b"value"] = (200, result)
        with pytest.raises(document_text_service.TextServiceError, match="DOCUMENT_SERVICE_RESPONSE_INVALID"):
            parse_material_directory(str(tmp_path))


@pytest.mark.parametrize("upstream_text", ["\x00", "material\x01", "field\u0085value", "value\ud800"])
def test_invalid_txt_characters_stop_review_index(tmp_path, text_http, monkeypatch, upstream_text):
    replies, _ = text_http
    monkeypatch.setenv("REVIEW_TASK_ID", "invalid-txt-response-test")
    (tmp_path / "input.txt").write_bytes(b"value")
    replies[b"value"] = (200, success_response(upstream_text))
    with pytest.raises(document_text_service.TextServiceError) as raised:
        build_material_index(str(tmp_path))
    assert (raised.value.code, raised.value.status, raised.value.request_id) == (
        "DOCUMENT_SERVICE_RESPONSE_INVALID", 200, "f" * 32,
    )


def test_invalid_txt_token_is_configuration_error_before_request(tmp_path, text_http):
    _, requests = text_http
    (tmp_path / "input.txt").write_text("value", encoding="utf-8")
    for token in ("中文", "embedded space", "tab\t", "\x7f"):
        values = {**config.document_service_settings(), "DOCUMENT_SERVICE_TOKEN": token}
        with config.settings_scope(values), pytest.raises(document_text_service.TextServiceError, match="DOCUMENT_SERVICE_CONFIG_INVALID"):
            parse_material_directory(str(tmp_path))
    assert not requests


def test_empty_filing_placeholders_keep_local_review_behavior(tmp_path, text_http):
    replies, _ = text_http
    templates = Path(__file__).resolve().parents[2] / "resources" / "material-templates"
    placeholders = list(templates.rglob("*备案*.txt"))
    assert placeholders
    replies[b""] = (422, error_response("DOCUMENT_NO_USABLE_CONTENT"))
    for source in placeholders:
        assert source.stat().st_size == 0
        result = parse_file_bundle(str(source), source.relative_to(templates).as_posix())
        assert result == {"doc": None, "blocks": []}
    other = tmp_path / placeholders[0].name
    other.touch()
    result = parse_file_bundle(str(other), other.name)
    assert result["blocks"][0]["parse_error"] == "DOCUMENT_NO_USABLE_CONTENT"


def test_txt_hint_survives_review_without_material_index(tmp_path, text_http):
    replies, _ = text_http
    material = tmp_path / "western.txt"
    material.write_bytes(b"caf\xe9")
    replies[material.read_bytes()] = (422, error_response("DOCUMENT_TEXT_ENCODING_UNSUPPORTED"))
    errors = {}
    assert orchestrator._fallback_documents(str(tmp_path), errors) == []
    assert errors == {"western.txt": "请另存为 UTF-8 后重新上传"}


@pytest.mark.parametrize(
    "status, code, expected",
    [(503, "SERVICE_BUSY", "SERVICE_BUSY"), (401, "UNAUTHORIZED", "UNAUTHORIZED"),
     (415, "DOCUMENT_TEXT_ENCODING_UNSUPPORTED", "DOCUMENT_SERVICE_RESPONSE_INVALID")],
)
def test_txt_other_service_errors_retain_status_and_code(tmp_path, text_http, monkeypatch, status, code, expected):
    replies, _ = text_http
    monkeypatch.setenv("REVIEW_TASK_ID", "text-service-error-test")
    path = tmp_path / "sample.txt"
    path.write_bytes(b"test")
    replies[b"test"] = (status, error_response(code))

    with pytest.raises(document_text_service.TextServiceError) as raised:
        parse_material_directory(str(tmp_path))
    assert (raised.value.status, raised.value.code, raised.value.request_id) == (status, expected, "f" * 32)
    assert "请另存为 UTF-8 后重新上传" not in str(raised.value)


def test_txt_service_failure_survives_lazy_review_index_expansion(tmp_path, text_http):
    replies, requests = text_http
    (tmp_path / "pending.txt").write_bytes(b"test")
    replies[b"test"] = (503, error_response("SERVICE_UNAVAILABLE", retryable=True))
    index = build_material_index(str(tmp_path), initial_directories=[])

    with pytest.raises(document_text_service.TextServiceError, match="SERVICE_UNAVAILABLE"):
        orchestrator.extract_fields({"name": "测试", "required_fields": ["字段"]}, [], material_index=index)
    with pytest.raises(document_text_service.TextServiceError, match="SERVICE_UNAVAILABLE"):
        index.expand()
    assert len(requests) == 1


def test_txt_worker_deadline_is_a_service_failure(tmp_path, text_http, monkeypatch):
    monkeypatch.setenv("REVIEW_TASK_ID", "text-worker-timeout-test")
    (tmp_path / "pending.txt").write_bytes(b"test")
    with patch.object(OwnedProcess, "wait", side_effect=TimeoutError):
        with pytest.raises(document_text_service.TextServiceError, match="DOCUMENT_SERVICE_WORKER_TIMEOUT"):
            parse_material_directory(str(tmp_path))


def test_asset_parse_worker_uses_configured_txt_service(tmp_path, text_http):
    replies, requests = text_http
    source = tmp_path / "assets.txt"
    source.write_text("Asset evidence", encoding="utf-8")
    replies[source.read_bytes()] = (200, success_response("Remote asset evidence"))
    output = tmp_path / "result.json"
    with OwnedProcess("parse", [str(source), source.name, str(output)]) as process:
        assert process.wait(20) == 0

    assert json.loads(output.read_text(encoding="utf-8"))["doc"]["content"] == "Remote asset evidence"
    assert requests == [("/v1/office/parse?includeMarkdown=false&parseAttachments=false", "Bearer test-token",
                         "material.txt", source.read_bytes())]


def test_document_processing_timeout_keeps_material_path_and_request_id(tmp_path, text_http, monkeypatch):
    replies, _ = text_http
    monkeypatch.setenv("REVIEW_TASK_ID", "text-processing-timeout-test")
    (tmp_path / "sample.txt").write_bytes(b"test")
    replies[b"test"] = (504, error_response("DOCUMENT_PROCESSING_TIMEOUT", retryable=True))

    docs, blocks = parse_material_directory(str(tmp_path))

    assert docs == []
    assert [(block["path"], block["parse_error"], block["parse_error_status"], block["request_id"]) for block in blocks] == [
        ("sample.txt", "DOCUMENT_PROCESSING_TIMEOUT", 504, "f" * 32),
    ]


def test_review_parse_worker_uses_captured_service_target_and_token(tmp_path, monkeypatch):
    (tmp_path / "sample.txt").write_bytes(b"test")
    monkeypatch.setenv("REVIEW_TASK_ID", "text-rotation-test")
    with _text_server() as (old_url, old_replies, old_requests), _text_server() as (new_url, new_replies, new_requests):
        monkeypatch.setenv("DOCUMENT_SERVICE_URL", old_url)
        monkeypatch.setenv("DOCUMENT_SERVICE_TOKEN", "deployment-token")
        old_replies[b"test"] = (200, success_response("Old evidence"))
        new_replies[b"test"] = (200, success_response("New evidence"))
        active = _values(old_url, "previous-token")
        monkeypatch.setattr(config, "_settings_provider", lambda: active)
        in_flight = config.settings_values()
        active = _values(new_url, "rotated-token")

        with config.settings_scope(in_flight):
            old_docs, _ = parse_material_directory(str(tmp_path))
        new_docs, _ = parse_material_directory(str(tmp_path))

    assert old_docs[0]["content"] == "Old evidence"
    assert new_docs[0]["content"] == "New evidence"
    assert old_requests == [("/v1/office/parse?includeMarkdown=false&parseAttachments=false", "Bearer previous-token", "material.txt", b"test")]
    assert new_requests == [("/v1/office/parse?includeMarkdown=false&parseAttachments=false", "Bearer rotated-token", "material.txt", b"test")]


def test_review_parse_worker_receives_invalid_binding_marker(tmp_path, text_http, monkeypatch):
    _, requests = text_http
    monkeypatch.setenv("REVIEW_TASK_ID", "text-invalid-binding-test")
    (tmp_path / "sample.txt").write_bytes(b"test")
    values = {"DOCUMENT_SERVICE_URL": "", "DOCUMENT_SERVICE_TOKEN": "", "_DOCUMENT_SERVICE_CONFIG_INVALID": True}

    with config.settings_scope(values), pytest.raises(document_text_service.TextServiceError, match="DOCUMENT_SERVICE_CONFIG_INVALID"):
        parse_material_directory(str(tmp_path))

    assert requests == []
