"""Deployment ownership remains enforceable without a database or a running container."""
import json
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.runtime_settings import deployment
from services.runtime_settings.catalog import SettingsError
from services.runtime_settings.runtime import SettingsRuntime


COMPOSE = {
    "PLATFORM_DEPLOYMENT_MODE": "compose",
    "BACKEND_HOST": "0.0.0.0", "BACKEND_PORT": "8000", "BACKEND_RELOAD": "false",
    "DATABASE_URL": "postgresql+psycopg://user:test-secret@db/review",
    "UPLOAD_DIR": "/app/uploads", "OUTPUT_DIR": "/app/outputs", "LOG_DIR": "/app/logs",
    "EVIDENCE_MARKDOWN_ENABLED": "true",
}


def runtime(tmp_path, env):
    with patch("services.runtime_settings.store.load_groups", return_value={}), \
            patch("services.runtime_settings.runtime.configure_bootstrap_targets"):
        return SettingsRuntime(nullcontext, tmp_path / ".env", env, build_path=tmp_path / "settings-build.json")


def fields(settings):
    return {f["key"]: f for group in settings.view()["groups"] for f in group["fields"]}


def test_compose_owners_and_secrets(tmp_path):
    (tmp_path / ".env").write_text(
        "FRONTEND_PORT=8123\nVITE_API_PROXY_TARGET=http://internal.example/secret-url\n"
        "BACKEND_PORT=8124\nDATABASE_URL=postgresql://user:old-secret@db/review\n"
        "ENTITY_INFORMATION_ENABLED=false\n", encoding="utf-8",
    )
    (tmp_path / "settings-build.json").write_text('{"ENTITY_INFORMATION_ENABLED":true}')
    settings = runtime(tmp_path, COMPOSE)
    data = fields(settings)
    assert settings.view()["deployment_mode"] == "compose"
    assert {k for k, v in data.items() if v.get("managed_by") == "environment"} == set(COMPOSE) - {"PLATFORM_DEPLOYMENT_MODE"}
    assert {k for k, v in data.items() if v.get("managed_by") == "frontend"} == {
        "FRONTEND_HOST", "FRONTEND_PORT", "VITE_API_PROXY_TARGET", "PROXY_READ_TIMEOUT",
    }
    assert data["ENTITY_INFORMATION_ENABLED"]["managed_by"] == "build"
    assert data["ENTITY_INFORMATION_ENABLED"]["value"] is True
    assert data["BACKEND_PORT"]["value"] == 8000
    assert data["BACKEND_RELOAD"]["value"] is False
    assert data["DATABASE_URL"]["secret_configured"] and "value" not in data["DATABASE_URL"]
    assert all(word not in json.dumps(data) for word in ("test-secret", "old-secret", "secret-url"))
    locked = [v for v in data.values() if v.get("read_only")]
    assert len(locked) == 13
    for field in locked:
        assert not field["pending"]
        assert not any(key.startswith(("next_", "file_")) for key in field)
        if field["managed_by"] == "frontend":
            assert field["value"] is None


@pytest.mark.parametrize("key", ["DATABASE_URL", "BACKEND_RELOAD", "FRONTEND_PORT", "PROXY_READ_TIMEOUT",
                                 "ENTITY_INFORMATION_ENABLED", "DATABASE_POOL_SIZE"])
@pytest.mark.parametrize("change", [{"action": "set", "value": "secret-input"}, {"action": "restore_file"}])
def test_server_rejects_even_without_client_locks(tmp_path, key, change):
    settings = runtime(tmp_path, {**COMPOSE, "DATABASE_POOL_SIZE": "8"})
    with pytest.raises(SettingsError) as error:
        settings.save("deployment", {"changes": {key: change}}, "test")
    assert error.value.status == 422
    assert error.value.fields == {key: deployment.MANAGEMENT_HINTS[fields(settings)[key]["managed_by"]]}
    assert not list(tmp_path.iterdir())


