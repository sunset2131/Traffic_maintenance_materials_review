import base64
import json
import logging
import os
import subprocess
import sys
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import auth_router
import settings_router
from db.runtime_settings_models import groups
from db.schema import upgrade_schema
from services import authentication, document_service_client, process_control
from services.runtime_settings import boundary, store
from services.runtime_settings.document_service_settings import (
    COMPOSE_TOKEN_FIELD,
    COMPOSE_URL,
    CONFIG_INVALID,
    TOKEN_FIELD,
    URL_FIELD,
    resolve_document_settings,
)
from services.runtime_settings.document_service_target import normalize_base_url, resolve_endpoint
from services.runtime_settings.runtime import DOCUMENT_CREDENTIAL, SettingsRuntime


ROOT = "/api/settings"
GROUP = f"{ROOT}/groups/document_tools"
ORIGIN = "http://127.0.0.1:8988"
HEADERS = {"origin": ORIGIN}
KEY = base64.urlsafe_b64encode(bytes(range(32))).decode()


@pytest.mark.parametrize("url", [
    "https://docs.internal:/documents",
    "https://docs.internal:0/documents",
    "https://docs.internal:65536/documents",
    "https://user:pass@docs.internal/documents",
    "https://docs.internal/documents?",
    "https://docs.internal/documents#",
    "https://docs.internal/folder/../documents",
    "https://docs.internal/folder//documents",
    "https://docs.internal/%2e%2e/documents",
    "https://[::1]x/documents",
    "https://[::1%25loopback]/documents",
    "https://127.1/documents",
    "https://203.0.113.5/documents",
    "http://203.0.113.5/documents",
    "http://user:pass@127.0.0.1:18000",
    "ftp://127.0.0.1:18000",
    "https://docs.internal./documents\\v1",
])
def test_document_base_url_rejects_ambiguous_and_outside_addresses(url):
    with pytest.raises(ValueError):
        normalize_base_url(url)


def test_document_endpoint_selects_only_an_internal_address(monkeypatch):
    assert normalize_base_url("HTTPS://Docs.Internal.:443/Office/document/") == "https://docs.internal/Office/document"
    assert normalize_base_url("http://[0:0::1]:80/test/") == "http://[::1]/test"

    def addresses(host, port, *, type):
        assert (host, port, type) == ("docs.internal", 8443, boundary.socket.SOCK_STREAM)
        return [(2, 1, 6, "", (address, port)) for address in ("203.0.113.5", "192.168.0.5")]

    monkeypatch.setattr(boundary.socket, "getaddrinfo", addresses)
    assert resolve_endpoint("https://docs.internal:8443/Office/") == boundary.Endpoint("docs.internal", 8443, "192.168.0.5")
    monkeypatch.setattr(boundary.socket, "getaddrinfo", lambda *args, **kwargs: addresses(*args, **kwargs)[:1])
    with pytest.raises(ValueError):
        resolve_endpoint("https://docs.internal:8443/Office/")


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:18000", "http://[::1]:18000", "http://192.168.1.10:8000", "http://document-service:8000/docs",
])
def test_web_http_pair_needs_no_deployment_url(url):
    pair = {URL_FIELD: url + "/", TOKEN_FIELD: {"url": url, "token": "web-only-secret"}}
    settings = resolve_document_settings({}, {}, pair)
    assert not settings.errors
    assert settings.snapshot()[URL_FIELD] == url
    assert settings.snapshot()[TOKEN_FIELD] == "web-only-secret"
    assert settings.sources() == {URL_FIELD: "web", TOKEN_FIELD: "web"}
    mismatched = resolve_document_settings({}, {}, {**pair, URL_FIELD: url.replace("http:", "https:")})
    assert mismatched.snapshot()[CONFIG_INVALID] and not mismatched.snapshot()[TOKEN_FIELD]


