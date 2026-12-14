"""Exercise the upgrade against a private PostgreSQL database."""
import json

import pytest
from alembic import command
from sqlalchemy import select

from test_document_service_settings import (
    DOCUMENT_CREDENTIAL, HEADERS, KEY, ROOT, TOKEN_FIELD, URL_FIELD, SettingsRuntime,
    _changes, _group, _set, app, groups, unmigrated_sessions, store,
)
from db.schema import migration_config, upgrade_schema
from services.runtime_settings.catalog import FIELDS


ENCODING = "ZIP_FILENAME_ENCODING"
RETIRED = {
    "LIBREOFFICE_PATH", "ANTIWORD_PATH", "ANTIWORD_MAP",
    "OFFICE_AUTOMATION_ENABLED", "OFFICE_AUTOMATION_TIMEOUT",
}


def _transition(connection, target="head", *, down=False):
    config = migration_config()
    config.attributes["connection"] = connection
    if down:
        command.downgrade(config, "20261212_01")
    else:
        command.upgrade(config, target)


def test_new_catalog():
    assert FIELDS.keys().isdisjoint(RETIRED | {"MATERIAL_PRIVACY_REDACTION_ENABLED"})
    assert {key for key, field in FIELDS.items() if field.group == "document_tools"} == {URL_FIELD, TOKEN_FIELD}
    assert FIELDS[ENCODING].group == "review"


@pytest.fixture
def sessions(unmigrated_sessions, existing):
    # Start on the old schema. Later revisions require backup restore, and
    # creating a GOC session before the cutover would intentionally revoke it.
    sessions = unmigrated_sessions
    engine = sessions.kw["bind"]
    service = "http://document-service:8000"
    credential = store.encrypt_value(DOCUMENT_CREDENTIAL, json.dumps({"url": service, "token": "web-test-token"}), KEY)
    old = {URL_FIELD: service, ENCODING: "gb18030", **dict.fromkeys(RETIRED, "retired")}
    with engine.begin() as connection:
        _transition(connection, "20261212_01")
        connection.execute(groups.insert().values(key="document_tools", version=3, values_json=old,
                                                  secrets_json={TOKEN_FIELD: credential}))
        if existing is not None:
            connection.execute(groups.insert().values(key="review", version=5,
                                                      values_json={"MAX_TEXT_LENGTH": 3500, **existing}, secrets_json={}))
    with engine.connect() as connection:
        with connection.begin() as transaction:
            _transition(connection)
            transaction.rollback()
        assert connection.scalar(select(groups.c.values_json).where(groups.c.key == "document_tools")) == old
    upgrade_schema(engine)
    upgrade_schema(engine)
    with sessions() as db:
        document = store.load_groups(db)["document_tools"]
        assert document["values_json"] == {URL_FIELD: service}
        assert document["secrets_json"] == {TOKEN_FIELD: credential}
    return sessions


@pytest.mark.parametrize("existing", [None, {}, {ENCODING: "big5"}])
def test_encoding_cutover_is_atomic_and_preserves_bindings(sessions, app, tmp_path, existing):
    application, client = app
    with sessions() as db:
        rows = store.load_groups(db)
    assert rows["document_tools"]["version"] == 4
    assert rows["review"]["version"] == (1 if existing is None else 5 if existing else 6)
    expected = "big5" if existing else "gb18030"
    assert rows["review"]["values_json"][ENCODING] == expected
    if existing is not None:
        assert rows["review"]["values_json"]["MAX_TEXT_LENGTH"] == 3500
    path = tmp_path / ".env"
    path.write_text("ZIP_FILENAME_ENCODING=utf-8\n", encoding="utf8")
    process = {"SETTINGS_ENCRYPTION_KEY": KEY}
    runtime = SettingsRuntime(sessions, path, process)
    application.state.runtime_settings = runtime
    assert runtime.live()[TOKEN_FIELD] == "web-test-token"
    assert runtime.live()[ENCODING] == expected
    assert SettingsRuntime(sessions, path, {**process, ENCODING: "gbk"}).live()[ENCODING] == "gbk"
    saved = client.get(ROOT)
    doc = _group(saved)
    review = next(group for group in saved.json()["groups"] if group["key"] == "review")
    for key in RETIRED | {ENCODING}:
        response = client.patch(ROOT + "/groups/document_tools", headers=HEADERS, json=_changes(doc, {key: _set("bad")}))
        assert response.status_code == 422
    url = ROOT + "/groups/review"
    assert client.patch(url, headers=HEADERS, json=_changes(review, {ENCODING: _set("invalid!!")})).status_code == 422
    restore = _changes(review, {ENCODING: {"action": "restore_file"}})
    assert client.patch(url, headers=HEADERS, json=restore).status_code == 200
    assert client.patch(url, headers=HEADERS, json=restore).status_code == 409
    assert SettingsRuntime(sessions, path, process).live()[ENCODING] == "utf-8"


def test_rollback_encoding_change_before_irreversible_search_retirement(unmigrated_sessions):
    with unmigrated_sessions.kw["bind"].begin() as connection:
        _transition(connection, "20261212_02")
        connection.execute(groups.insert().values(key="document_tools", version=1,
                                                   values_json={}, secrets_json={}))
        _transition(connection, down=True)
        assert ENCODING not in connection.scalar(select(groups.c.values_json).where(groups.c.key == "document_tools"))
        _transition(connection, "20261212_02")
