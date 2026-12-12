"""Asset document candidates, publication, and retries on isolated inputs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from threading import Barrier, Event, Thread
import time
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import create_engine, event, func, select, text, update
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from db.models import AssetDocumentBlock, AssetDocumentTerm, AssetFact, AssetIndex, Base, ReviewRun, ReviewTask, System
from db.schema import upgrade_schema
from services import asset_answer, asset_documents, asset_index, asset_runtime, parse_subprocess
from services.asset_common import decode
from services.process_control import start_process_runtime
from test_document_service_client import REQUEST_ID, error, response, service, values
from test_document_text_service import success_response


LOCAL = {"DOCUMENT_SERVICE_URL": "", "DOCUMENT_SERVICE_TOKEN": "", "_DOCUMENT_SERVICE_CONFIG_INVALID": False}


@pytest.fixture
def uploads(monkeypatch, tmp_path):
    path = tmp_path / "uploads"
    path.mkdir()
    monkeypatch.setenv("UPLOAD_DIR", str(path))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "outputs"))
    monkeypatch.setenv("DOCUMENT_SERVICE_URL", "")
    monkeypatch.setenv("DOCUMENT_SERVICE_TOKEN", "")
    monkeypatch.setattr(asset_documents, "UPLOAD_DIR", path)
    monkeypatch.setattr(asset_runtime, "UPLOAD_DIR", path)
    start_process_runtime()
    return path


@pytest.fixture
def postgres(uploads):
    url = os.environ.get("POSTGRES_TEST_ADMIN_URL")
    if not url:
        pytest.skip("POSTGRES_TEST_ADMIN_URL 未配置")
    admin = create_engine(url, isolation_level="AUTOCOMMIT", hide_parameters=True)
    name = "review_test_asset_doc_" + uuid4().hex
    with admin.connect() as db:
        db.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(admin.url.set(database=name), pool_size=4, max_overflow=0, hide_parameters=True)
    try:
        upgrade_schema(engine)
        yield sessionmaker(engine, expire_on_commit=False)
    finally:
        engine.dispose()
        with admin.connect() as db:
            db.exec_driver_sql(f'DROP DATABASE "{name}"')
        admin.dispose()


def archive(uploads, filename, contents):
    path = uploads / filename
    with ZipFile(path, "w") as stream:
        for member, content in contents.items():
            stream.writestr(member, content)
    return filename


def chain_item(identifier, filename, kind="recheck", **options):
    return {"run_id": identifier, "path": filename, "type": kind, **options}


def fake_parser(monkeypatch):
    calls = []

    def parse(path, relative, **_kwargs):
        content = Path(path).read_text(encoding="utf-8")
        calls.append((relative, content))
        if content == "invalid":
            return {"doc": None, "blocks": [{"parse_error": "DOCUMENT_CORRUPT", "parse_error_status": 422,
                                             "request_id": REQUEST_ID, "source_location": {"line": 5}}]}
        return {"doc": None, "blocks": [{"content": content, "source_location": {"line": 3},
                                         "source_headers": ["Password"] if "header" in relative else []}]}

    monkeypatch.setattr(parse_subprocess, "parse_file_subprocess", parse)
    return calls


def build(chain, uploads, settings=LOCAL):
    return asset_documents.build_document_payload(chain, settings=settings, deadline=time.monotonic() + 30,
                                                  workspace=uploads.parent)


def new_system(db):
    system = System(system_key=uuid4().hex, system_name="合成系统", normalized_name="合成系统", domain="B", review_domain="B")
    db.add(system)
    db.flush()
    return system.id


def add_run(db, system_id, number, path=None, *, category="B", kind="full", domain_number=None, base=None):
    run = ReviewRun(system_id=system_id, run_no=number, domain_run_no=domain_number or number,
                    review_type=kind, status="completed", result_message="完成", domain=category,
                    review_domain=category, system_name="合成系统", merged_report_json="{}", raw_report_json="{}")
    db.add(run)
    db.flush()
    if path is not None:
        db.add(ReviewTask(task_type="recheck" if kind == "recheck" else "new_full", status="succeeded",
                          system_id=system_id, base_run_id=base, review_run_id=run.id, source_file_name=path,
                          source_file_path=path, source_file_size=123))
    db.flush()
    return run.id


def add_index(db, system_id, run_id):
    index = AssetIndex(system_id=system_id, run_id=run_id, review_domain="B")
    db.add(index)
    db.flush()
    return index.id


def claim(factory, timeout=90):
    with factory() as db:
        result = asset_runtime.claim_index(db, timeout)
        db.commit()
        return result


def block(run_id, content, path="1.手册/deploy.txt"):
    return {"path": path, "content": content, "source_run_id": run_id, "source_location": {"line": 1}}


def state(factory, index_id):
    with factory() as db:
        index = db.get(AssetIndex, index_id)
        found = list(db.scalars(select(AssetDocumentBlock).where(AssetDocumentBlock.index_id == index_id)))
        terms = set(db.scalars(select(AssetDocumentTerm.value).where(AssetDocumentTerm.block_id.in_([row.id for row in found]))))
        return index, [(row.id, row.source_run_id, row.file_path, row.content) for row in found], terms


def previous_snapshot(factory, uploads):
    with factory() as db:
        system_id = new_system(db)
        path = archive(uploads, "base.zip", {"1.手册/deploy.txt": "host-a 启动 newer-marker"})
        run_id = add_run(db, system_id, 1, path)
        index_id = add_index(db, system_id, run_id)
        asset_index.publish_documents(db, db.get(AssetIndex, index_id), [block(run_id, "host-a 启动 previous-marker")], {"errors": []})
        db.get(AssetIndex, index_id).status = "pending"
        db.commit()
    return system_id, run_id, index_id


def test_manifest_replaces_before_eligibility_and_rebinds_cached_content(uploads, monkeypatch):
    calls = fake_parser(monkeypatch)
    original = archive(uploads, "full.zip", {
        "包装一/1.手册/current.txt": "previous", "包装一/1.手册/pair.txt": "same-content",
    })
    replacement = archive(uploads, "update.zip", {
        "包装二/1.手册/current.txt": "invalid", "包装二/1.手册/new-name.txt": "same-content",
        "包装二/1.手册/legacy.xls": "old", "账号目录/private.txt": "synthetic-password-secret",
        "包装二/11．1 系统后台账号.xlsx": "secret-broken-workbook",
        "1.手册/header.txt": "private-column-value", "1.手册/normal.txt": "password: private-line-value\nRead me",
    })
    payload = build([chain_item(10, original, "full"), chain_item(20, replacement)], uploads, {**LOCAL, "DOCUMENT_SERVICE_URL": "http://127.0.0.1"})
    assert all(value not in json.dumps(payload) for value in ("previous", "synthetic-password-secret", "secret-broken-workbook",
                                                              "private-column-value", "private-line-value"))
    assert calls.count(("包装一/1.手册/pair.txt", "same-content")) == 1
    assert not any(relative.endswith("new-name.txt") for relative, _ in calls)
    assert {(item["path"], item["source_run_id"]) for item in payload["blocks"]} >= {
        ("包装一/1.手册/pair.txt", 10), ("包装二/1.手册/new-name.txt", 20),
    }
    issues = {item["code"]: item for item in payload["coverage"]["errors"]}
    assert issues["DOCUMENT_CORRUPT"] == {"code": "DOCUMENT_CORRUPT", "file": "包装二/1.手册/current.txt",
                                         "request_id": REQUEST_ID, "source_run_id": 20, "status": 422,
                                         "source_location": {"line": 5}}
    assert issues["LEGACY_OFFICE_SKIPPED"]["source_run_id"] == 20
    assert sum(member["status"] == "sensitive_excluded" for member in payload["coverage"]["members"]) == 3


def test_non_indexable_members_do_not_displace_real_documents(uploads, monkeypatch):
    calls = fake_parser(monkeypatch)
    original = archive(uploads, "original.zip", {"1.手册/old.txt": "inherited"})
    path = archive(uploads, "images.zip", {
        "valid.txt": "useful", "alpha/1.png": "first", "beta/1.png": "second",
        "alpha/2.登记簿/~$lock.xlsx": "tmp", "beta/2.登记簿/~$lock.xlsx": "tmp",
    })
    payload = build([chain_item(1, original, "full"), chain_item(2, path)], uploads)
    assert payload["coverage"]["errors"] == []
    assert calls == [("1.手册/old.txt", "inherited"), ("valid.txt", "useful")]
    assert [(row["source_run_id"], row["content"]) for row in payload["blocks"]] == [(1, "inherited"), (2, "useful")]


@pytest.mark.parametrize("gap", ["missing", "conflict", "unsafe", "unsafe_image"])
def test_archive_gap_disallows_all_inheritance_before_it(uploads, monkeypatch, gap):
    fake_parser(monkeypatch)
    original = archive(uploads, "first.zip", {"1.手册/a.txt": "ancestor"})
    broken = "missing.zip"
    code = "ARCHIVE_MISSING"
    if gap == "conflict":
        broken = archive(uploads, "conflict.zip", {"left/1.手册/X.txt": "first", "right/1.手册/x.TXT": "second"})
        code = "ARCHIVE_MEMBER_CONFLICT"
    elif gap in {"unsafe", "unsafe_image"}:
        name = "b.txt" if gap == "unsafe" else "1.png"
        broken = archive(uploads, "unsafe.zip", {f"../1.手册/{name}": "unsafe"})
        code = "ARCHIVE_MEMBER_PATH_UNSAFE"
    current = archive(uploads, "next.zip", {"1.手册/c.txt": "current"})
    payload = build([chain_item(1, original, "full"), chain_item(2, broken), chain_item(3, current)], uploads)
    assert [item["content"] for item in payload["blocks"]] == ["current"]
    assert payload["coverage"]["errors"] == [{"code": code, "scope": "archive", "source_run_id": 2}]


def test_unreadable_new_zip_entries_keep_their_ownership(uploads, monkeypatch):
    calls = fake_parser(monkeypatch)
    original = archive(uploads, "first.zip", {"1.手册/a.txt": "ancestor", "1.手册/b.txt": "old"})
    current = archive(uploads, "next.zip", {"1.手册/a.txt": "encrypted", "1.手册/b.txt": "too much content"})
    path = uploads / current
    data = bytearray(path.read_bytes())
    for flags in (6, data.index(b"PK\x01\x02") + 8):
        struct.pack_into("<H", data, flags, struct.unpack_from("<H", data, flags)[0] | 1)
    path.write_bytes(data)
    monkeypatch.setattr(asset_documents, "MAX_MEMBER_BYTES", 10)
    payload = build([chain_item(1, original, "full"), chain_item(2, current)], uploads)
    assert calls == [] and payload["blocks"] == []
    assert {(gap["code"], gap["source_run_id"], gap["file"]) for gap in payload["coverage"]["errors"]} == {
        ("ARCHIVE_MEMBER_ENCRYPTED", 2, "1.手册/a.txt"), ("ARCHIVE_MEMBER_LIMIT", 2, "1.手册/b.txt"),
    }


def test_budget_is_computed_from_retained_records(monkeypatch):
    first, second = block(1, "alpha beta", "first.txt"), block(2, "gamma delta", "second.txt")
    monkeypatch.setattr(asset_index, "DOCUMENT_TERM_LIMIT", len(asset_index.terms("alpha beta first.txt")))
    coverage = {"errors": [], "members": [{"source_run_id": 2, "file": "second.txt", "status": "indexed", "blocks": 1}]}
    prepared, fitted = asset_index.prepare_documents([first, second], coverage)
    assert len(prepared) == fitted["blocks"] == 1
    assert fitted["source_run_ids"] == [1]
    assert fitted["truncated"] and fitted["members"][0]["status"] == "truncated"
    assert fitted["terms"] == len(prepared[0][1]) and fitted["bytes"] == len(first["content"])


def test_missing_word_story_marks_readable_file_as_partial(uploads, monkeypatch):
    filename = archive(uploads, "source.zip", {"manual.docx": b"fixture"})
    blocks = [
        {"content": "surviving paragraph", "source_location": {"paragraph": 1}},
        {"content": "", "parse_warning": "WORD_PART_UNAVAILABLE", "source_location": {"part": "footer"}},
    ]
    monkeypatch.setattr(asset_documents, "_parse_member", lambda *args: {"doc": None, "blocks": blocks})
    result = build([chain_item(4, filename, "full")], uploads)
    assert [block["content"] for block in result["blocks"]] == ["surviving paragraph"]
    assert result["coverage"]["members"][0]["status"] == "partial"
    assert result["coverage"]["errors"] == [{
        "source_run_id": 4, "file": "manual.docx", "code": "WORD_PART_UNAVAILABLE",
        "source_location": {"part": "footer"},
    }]


def test_source_archive_requires_successful_matching_task():
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        with sessionmaker(engine)() as db:
            system = new_system(db)
            run = db.get(ReviewRun, add_run(db, system, 1, "base.zip"))
            task = db.scalar(select(ReviewTask).where(ReviewTask.review_run_id == run.id))
            assert asset_documents.source_archives(db, run)[0]["path"] == "base.zip"
            for field, invalid in (("system_id", None), ("status", "failed"), ("task_type", "recheck")):
                original = getattr(task, field)
                setattr(task, field, invalid)
                entry = asset_documents.source_archives(db, run)[0]
                assert entry["path"] is None and entry["task_id"] is None
                setattr(task, field, original)
    finally:
        engine.dispose()


def test_exact_term_limit_publishes_first_partial_and_preserves_it_on_retry(postgres):
    with postgres() as db:
        system = new_system(db)
        run = add_run(db, system, 1)
        identifier = add_index(db, system, run)
        chain = asset_documents.source_archives(db, db.get(ReviewRun, run))
        db.commit()
    section = " ".join(f"t{term:03}" for term in range(256))
    remainder = " ".join(f"r{term:03}" for term in range(64))
    proposed = [block(run, section, "a") for _ in range(781)] + [block(run, remainder, "a"), block(run, "spill", "a")]
    records, coverage = asset_index.prepare_documents(proposed, {"errors": []})
    assert coverage["terms"] == 200000 and coverage["blocks"] == 782 and coverage["truncated"]
    runtime = asset_runtime.AssetRuntime(postgres)
    runtime._publish_index(*claim(postgres), chain, records, coverage, None, time.monotonic() + 30)
    with postgres() as db:
        published = db.get(AssetIndex, identifier)
        assert published.status == "ready" and published.documents_status == "partial"
        first_id = db.scalar(select(func.min(AssetDocumentBlock.id)))
        assert db.scalar(select(func.count()).select_from(AssetDocumentTerm)) == 200000
        published.status = "pending"
        db.commit()
    runtime._publish_index(*claim(postgres), chain, records, coverage, None, time.monotonic() + 30)
    with postgres() as db:
        retried = db.get(AssetIndex, identifier)
        assert retried.status == "failed" and retried.error_code == "ASSET_DOCUMENT_COVERAGE_INCOMPLETE"
        assert retried.documents_status == "partial"
        assert db.scalar(select(func.min(AssetDocumentBlock.id))) == first_id
        assert decode(retried.coverage_json)["documents"] == coverage


@pytest.mark.parametrize("code,body", [
    (1, '{"blocks": [], "error_code": null, "coverage": {"errors": [], "members": [], "truncated": false, "files": 0, "completed": 0}}'),
    (0, '{"blocks": ['), (0, None),
])
def test_failed_worker_cannot_supply_a_candidate(tmp_path, code, body):
    path = tmp_path / "result.json"
    if body is not None:
        path.write_text(body, encoding="utf-8")
    with pytest.raises(asset_runtime.IndexAttemptError, match="ASSET_INDEX_WORKER_FAILED"):
        asset_runtime._worker_result(path, code)


def test_cleanup_retries_if_a_child_disappears_or_is_temporarily_locked(uploads, monkeypatch):
    token = uuid4().hex
    workspace = uploads / ".asset-index-work" / token
    workspace.mkdir(parents=True)
    (workspace / "source.json").touch()
    remove = asset_runtime.shutil.rmtree
    transient = iter((FileNotFoundError("temporary child"), PermissionError("sharing violation")))

    def rmtree(path):
        if failure := next(transient, None):
            raise failure
        remove(path)

    with monkeypatch.context() as patch:
        patch.setattr(asset_runtime.shutil, "rmtree", rmtree)
        asset_runtime._cleanup_workspace(token)
    assert not workspace.exists()


def test_concurrent_claims_heartbeat_expiry_and_stale_token(postgres, uploads):
    _, run_id, index_id = previous_snapshot(postgres, uploads)
    barrier = Barrier(2)

    def take_claim():
        barrier.wait(timeout=5)
        return claim(postgres, 120)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: take_claim(), range(2)))
    old = next(item for item in results if item)
    assert results.count(None) == 1 and old[0] == index_id
    with postgres() as db:
        assert db.get(AssetIndex, index_id).heartbeat_at is not None
        db.execute(update(AssetIndex).where(AssetIndex.id == index_id).values(heartbeat_at=datetime.utcnow() - timedelta(seconds=20)))
        db.commit()
        assert asset_runtime.recover_index_claims(db, timeout=1) == []
        db.commit()
        db.execute(update(AssetIndex).where(AssetIndex.id == index_id).values(heartbeat_at=datetime.utcnow() - timedelta(seconds=121)))
        db.commit()
        assert asset_runtime.recover_index_claims(db, timeout=500) == [old[1]]
        db.commit()
    new = claim(postgres)
    assert new and new != old
    runtime = asset_runtime.AssetRuntime(postgres)
    runtime.run_index(*old)
    snapshot, blocks, terms = state(postgres, index_id)
    assert snapshot.status == "building" and snapshot.lease_token == new[1] and "previous-marker" in terms
    assert blocks[0][1] == run_id


def test_real_workers_snapshot_cache_private_upload_and_owned_gap(postgres, uploads, monkeypatch, capfd):
    with postgres() as db:
        system = new_system(db)
        path = archive(uploads, "full.zip", {"原件/1.手册/deploy.txt": "old", "原件/1.手册/kept.txt": "same"})
        base = add_run(db, system, 1, path)
        add_run(db, system, 2, category="M")
        manual = add_run(db, system, 3, kind="force_pass", domain_number=2)
        path = archive(uploads, "recheck.zip", {"复审/1.手册/deploy.txt": "timeout", "复审/1.手册/new.txt": "same",
                                               "11．1 系统后台账号.xlsx": "hidden-fake-secret"})
        run = add_run(db, system, 4, path, kind="recheck", domain_number=3, base=manual)
        index = add_index(db, system, run)
        assert [source["run_id"] for source in asset_documents.source_archives(db, db.get(ReviewRun, run))] == [base, run]
        db.commit()

    def material_timeout(handler):
        # Rotate the parent's configuration during the attempt.
        context.update(LOCAL)
        status, body, headers = error("DOCUMENT_PROCESSING_TIMEOUT", 504)
        handler.send_response(status)
        for key, value in headers.items():
            handler.send_header(key, value)
        handler.end_headers()
        handler.wfile.write(body)

    first = response(success_response("nginx 启动 same"), request_id="f" * 32)
    with service(material_timeout, first) as (url, requests):
        context = values(url)
        monkeypatch.setattr(config, "_settings_provider", lambda: dict(context))
        asset_runtime.AssetRuntime(postgres).run_index(*claim(postgres))
    built, records, vocabulary = state(postgres, index)
    assert [(request.files[0][1], request.files[0][2]) for request in requests] == [("material.txt", b"timeout"), ("material.txt", b"same")]
    assert all(request.headers["Authorization"] == "Bearer test-document-credential" for request in requests)
    assert built.status == "ready" and built.documents_status == "partial" and built.lease_token is None
    assert {(record[1], record[2]) for record in records} == {(base, "原件/1.手册/kept.txt"), (run, "复审/1.手册/new.txt")}
    assert "nginx" in vocabulary
    coverage = decode(built.coverage_json)["documents"]
    assert coverage["errors"][0]["request_id"] == REQUEST_ID
    assert coverage["errors"][0]["source_run_id"] == run and coverage["errors"][0]["status"] == 504
    assert "hidden-fake-secret" not in built.coverage_json
    logs = capfd.readouterr()
    assert "hidden-fake-secret" not in logs.out + logs.err
    assert list((uploads / ".asset-index-work").iterdir()) == []


@pytest.fixture
def snapshot_service():
    from test_document_text_service import _text_server

    text = "host-a 启动 newer-marker"
    with _text_server() as (url, replies, _requests):
        replies[text.encode()] = (200, success_response(text))
        yield url


def test_service_failure_and_repeated_cli_retry_preserve_history(postgres, uploads, snapshot_service):
    _, run, index = previous_snapshot(postgres, uploads)
    old, old_blocks, old_terms = state(postgres, index)
    with service(error("UNAUTHORIZED", 401)) as (url, requests), config.settings_scope(values(url)):
        asset_runtime.AssetRuntime(postgres).run_index(*claim(postgres))
    failed, failed_blocks, failed_terms = state(postgres, index)
    assert len(requests) == 1 and failed.status == "failed" and failed.error_code == "UNAUTHORIZED"
    assert failed.documents_status == "ready" and failed_blocks == old_blocks and failed_terms == old_terms
    failed_coverage = decode(failed.coverage_json)
    assert failed_coverage["documents"] == decode(old.coverage_json)["documents"]
    assert failed_coverage["documents_attempt"]["errors"][0]["request_id"] == REQUEST_ID
    cmd = [sys.executable, "-B", str(config.BACKEND_DIR / "scripts/backfill_asset_indexes.py"), "--apply", "--retry-failed", "--run-id", str(run)]
    env = {**os.environ, "DATABASE_URL": postgres.kw["bind"].url.render_as_string(hide_password=False)}
    subprocess.run(cmd, env=env, check=True, capture_output=True, timeout=20)
    identifier, token = claim(postgres)
    subprocess.run(cmd, env=env, check=True, capture_output=True, timeout=20)
    assert state(postgres, index)[0].lease_token == token
    with config.settings_scope(values(snapshot_service)):
        asset_runtime.AssetRuntime(postgres).run_index(identifier, token)
    rebuilt, rebuilt_blocks, rebuilt_terms = state(postgres, index)
    assert rebuilt.status == rebuilt.documents_status == "ready" and rebuilt.error_code is None
    assert "documents_attempt" not in decode(rebuilt.coverage_json)
    assert rebuilt_blocks != old_blocks and "newer-marker" in rebuilt_terms


def test_failed_write_rolls_back_blocks_terms_and_published_coverage(postgres, uploads, snapshot_service):
    _, run, index = previous_snapshot(postgres, uploads)
    old, old_blocks, old_terms = state(postgres, index)
    with postgres() as db:
        db.execute(text("ALTER TABLE asset_document_blocks ADD CONSTRAINT test_rebuild_write CHECK (content NOT LIKE '%newer-marker%')"))
        db.commit()
    with config.settings_scope(values(snapshot_service)):
        asset_runtime.AssetRuntime(postgres).run_index(*claim(postgres))
    failed, records, terms = state(postgres, index)
    assert failed.error_code == "ASSET_INDEX_WRITE_FAILED" and failed.documents_status == "ready"
    assert records == old_blocks and terms == old_terms
    assert decode(failed.coverage_json)["documents"] == decode(old.coverage_json)["documents"]
    with postgres() as db:
        assert asset_index.index_states(db, run_ids=[run])[0]["documents_status"] == "ready"


def test_reader_sees_same_snapshot_during_replacement(postgres, uploads, monkeypatch):
    system, run, index = previous_snapshot(postgres, uploads)
    _, old_records, old_terms = state(postgres, index)
    runtime = asset_runtime.AssetRuntime(postgres)
    identifier, token = claim(postgres)
    with postgres() as db:
        db.get(AssetIndex, index).assets_status = "ready"
        db.add(AssetFact(index_id=index, source_run_id=run, name="host-a", kind="middleware", data_json="{}", source_json="{}"))
        add_run(db, system, 2)
        chain = asset_documents.source_archives(db, db.get(ReviewRun, run))
        db.commit()
    new_blocks, coverage = asset_index.prepare_documents([block(run, "host-a nginx 启动 newer-marker")], {"errors": []})
    deleted, commit_allowed = Event(), Event()

    def wait_after_delete(_conn, _cursor, statement, *_params):
        if statement.startswith("DELETE FROM asset_document_blocks"):
            deleted.set()
            assert commit_allowed.wait(10)

    engine = postgres.kw["bind"]
    event.listen(engine, "after_cursor_execute", wait_after_delete)
    request = {"question": "host-a 启动命令", "scope": {"system_id": system, "run_ids": [run]}, "_intent": {"intent": "details"}}
    evidence_seen = []

    def model(_instructions, payload, *_args):
        evidence_seen.extend(item["text"] for item in payload["evidence"])
        return {"entries": []}

    def candidates(db, row, requested):
        commit_allowed.set()
        publisher.result(timeout=10)
        return original(db, row, requested)

    original = asset_answer.document_candidates
    monkeypatch.setattr(asset_answer, "document_candidates", candidates)
    monkeypatch.setattr(asset_answer.asset_qa_ai, "request_json", model)
    try:
        with ThreadPoolExecutor() as executor:
            publisher = executor.submit(runtime._publish_index, identifier, token, chain, new_blocks, coverage, None, time.monotonic() + 30)
            assert deleted.wait(10)
            try:
                before, records, terms = state(postgres, index)
                assert before.documents_status == "ready" and records == old_records and terms == old_terms
                result, _, status = asset_answer.execute_query(postgres, request, {}, time.monotonic() + 10, lambda: False)
                assert status == "succeeded" and result["index_state"][0]["review_run_id"] == run
                state_through_query = result["index_state"][0]["coverage"]["documents"]
                assert state_through_query["bytes"] != coverage["bytes"]
            finally:
                commit_allowed.set()
    finally:
        event.remove(engine, "after_cursor_execute", wait_after_delete)
    assert evidence_seen == ["host-a 启动 previous-marker"]
    after, records, terms = state(postgres, index)
    assert after.status == "ready" and after.lease_token is None
    assert "newer-marker" in terms and "previous-marker" not in terms and records != old_records


def test_deleted_source_prevents_stale_candidate_publication(postgres, uploads):
    runtime = asset_runtime.AssetRuntime(postgres)
    with postgres() as db:
        system = new_system(db)
        base = add_run(db, system, 1)
        run = add_run(db, system, 2, kind="recheck")
        identifier = add_index(db, system, run)
        asset_index.publish_documents(db, db.get(AssetIndex, identifier), [block(run, "already available")], {"errors": []})
        db.get(AssetIndex, identifier).status = "pending"
        chain = asset_documents.source_archives(db, db.get(ReviewRun, run))
        db.commit()
    _, token = claim(postgres)
    with postgres() as db:
        db.delete(db.get(ReviewRun, base))
        db.commit()
    prepared, coverage = asset_index.prepare_documents([block(base, "now missing")], {"errors": []})
    runtime._publish_index(identifier, token, chain, prepared, coverage, None, time.monotonic() + 30)
    index, records, _ = state(postgres, identifier)
    assert index.status == "failed" and index.error_code == "ASSET_INDEX_SOURCE_CHANGED"
    assert index.documents_status == "ready" and records[0][1] == run


def _eventually(check, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.05)
    raise AssertionError("Expected process or database state did not arrive")


def _process_group(process):
    if sys.platform == "win32":
        import win32job

        return list(win32job.QueryInformationJobObject(process.job, win32job.JobObjectBasicProcessIdList))
    return _descendants(process.process.pid)


def _descendants(pid):
    path = Path(f"/proc/{pid}/task/{pid}/children")
    try:
        children = [int(value) for value in path.read_text(encoding="ascii").split()]
    except FileNotFoundError:
        children = []
    return [pid, *(descendant for child in children for descendant in _descendants(child))]


def _pid_active(pid):
    if sys.platform == "win32":
        import pywintypes
        import win32api
        import win32con
        import win32event

        try:
            handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
        except pywintypes.error as exc:
            if exc.winerror != 87:
                raise
            return False
        try:
            return win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_TIMEOUT
        finally:
            handle.Close()
    try:
        return Path(f"/proc/{pid}/stat").read_text(encoding="ascii").rsplit(")", 1)[1].strip()[0] != "Z"
    except FileNotFoundError:
        return False


def _coordinator_child(mode, identifier, token, marker, control):
    from db.session import SessionLocal, engine
    from services.process_control import InstanceLock

    coordinator = InstanceLock("coordinator")
    assert coordinator.acquire()
    runtime = asset_runtime.AssetRuntime(SessionLocal)
    marker, control = Path(marker), Path(control)
    deadline = None
    try:
        if mode == "recover":
            runtime.index_loop = runtime.question_loop = lambda: None
            runtime.start()
            runtime.stop(wait=True)
            return
        if mode == "delete":
            def wait_after_delete(_connection, _cursor, statement, *_args):
                if statement.startswith("DELETE FROM asset_document_blocks"):
                    marker.touch()
                    time.sleep(55)

            event.listen(engine, "after_cursor_execute", wait_after_delete)
        else:
            def observe_worker():
                def children():
                    with runtime.guard:
                        process = next(iter(runtime.processes), None)
                    if process is None:
                        return None
                    pids = _process_group(process)
                    return pids if len(pids) >= (2 if sys.platform == "win32" else 4) else None

                pids = _eventually(children, 40)
                output = marker.with_suffix(".tmp")
                output.write_text(json.dumps(pids), encoding="utf-8")
                output.replace(marker)
                if mode == "stop":
                    _eventually(control.exists, 50)
                    runtime.stop()

            observer = Thread(target=observe_worker, daemon=True)
            observer.start()
        if mode == "timeout":
            launch = asset_runtime.OwnedProcess

            def overrun(operation, arguments, **kwargs):
                # Keep the real nested parser blocked beyond the coordinator's deadline.
                return launch(operation, [*arguments[:-1], str(float(arguments[-1]) + 35)], **kwargs)

            asset_runtime.OwnedProcess = overrun
            deadline = time.monotonic() + 42
        runtime.run_index(int(identifier), token, deadline=deadline)
    finally:
        coordinator.close()
        engine.dispose()


def _coordinator_process(factory, mode, claim_value, tmp_path, document_url=""):
    marker, control = tmp_path / f"{mode}.json", tmp_path / f"{mode}.stop"
    env = {
        **os.environ,
        "DATABASE_URL": factory.kw["bind"].url.render_as_string(hide_password=False),
        "PYTHONPATH": os.pathsep.join((str(config.BACKEND_DIR / "tests"), str(config.BACKEND_DIR))),
        "DOCUMENT_SERVICE_URL": document_url,
        "DOCUMENT_SERVICE_TOKEN": "test-document-credential" if document_url else "",
    }
    args = [sys.executable, "-B", "-c", "import sys; from test_asset_document_index import _coordinator_child; _coordinator_child(*sys.argv[1:])",
            mode, str(claim_value[0]), claim_value[1], str(marker), str(control)]
    process = subprocess.Popen(args, cwd=config.BACKEND_DIR, env=env,
                               creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    return process, marker, control


@pytest.mark.parametrize("mode", ["crash", "stop", "timeout"])
def test_coordinator_exit_reaps_real_parser_and_recovers_lease(postgres, uploads, tmp_path, mode):
    _, _, index = previous_snapshot(postgres, uploads)
    previous, old_blocks, old_terms = state(postgres, index)
    own = claim(postgres)
    claim_heartbeat = state(postgres, index)[0].heartbeat_at
    started, allow_reply = Event(), Event()

    def stall(_handler):
        started.set()
        allow_reply.wait(55)

    with service(stall) as (url, _requests):
        coordinator, marker, control = _coordinator_process(postgres, mode, own, tmp_path, url)
        try:
            assert started.wait(40)
            pids = _eventually(lambda: json.loads(marker.read_text()) if marker.exists() else None)
            assert all(_pid_active(pid) for pid in pids)
            if mode != "timeout":
                _eventually(lambda: state(postgres, index)[0].heartbeat_at > claim_heartbeat)
            if mode == "crash":
                coordinator.kill()
                assert coordinator.wait(10) != 0
                assert state(postgres, index)[0].lease_token == own[1]
            else:
                if mode == "stop":
                    control.touch()
                assert coordinator.wait(50) == 0
            _eventually(lambda: not any(_pid_active(pid) for pid in pids))
        finally:
            allow_reply.set()
            if coordinator.poll() is None:
                coordinator.kill()
                coordinator.wait(10)
    if mode == "crash":
        recovery, _, _ = _coordinator_process(postgres, "recover", own, tmp_path)
        assert recovery.wait(40) == 0
    recovered, blocks, terms = state(postgres, index)
    assert recovered.lease_token is None
    if mode == "timeout":
        assert recovered.status == "failed" and recovered.error_code == "ASSET_INDEX_TIMEOUT"
    else:
        assert recovered.status == "pending"
    assert decode(recovered.coverage_json)["documents"] == decode(previous.coverage_json)["documents"]
    assert blocks == old_blocks and terms == old_terms
    assert list((uploads / ".asset-index-work").iterdir()) == []


def test_os_process_death_after_delete_rolls_back_publish(postgres, uploads, tmp_path, snapshot_service):
    _, _, index = previous_snapshot(postgres, uploads)
    old, old_blocks, old_terms = state(postgres, index)
    own = claim(postgres)
    coordinator, marker, _ = _coordinator_process(postgres, "delete", own, tmp_path, snapshot_service)
    try:
        _eventually(marker.exists, 40)
        during, blocks, terms = state(postgres, index)
        assert during.documents_status == "ready" and blocks == old_blocks and terms == old_terms
    finally:
        if coordinator.poll() is None:
            coordinator.kill()
        assert coordinator.wait(10) != 0
    after, blocks, terms = state(postgres, index)
    assert after.status == "building" and after.lease_token == own[1]
    assert decode(after.coverage_json)["documents"] == decode(old.coverage_json)["documents"]
    assert blocks == old_blocks and terms == old_terms
    recovery, _, _ = _coordinator_process(postgres, "recover", own, tmp_path)
    assert recovery.wait(40) == 0
    with config.settings_scope(values(snapshot_service)):
        asset_runtime.AssetRuntime(postgres).run_index(*claim(postgres))
    rebuilt, _, terms = state(postgres, index)
    assert rebuilt.documents_status == rebuilt.status == "ready" and "newer-marker" in terms


def test_live_document_image_indexes_all_supported_formats(postgres, uploads, tmp_path):
    prefix = "ASSET_TEST_LIVE_DOCUMENT" if "ASSET_TEST_LIVE_DOCUMENT_URL" in os.environ else "TEST_DOCUMENT_SERVICE"
    url, token = os.environ.get(prefix + "_URL"), os.environ.get(prefix + "_TOKEN")
    if not url or not token:
        pytest.skip("未配置独立文档服务镜像")
    from docx import Document
    from openpyxl import Workbook
    import pymupdf

    word = Document()
    word.add_paragraph("word-marker deployment command")
    word_path = tmp_path / "sample.docx"
    word.save(word_path)
    excel = Workbook()
    excel.active.append(["Host", "Command"])
    excel.active.append(["spreadsheet-marker", "Start service"])
    sheet_path = tmp_path / "sample.xlsx"
    excel.save(sheet_path)
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((80, 80), "pdf-marker deployment command")
        pdf_data = pdf.tobytes()
    source = archive(uploads, "formats.zip", {"1.手册/sample.docx": word_path.read_bytes(), "1.手册/sample.xlsx": sheet_path.read_bytes(),
                                              "1.手册/sample.pdf": pdf_data, "1.手册/sample.txt": "txt-marker deployment command"})
    with postgres() as db:
        system = new_system(db)
        run = add_run(db, system, 1, source)
        index = add_index(db, system, run)
        db.commit()
    with config.settings_scope(values(url, token)):
        asset_runtime.AssetRuntime(postgres).run_index(*claim(postgres))
    row, records, vocabulary = state(postgres, index)
    assert row.status == row.documents_status == "ready", row.coverage_json
    assert len({Path(record[2]).suffix for record in records}) == 4
    assert {"word-marker", "spreadsheet-marker", "pdf-marker", "txt-marker"} <= vocabulary