def test_deployment_token_uses_the_url_from_its_own_layer():
    url = "http://document-service:8000/office"
    process = {URL_FIELD: url + "/"}
    file = {URL_FIELD: url, TOKEN_FIELD: "one-layer-token"}
    snapshot = resolve_document_settings(process, file).snapshot()
    assert snapshot == {
        URL_FIELD: url, TOKEN_FIELD: "one-layer-token", CONFIG_INVALID: False,
    }
    for invalid_process, invalid_file in (
        ({TOKEN_FIELD: "process-token"}, file),
        (process, {TOKEN_FIELD: "file-token-without-url"}),
        ({}, {URL_FIELD: url, TOKEN_FIELD: "with\tspace"}),
    ):
        snapshot = resolve_document_settings(invalid_process, invalid_file).snapshot()
        assert snapshot[CONFIG_INVALID] and not snapshot[TOKEN_FIELD]


def test_compose_default_is_an_editable_pair_bound_only_to_the_internal_service():
    process = {COMPOSE_TOKEN_FIELD: "platform-default"}
    default = resolve_document_settings(process, {})
    assert default.sources() == {URL_FIELD: "file", TOKEN_FIELD: "file"}
    assert default.snapshot() == {URL_FIELD: COMPOSE_URL, TOKEN_FIELD: "platform-default", CONFIG_INVALID: False}
    assert "platform-default" not in repr(default)
    other = "http://other.internal:8000"
    for override in (
        {URL_FIELD: other},
        {TOKEN_FIELD: None},
        {URL_FIELD: other, TOKEN_FIELD: {"url": other, "token": "platform-default"}},
    ):
        rejected = resolve_document_settings(process, {}, override)
        assert rejected.errors and not rejected.snapshot()[TOKEN_FIELD]
    for layer in ({URL_FIELD: ""}, {URL_FIELD: COMPOSE_URL}, {TOKEN_FIELD: "manual"}, {TOKEN_FIELD: ""}):
        for resolved in (resolve_document_settings(process, layer), resolve_document_settings({**process, **layer}, {})):
            assert not resolved.snapshot()[TOKEN_FIELD]
            assert resolved.url == layer.get(URL_FIELD, "")
    pair = {URL_FIELD: other, TOKEN_FIELD: "separate"}
    assert resolve_document_settings(process, pair).snapshot()[TOKEN_FIELD] == "separate"
    assert resolve_document_settings({**process, **pair}, {}).token_source == "process"
    assert not resolve_document_settings({COMPOSE_TOKEN_FIELD: ""}, {}).url


@pytest.fixture
def unmigrated_sessions():
    admin_url = os.environ.get("POSTGRES_TEST_ADMIN_URL")
    if not admin_url:
        pytest.skip("POSTGRES_TEST_ADMIN_URL 未配置")
    database = "review_doc_settings_" + uuid4().hex
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", hide_parameters=True)
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{database}"')
        engine = create_engine(admin.url.set(database=database), hide_parameters=True)
        try:
            yield sessionmaker(engine)
        finally:
            engine.dispose()
            with admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{database}" WITH (FORCE)')
    finally:
        admin.dispose()


@pytest.fixture
def sessions(unmigrated_sessions):
    upgrade_schema(unmigrated_sessions.kw["bind"])
    return unmigrated_sessions


@pytest.fixture
def app(sessions, monkeypatch):
    monkeypatch.setattr(settings_router, "_probe_clients", {})
    monkeypatch.setattr(auth_router, "_attempts", {})
    monkeypatch.delenv("SETTINGS_ALLOWED_ORIGINS", raising=False)
    monkeypatch.setattr(auth_router, "COOKIE_PATH", "/api")
    async def verify(token):
        return {"username": "alice", "display_name": "Alice", "user_id": "1"}
    monkeypatch.setattr(authentication, "verify_snc_token", verify)
    app = FastAPI()
    app.state.auth_session_factory = sessions
    app.include_router(auth_router.router, prefix="/api")
    app.include_router(settings_router.router, prefix="/api")
    app.add_middleware(auth_router.AuthenticationMiddleware, session_factory=sessions)
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50500)) as client:
        deny = client.post(f"{GROUP}/test", json={"probe": "document_service", "mode": "saved"}, headers=HEADERS)
        assert deny.status_code == 401
        assert deny.headers["cache-control"] == "no-store"
        login = client.post("/api/auth/goc", json={"snc_token": "test-ticket"}, headers=HEADERS)
        assert login.status_code == 200, login.text
        yield app, client