def test_draft_cannot_use_a_locked_database_or_create_a_backup(tmp_path):
    settings = runtime(tmp_path, COMPOSE)
    changes = {"DATABASE_URL": {"action": "set", "value": "postgresql://private:credential@other/db"}}
    with patch("services.runtime_settings.runtime.validate_deployment") as validate:
        with pytest.raises(SettingsError) as error:
            settings.probe_values("deployment", "draft", changes)
        validate.assert_not_called()
    assert error.value.fields == {"DATABASE_URL": deployment.MANAGEMENT_HINTS["environment"]}
    assert settings.probe_values("deployment", "saved", {})["DATABASE_URL"] == COMPOSE["DATABASE_URL"]
    assert not list(tmp_path.iterdir())


def test_separate_containers_can_reuse_the_same_port_but_native_cannot(tmp_path, monkeypatch):
    monkeypatch.setattr(deployment, "_CONTAINER_MARKERS", ())
    (tmp_path / ".env").write_text("FRONTEND_PORT=8123\nBACKEND_PORT=8124\n", encoding="utf-8")
    change = {"BACKEND_PORT": {"action": "set", "value": 8123}}
    with pytest.raises(SettingsError, match="前后端监听端口必须不同"):
        runtime(tmp_path, {}).probe_values("deployment", "draft", change)
    separate = runtime(tmp_path, {"PLATFORM_DEPLOYMENT_MODE": "container"})
    assert separate.probe_values("deployment", "draft", change)["BACKEND_PORT"] == 8123


def test_file_reload_cannot_change_mode_or_create_false_pending_changes(tmp_path):
    settings = runtime(tmp_path, COMPOSE)
    (tmp_path / ".env").write_text(
        "PLATFORM_DEPLOYMENT_MODE=native\nFRONTEND_PORT=9010\nBACKEND_PORT=9011\nDATABASE_POOL_SIZE=12\n"
    )
    settings.refresh(force=True)
    data = fields(settings)
    assert settings.view()["deployment_mode"] == "compose"
    assert data["FRONTEND_PORT"]["value"] is None
    assert data["BACKEND_PORT"]["value"] == 8000
    assert not any(f["pending"] for f in data.values() if f.get("read_only"))
    assert data["DATABASE_POOL_SIZE"]["pending"] and data["DATABASE_POOL_SIZE"]["next_value"] == 12


@pytest.mark.parametrize("record", [None, "invalid", "[]", "{}", '{"ENTITY_INFORMATION_ENABLED":"false"}',
                                    '{"ENTITY_INFORMATION_ENABLED":1}'])
def test_unverified_build_value_is_unknown(tmp_path, record):
    if record is not None:
        (tmp_path / "settings-build.json").write_text(record)
    item = fields(runtime(tmp_path, {"PLATFORM_DEPLOYMENT_MODE": "container"}))["ENTITY_INFORMATION_ENABLED"]
    assert item["value"] is None and not item["pending"] and item["read_only"]


def test_mode_uses_only_startup_snapshot_and_container_markers(tmp_path, monkeypatch):
    marker = tmp_path / ".dockerenv"
    monkeypatch.setattr(deployment, "_CONTAINER_MARKERS", (marker,))
    (tmp_path / ".env").write_text("PLATFORM_DEPLOYMENT_MODE=compose\nFRONTEND_PORT=8123\n")
    native = runtime(tmp_path, {"BACKEND_PORT": "8000", "PLATFORM_ENV_FILE": "/app/settings/.env"})
    assert native.view()["deployment_mode"] == "native"
    assert not any(f.get("read_only") for f in fields(native).values())
    assert fields(native)["FRONTEND_PORT"]["value"] == 8123
    marker.touch()
    container = runtime(tmp_path, {"PLATFORM_DEPLOYMENT_MODE": "invalid", "FRONTEND_PORT": "8443",
                                   "SMTP_HOST": "mail.example", "DATABASE_URL": ""})
    assert container.view()["deployment_mode"] == "container"
    data = fields(container)
    assert data["FRONTEND_PORT"]["managed_by"] == "frontend" and data["FRONTEND_PORT"]["value"] is None
    assert data["DATABASE_URL"]["read_only"] and not data["DATABASE_URL"]["secret_configured"]
    assert not data["SMTP_HOST"].get("read_only")
    assert not data["DATABASE_POOL_SIZE"].get("read_only")
    assert not data["BACKEND_PORT"].get("read_only")
    assert deployment.deployment_mode(COMPOSE) == "compose"
    assert native.view()["deployment_mode"] == "native"