def _file(path, url="", token=""):
    path.write_text(f"{URL_FIELD}={url}\n{TOKEN_FIELD}={token}\n", encoding="utf-8")


def _group(response):
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return next(group for group in response.json()["groups"] if group["key"] == "document_tools")


def _changes(group, changes):
    return {
        "group_version": group["version"],
        "effective_version": group["effective_version"],
        "file_version": group["file_version"],
        "changes": changes,
    }


def _set(value):
    return {"action": "set", "value": value}


def _reload(client):
    return client.post(f"{ROOT}/reload-env", json={}, headers=HEADERS)


def _probe(client, mode, **payload):
    settings_router._probe_clients.clear()
    return client.post(f"{GROUP}/test", json={"probe": "document_service", "mode": mode, **payload}, headers=HEADERS)


def test_compose_web_overrides_survive_restart_and_restore_as_pair(sessions, app, tmp_path):
    application, client = app
    env = tmp_path / ".env"
    process = {"SETTINGS_ENCRYPTION_KEY": KEY, COMPOSE_TOKEN_FIELD: "bundled-test-secret"}
    application.state.runtime_settings = SettingsRuntime(sessions, env, process)

    def save(edits, expected=200):
        current = _group(client.get(ROOT))
        result = client.patch(GROUP, json=_changes(current, edits), headers=HEADERS)
        assert result.status_code == expected
        assert all(secret not in result.text for secret in ("bundled-test-secret", "rotated-test-secret", "replacement-test-secret"))

    def check(url, token, source):
        state = application.state.runtime_settings
        assert state.live()[URL_FIELD] == url and state.live()[TOKEN_FIELD] == token
        fields = {field["key"]: field for field in _group(client.get(ROOT))["fields"]}
        assert fields[TOKEN_FIELD]["source"] == source and fields[TOKEN_FIELD]["secret_configured"]
        assert "value" not in fields[TOKEN_FIELD] and fields[URL_FIELD]["value"] == url

    check(COMPOSE_URL, "bundled-test-secret", "file")
    save({URL_FIELD: _set("https://document-service:8000")}, 422)
    save({TOKEN_FIELD: _set("rotated-test-secret")})
    check(COMPOSE_URL, "rotated-test-secret", "web")
    other = "https://other.internal:8000"
    save({URL_FIELD: _set(other)}, 422)
    save({URL_FIELD: _set(other), TOKEN_FIELD: _set("bundled-test-secret")}, 422)
    save({URL_FIELD: _set(other), TOKEN_FIELD: _set("replacement-test-secret")})
    application.state.runtime_settings = SettingsRuntime(sessions, env, process)
    check(other, "replacement-test-secret", "web")
    save({URL_FIELD: {"action": "restore_file"}})
    check(COMPOSE_URL, "bundled-test-secret", "file")
    assert not env.exists()


def test_web_credential_rotation_address_change_and_paired_restore(sessions, app, tmp_path, monkeypatch):
    application, client = app
    env = tmp_path / ".env"
    deployed = "http://127.0.0.1:8080/deployed"
    replacement = "https://127.0.0.1:9443/replacement"
    _file(env, deployed, "deployment-credential")
    runtime = SettingsRuntime(sessions, env, {"SETTINGS_ENCRYPTION_KEY": KEY})
    application.state.runtime_settings = runtime
    original = runtime.live()
    current = _group(client.get(ROOT))
    assert current["label"] == "通用文档解析服务"

    rotation = _changes(current, {URL_FIELD: _set(deployed + "/"), TOKEN_FIELD: _set("web-rotated-secret")})
    assert client.patch(GROUP, json=rotation, headers={"origin": "http://another.test"}).status_code == 403
    rotated = client.patch(GROUP, json=rotation, headers=HEADERS)
    current = _group(rotated)
    fields = {field["key"]: field for field in current["fields"]}
    assert (fields[URL_FIELD]["value"], fields[URL_FIELD]["source"]) == (deployed, "file")
    assert fields[TOKEN_FIELD]["secret"] and fields[TOKEN_FIELD]["secret_configured"]
    assert "value" not in fields[TOKEN_FIELD]
    assert original[TOKEN_FIELD] == "deployment-credential"
    assert client.patch(GROUP, json=rotation, headers=HEADERS).status_code == 409

    for pair in ({}, {TOKEN_FIELD: _set("web-rotated-secret")}):
        refused = client.patch(GROUP, json=_changes(current, {URL_FIELD: _set(replacement), **pair}), headers=HEADERS)
        assert refused.status_code == 422 and TOKEN_FIELD in refused.json()["detail"]["fields"]
    changes = {URL_FIELD: _set(replacement), TOKEN_FIELD: _set("new-destination-secret")}

    async def probe_candidate(values):
        assert (values[URL_FIELD], values[TOKEN_FIELD]) == (replacement, "new-destination-secret")
        return {"status": "ok", "message": "测试配置已通过。"}

    with monkeypatch.context() as patch:
        patch.setattr(document_service_client, "probe_document_service_async", probe_candidate)
        tested = _probe(client, "draft", **_changes(current, changes))
        assert tested.status_code == 200 and tested.json()["status"] == "ok"
        assert _group(client.get(ROOT)) == current
    saved = client.patch(GROUP, json=_changes(current, changes), headers=HEADERS)
    current = _group(saved)
    assert (runtime.live()[URL_FIELD], runtime.live()[TOKEN_FIELD]) == (replacement, "new-destination-secret")
    with sessions() as db:
        row = db.execute(select(groups).where(groups.c.key == "document_tools")).mappings().one()
        assert row["values_json"] == {URL_FIELD: replacement}
        encrypted = row["secrets_json"][TOKEN_FIELD]
        assert "new-destination-secret" not in encrypted
        assert json.loads(store.decrypt_value(DOCUMENT_CREDENTIAL, encrypted, KEY)) == {
            "url": replacement, "token": "new-destination-secret",
        }
    application.state.runtime_settings = SettingsRuntime(sessions, env, {"SETTINGS_ENCRYPTION_KEY": KEY})
    assert application.state.runtime_settings.live()[TOKEN_FIELD] == "new-destination-secret"
    current = _group(client.get(ROOT))
    restore_token = _changes(current, {TOKEN_FIELD: {"action": "restore_file"}})
    refused = client.patch(GROUP, json=restore_token, headers=HEADERS)
    assert refused.status_code == 422 and TOKEN_FIELD in refused.json()["detail"]["fields"]
    restored = client.patch(GROUP, json=_changes(current, {URL_FIELD: {"action": "restore_file"}}), headers=HEADERS)
    current = _group(restored)
    assert application.state.runtime_settings.live()[TOKEN_FIELD] == "deployment-credential"
    fields = {field["key"]: field for field in current["fields"]}
    assert fields[URL_FIELD]["source"] == fields[TOKEN_FIELD]["source"] == "file"
    history = client.get(f"{ROOT}/history?group=document_tools")
    assert history.json()["items"][0]["keys"] == [TOKEN_FIELD, URL_FIELD]
    for response in (rotated, saved, restored, history):
        assert all(credential not in response.text for credential in (
            "deployment-credential", "web-rotated-secret", "new-destination-secret",
        ))


def test_startup_mismatch_and_process_lock_allow_repair_at_locked_url(sessions, app, tmp_path):
    application, client = app
    env = tmp_path / ".env"
    _file(env, "http://127.0.0.1:8000/file", "file-secret")
    process = {URL_FIELD: "http://127.0.0.1:8000/process", "SETTINGS_ENCRYPTION_KEY": KEY}
    runtime = SettingsRuntime(sessions, env, process)
    application.state.runtime_settings = runtime
    assert runtime.live()[CONFIG_INVALID] and runtime.live()[TOKEN_FIELD] == ""
    assert _probe(client, "saved").json()["status"] == "invalid_config"
    current = _group(client.get(ROOT))
    for change in (_set("https://127.0.0.1:8000"), {"action": "restore_file"}):
        refused = client.patch(GROUP, json=_changes(current, {URL_FIELD: change}), headers=HEADERS)
        assert refused.status_code == 422 and URL_FIELD in refused.json()["detail"]["fields"]
    refused = client.patch(GROUP, json=_changes(current, {TOKEN_FIELD: _set(" spaces ")}), headers=HEADERS)
    assert refused.status_code == 422 and TOKEN_FIELD in refused.json()["detail"]["fields"]
    repaired = client.patch(GROUP, json=_changes(current, {TOKEN_FIELD: _set("process-web-secret")}), headers=HEADERS)
    current = _group(repaired)
    assert not runtime.live()[CONFIG_INVALID]
    assert runtime.live()[URL_FIELD] == process[URL_FIELD]
    assert runtime.live()[TOKEN_FIELD] == "process-web-secret"
    restarted = SettingsRuntime(sessions, env, {**process, URL_FIELD: process[URL_FIELD] + "-new"})
    application.state.runtime_settings = restarted
    assert restarted.live()[CONFIG_INVALID] and restarted.live()[TOKEN_FIELD] == ""
    current = _group(client.get(ROOT))
    refused = client.patch(GROUP, json=_changes(current, {TOKEN_FIELD: _set("process-web-secret")}), headers=HEADERS)
    assert refused.status_code == 422 and TOKEN_FIELD in refused.json()["detail"]["fields"]
    application.state.runtime_settings = SettingsRuntime(sessions, env, {
        **process, TOKEN_FIELD: "process-owned-secret",
    })
    current = _group(client.get(ROOT))
    refused = client.patch(GROUP, json=_changes(current, {TOKEN_FIELD: _set("new-token")}), headers=HEADERS)
    assert refused.status_code == 422 and TOKEN_FIELD in refused.json()["detail"]["fields"]


def test_reload_checks_pair_and_restart_rejects_unbound_storage(sessions, app, tmp_path):
    application, client = app
    env = tmp_path / ".env"
    _file(env, "http://127.0.0.1:8080/path-a", "file-a-secret")
    runtime = SettingsRuntime(sessions, env, {"SETTINGS_ENCRYPTION_KEY": KEY})
    application.state.runtime_settings = runtime
    original = runtime.live()
    _file(env, "http://127.0.0.1:8080/path-b", "file-a-secret")
    assert _reload(client).status_code == 422
    assert runtime.live() is original
    _file(env, "http://127.0.0.1:8080/path-b")
    assert _reload(client).status_code == 422
    assert runtime.live() is original
    _file(env, "http://127.0.0.1:8080/path-b", "file-b-secret")
    assert _reload(client).status_code == 200
    assert runtime.live()[TOKEN_FIELD] == "file-b-secret"
    current = _group(client.get(ROOT))
    saved = client.patch(GROUP, json=_changes(current, {TOKEN_FIELD: _set("web-b-secret")}), headers=HEADERS)
    _group(saved)
    _file(env, "http://127.0.0.1:8080/path-c", "file-c-secret")
    assert _reload(client).status_code == 422
    assert runtime.live()[TOKEN_FIELD] == "web-b-secret"
    restarted = SettingsRuntime(sessions, env, {"SETTINGS_ENCRYPTION_KEY": KEY})
    assert restarted.live()[CONFIG_INVALID] and restarted.live()[TOKEN_FIELD] == ""
    with sessions.begin() as db:
        store.update_group(db, "document_tools", 5, {}, {
            TOKEN_FIELD: store.encrypt_value(TOKEN_FIELD, '{"url":"http://127.0.0.1:8080/path-c","token":"unbound-secret"}', KEY),
        })
    application.state.runtime_settings = SettingsRuntime(sessions, env, {"SETTINGS_ENCRYPTION_KEY": KEY})
    assert application.state.runtime_settings.live()[CONFIG_INVALID]
    assert application.state.runtime_settings.live()[TOKEN_FIELD] == ""
    assert "unbound-secret" not in client.get(ROOT).text


@contextmanager
def _target(prefix, expected_token):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status, body):
            encoded = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("X-Request-ID", "a" * 32)
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self):
            calls.append((self.path, self.headers.get("Authorization")))
            self.reply(200, {"status": "ok"})

        def do_POST(self):
            authorization = self.headers.get("Authorization")
            calls.append((self.path.partition("?")[0], authorization))
            self.rfile.read(int(self.headers["Content-Length"]))
            if authorization != f"Bearer {expected_token}":
                self.reply(401, {
                    "request_id": "a" * 32, "code": "UNAUTHORIZED", "message": authorization, "retryable": False,
                })
                return
            marker = document_service_client._PROBE_TEXT
            self.reply(200, {
                "request_id": "a" * 32,
                "doc": {"file_name": "material.docx", "format": "docx", "text": marker},
                "blocks": [{"type": "paragraph", "text": marker, "source_location": {"origin": "original", "block_index": 1}}],
                "attachments": [],
                "warnings": [],
            })

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/{prefix}", calls
        finally:
            server.shutdown()
            thread.join()


def test_web_https_to_http_draft_save_restart_and_probe_without_file_pair(sessions, app, tmp_path):
    application, client = app
    env = tmp_path / ".env"
    env.write_text("", encoding="utf-8")
    process = {"SETTINGS_ENCRYPTION_KEY": KEY}
    application.state.runtime_settings = SettingsRuntime(sessions, env, process)
    with _target("docs", "web-credential") as (target, calls):
        saved = _group(client.get(ROOT))
        https = target.replace("http:", "https:")
        previous = _changes(saved, {URL_FIELD: _set(https), TOKEN_FIELD: _set("web-credential")})
        saved = _group(client.patch(GROUP, json=previous, headers=HEADERS))
        history = client.get(f"{ROOT}/history").json()
        original = application.state.runtime_settings.live()
        for changed in (target + "/other", target.replace("127.0.0.1", "localhost"), "http://127.0.0.1:1/docs"):
            unsafe = _changes(saved, {URL_FIELD: _set(changed)})
            assert _probe(client, "draft", **unsafe).status_code == 422
            assert client.patch(GROUP, json=unsafe, headers=HEADERS).status_code == 422
        restore = _changes(saved, {URL_FIELD: _set(target), TOKEN_FIELD: {"action": "restore_file"}})
        assert _probe(client, "draft", **restore).status_code == 422
        assert client.patch(GROUP, json=restore, headers=HEADERS).status_code == 422
        assert not calls
        draft = _changes(saved, {URL_FIELD: _set(target + "/")})
        probe = _probe(client, "draft", **draft)
        assert probe.status_code == 200 and probe.json()["status"] == "ok", probe.text
        assert _group(client.get(ROOT)) == saved
        assert client.get(f"{ROOT}/history").json() == history
        response = client.patch(GROUP, json=draft, headers=HEADERS)
        fields = {field["key"]: field for field in _group(response)["fields"]}
        assert fields[URL_FIELD]["value"] == target
        assert fields[URL_FIELD]["source"] == fields[TOKEN_FIELD]["source"] == "web"
        assert fields[TOKEN_FIELD]["secret_configured"]
        assert original[URL_FIELD] == https
        assert _probe(client, "draft", **draft).status_code == 409
        assert client.patch(GROUP, json=draft, headers=HEADERS).status_code == 409
        assert "web-credential" not in response.text + probe.text + client.get(f"{ROOT}/history").text
        application.state.runtime_settings = SettingsRuntime(sessions, env, process)
        assert _probe(client, "saved").json()["status"] == "ok"
        assert calls == [("/docs/health/ready", None), ("/docs/v1/office/parse", "Bearer web-credential")] * 2
        current = _group(client.get(ROOT))
        switch_back = _changes(current, {URL_FIELD: _set(https)})
        _group(client.patch(GROUP, json=switch_back, headers=HEADERS))
        restarted = SettingsRuntime(sessions, env, process)
        assert restarted.live()[URL_FIELD] == https and restarted.live()[TOKEN_FIELD] == "web-credential"
        assert env.read_bytes() == b""


def test_protocol_change_preserves_deployment_binding_and_checks_effective_port(sessions, app, tmp_path):
    application, client = app
    env = tmp_path / ".env"
    _file(env, "https://docs.internal/Office", "file-credential")
    application.state.runtime_settings = runtime = SettingsRuntime(sessions, env, {"SETTINGS_ENCRYPTION_KEY": KEY})
    current = _group(client.get(ROOT))
    same_port = _set("http://Docs.Internal:443/Office/")
    file_switch = _changes(current, {URL_FIELD: same_port})
    assert _probe(client, "draft", **file_switch).status_code == 422
    assert client.patch(GROUP, json=file_switch, headers=HEADERS).status_code == 422
    rotation = _changes(current, {TOKEN_FIELD: _set("web-secret")})
    current = _group(client.patch(GROUP, json=rotation, headers=HEADERS))
    for url in ("http://docs.internal/Office", "http://docs.internal:443/office"):
        change = _changes(current, {URL_FIELD: _set(url)})
        assert client.patch(GROUP, json=change, headers=HEADERS).status_code == 422
    current = _group(client.patch(GROUP, json=_changes(current, {URL_FIELD: same_port}), headers=HEADERS))
    assert runtime.live()[URL_FIELD] == "http://docs.internal:443/Office"
    assert runtime.live()[TOKEN_FIELD] == "web-secret"
    rotated = _changes(current, {URL_FIELD: _set("https://docs.internal/Office"), TOKEN_FIELD: _set("rotated-secret")})
    _group(client.patch(GROUP, json=rotated, headers=HEADERS))
    assert runtime.live()[TOKEN_FIELD] == "rotated-secret"


def test_real_probe_sends_each_draft_only_to_its_target_and_keeps_settings(sessions, app, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    application, client = app
    env = tmp_path / ".env"
    with _target("first", "one-draft-secret") as (first, first_calls), _target("second", "two-draft-secret") as (second, second_calls):
        _file(env, first, "one-deployment-secret")
        runtime = SettingsRuntime(sessions, env, {"SETTINGS_ENCRYPTION_KEY": KEY})
        application.state.runtime_settings = runtime
        saved = _group(client.get(ROOT))
        history = client.get(f"{ROOT}/history").json()
        denied = client.post(f"{GROUP}/test", json={"probe": "document_service", "mode": "saved"},
                             headers={"origin": "http://other.test"})
        assert denied.status_code == 403
        assert _probe(client, "draft").status_code == 422
        assert _probe(client, ["draft"]).status_code == 422
        assert _probe(client, "draft", **_changes(saved, {"ZIP_FILENAME_ENCODING": _set("utf-8")})).status_code == 422
        for key in ("group_version", "effective_version", "file_version"):
            stale = {**_changes(saved, {TOKEN_FIELD: _set("one-draft-secret")}), key: "stale"}
            assert _probe(client, "draft", **stale).status_code == 409
        redirected_draft = _changes(saved, {URL_FIELD: _set(second), TOKEN_FIELD: _set("one-deployment-secret")})
        assert _probe(client, "draft", **redirected_draft).status_code == 422
        assert not first_calls and not second_calls
        result = _probe(client, "draft", **_changes(saved, {TOKEN_FIELD: _set("one-draft-secret")}))
        assert result.status_code == 200 and result.json()["status"] == "ok", result.text
        assert result.headers["cache-control"] == "no-store"
        assert not second_calls
        assert _group(client.get(ROOT)) == saved
        assert client.get(f"{ROOT}/history").json() == history
        settings_router._probe_clients["127.0.0.1"] = float("inf")
        assert client.post(f"{GROUP}/test", json={"probe": "document_service", "mode": "saved"}, headers=HEADERS).status_code == 429

        _file(env, second, "two-deployment-secret")
        stale = _probe(client, "draft", **_changes(saved, {TOKEN_FIELD: _set("one-draft-secret")}))
        assert stale.status_code == 409
        assert runtime.live()[URL_FIELD] == first
        assert _reload(client).status_code == 200
        saved = _group(client.get(ROOT))
        history = client.get(f"{ROOT}/history").json()
        rejected = _probe(client, "saved")
        assert rejected.status_code == 200 and rejected.json()["status"] == "auth_failed", rejected.text
        result = _probe(client, "draft", **_changes(saved, {TOKEN_FIELD: _set("two-draft-secret")}))
        assert result.status_code == 200 and result.json()["status"] == "ok", result.text
        assert _group(client.get(ROOT)) == saved
        history_response = client.get(f"{ROOT}/history")
        assert history_response.json() == history
        assert first_calls == [("/first/health/ready", None), ("/first/v1/office/parse", "Bearer one-draft-secret")]
        assert second_calls == [
            ("/second/health/ready", None), ("/second/v1/office/parse", "Bearer two-deployment-secret"),
            ("/second/health/ready", None), ("/second/v1/office/parse", "Bearer two-draft-secret"),
        ]
        with sessions() as db:
            assert db.execute(select(groups).where(groups.c.key == "document_tools")).first() is None
        outputs = result.text + rejected.text + history_response.text + client.get(ROOT).text + caplog.text
        assert all(value not in outputs for value in (
            "one-draft-secret", "two-draft-secret", "one-deployment-secret", "two-deployment-secret",
        ))

    settings_router._probe_clients.clear()
    local = client.post(f"{GROUP}/test", json={}, headers=HEADERS)
    assert local.status_code == 422 and "libreoffice" not in local.text


def test_owned_process_receives_rejected_configuration_without_inheriting_token(monkeypatch, tmp_path):
    original = subprocess.Popen
    seen = []
    code = """
import json, os
from pathlib import Path
from services import process_worker
def run(operation, output):
    from config import document_service_settings
    from services.runtime_settings.document_service_settings import CONFIG_INVALID, TOKEN_FIELD, URL_FIELD
    values = document_service_settings()
    Path(output).write_text(json.dumps([values[CONFIG_INVALID], values[URL_FIELD], not values[TOKEN_FIELD],
                                      all(key.upper() != TOKEN_FIELD for key in os.environ)]), encoding="utf-8")
process_worker._run = run
process_worker.main()
"""

    def spawn(command, **kwargs):
        seen.extend(command)
        return original([command[0], "-B", "-c", code, *command[4:]], **kwargs)

    monkeypatch.setattr(process_control.subprocess, "Popen", spawn)
    monkeypatch.setenv(TOKEN_FIELD, "never-inherit-this-token")
    target = "http://127.0.0.1:8000/deployed"
    output = tmp_path / "worker.json"
    values = {CONFIG_INVALID: True, URL_FIELD: target, TOKEN_FIELD: ""}
    with process_control.OwnedProcess(
        "test", [str(output)], settings=values, env={TOKEN_FIELD.lower(): "never-inherit-this-token"}
    ) as process:
        assert process.wait(10) == 0
    assert json.loads(output.read_text()) == [True, target, True, True]
    assert "never-inherit-this-token" not in repr(seen)
