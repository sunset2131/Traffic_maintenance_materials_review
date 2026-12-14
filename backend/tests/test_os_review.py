import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db.init_db as database_init
import workbook_extraction_router as extraction_router
from db.models import Base, ReviewRun, System, WorkbookExtraction
from pipeline.archive_handler import sanitize_os_account_workbook_bytes, sanitize_os_account_workbooks
from pipeline.domain_detector import detect_domain
from pipeline.orchestrator import load_rules, load_synonyms, match_check_items
from pipeline import ai_extractor, orchestrator
from services import workbook_extraction_service as extraction
from services.source_evidence import _read_source_member


def workbook_bytes(workbook):
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def account_bytes(password="secret-value", purpose="维护"):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "主机账号清单"
    sheet.append(["主机名", "主机IP", "用户名", "密码", "用途", "引用"])
    sheet.append(["app-01", "10.1.2.3", "root", password, purpose, "=D2"])
    sheet["E2"].comment = Comment(password, "author")
    return workbook_bytes(workbook)


def device_bytes(extra_sheet=False):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "交维设备清单"
    sheet.append(["业务IP", "操作系统类型及版本", "登陆端口"])
    sheet.append(["10.1.2.3", "Redhat 7.9", 22])
    for name in ("文件系统规划", "用户规划", "网络映射关系"):
        workbook.create_sheet(name).append(["字段", "值"])
    if extra_sheet:
        workbook.create_sheet("新增工作表").append(["新增字段"])
    return workbook_bytes(workbook)


def archive_bytes(files):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


class OSReviewTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.engine = create_engine(f"sqlite:///{(self.root / 'test.db').as_posix()}")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def create_run(self, db, system, number):
        run = ReviewRun(system_id=system.id, run_no=number, review_type="full", status="failed", result_message="failed", domain="OS", system_name=system.system_name, merged_report_json="{}", raw_report_json="{}")
        db.add(run)
        db.flush()
        return run

    def create_system(self, db):
        system = System(system_key="test_OS", system_name="测试", normalized_name="测试", domain="OS")
        db.add(system)
        db.flush()
        return system

    def extract(self, password="secret-value", purpose="维护", extra_sheet=False):
        return extraction.extract_workbooks(archive_bytes({
            "测试系统_OS/" + extraction.TEMPLATES["OS"]["devices"]: device_bytes(extra_sheet),
            "测试系统_OS/" + extraction.TEMPLATES["OS"]["accounts"]: account_bytes(password, purpose),
            "6.监控交接/6.1 监控接入清单.xlsx": device_bytes(),
        }), "OS")

    def test_extracts_all_sheets_and_removes_secret_and_formula(self):
        result = self.extract()
        self.assertEqual(set(result), {"devices", "accounts"})
        self.assertEqual([sheet["name"] for sheet in result["devices"]["sheets"]], ["交维设备清单", "文件系统规划", "用户规划", "网络映射关系"])
        account = result["accounts"]
        self.assertIsNone(account["summary_input"])
        self.assertNotIn("secret-value", json.dumps(result))
        self.assertNotIn("密码", account["sheets"][0]["headers"])
        self.assertEqual(account["sheets"][0]["headers"], ["主机名", "主机IP", "用户名", "用途"])
        self.assertEqual(account["sheets"][0]["rows"][0]["values"], ["app-01", "10.1.2.3", "root", "维护"])

    def test_account_title_is_removed_and_original_row_numbers_survive(self):
        book = Workbook()
        sheet = book.active
        sheet.append(["synthetic-private-title"])
        sheet.append([])
        sheet.append(["主机IP", "登录密码＊", "用户名", "用途", "其他"])
        sheet.append(["10.1.2.3", "synthetic-private-pass", "operator", "=B4", "synthetic-private-extra"])
        sheet.append(["10.1.2.4", "other", "operator", "维护"])
        table = extraction.parse_workbook(workbook_bytes(book), "accounts", "11.1 主机账号清单.xlsx")["sheets"][0]
        self.assertEqual(table["headers"], ["主机IP", "用户名", "用途"])
        self.assertEqual(table["rows"], [
            {"row_number": 4, "values": ["10.1.2.3", "operator", None]},
            {"row_number": 5, "values": ["10.1.2.4", "operator", "维护"]},
        ])

    def test_account_column_mapping_rejects_ambiguous_headers(self):
        for headers in (
            ["用户名", "用户名", "密码"],
            ["用户名", "主机IP", "IP"],
            ["账号", "口令"],
            ["用户名", "未知列"],
        ):
            with self.subTest(headers=headers):
                book = Workbook()
                book.active.append(headers)
                book.active.append(["sample"] * len(headers))
                with self.assertRaises(ValueError):
                    sanitize_os_account_workbook_bytes(workbook_bytes(book))

    def test_sanitized_account_text_cannot_become_a_formula(self):
        book = Workbook()
        sheet = book.active
        sheet.append(["密码", "用户名", "用途"])
        sheet.append(["password", "operator", "=A2"])
        sheet["C2"].data_type = "s"
        safe = load_workbook(io.BytesIO(sanitize_os_account_workbook_bytes(workbook_bytes(book))))
        try:
            self.assertEqual(safe.active["B2"].value, "=A2")
            self.assertEqual(safe.active["B2"].data_type, "s")
            self.assertTrue(safe.active["B2"].alignment.wrap_text)
            self.assertEqual(safe.active.page_setup.fitToWidth, 1)
        finally:
            safe.close()

    def test_history_changes_inheritance_and_api(self):
        with self.Session() as db:
            system = self.create_system(db)
            first = self.create_run(db, system, 1)
            extraction.stage_run_extractions(db, first, self.extract())
            db.flush()
            original = extraction.list_run_extractions(db, system.id, first.id)
            second = self.create_run(db, system, 2)
            extraction.stage_run_extractions(db, second, self.extract("changed-secret"), inherit_from_run_id=first.id)
            db.flush()
            self.assertEqual(extraction.list_run_extractions(db, system.id, second.id)["workbooks"]["accounts"]["changes"]["status"], "unchanged")
            third = self.create_run(db, system, 3)
            extraction.stage_run_extractions(db, third, self.extract("changed-secret", "备份", True), inherit_from_run_id=second.id)
            db.flush()
            latest = extraction.list_run_extractions(db, system.id, third.id)
            self.assertEqual(latest["workbooks"]["accounts"]["changes"]["changed"], ["主机账号清单"])
            self.assertEqual(latest["workbooks"]["devices"]["changes"]["added"], ["新增工作表"])
            fourth = self.create_run(db, system, 4)
            extraction.stage_run_extractions(db, fourth, {}, inherit_from_run_id=third.id)
            db.flush()
            self.assertEqual(extraction.list_run_extractions(db, system.id, fourth.id)["workbooks"]["devices"]["status"], "inherited")
            fifth = self.create_run(db, system, 5)
            extraction.stage_run_extractions(db, fifth, {"devices": {"status": "failed", "error_code": "WORKBOOK_INVALID"}}, inherit_from_run_id=fourth.id)
            db.flush()
            self.assertEqual(extraction.list_run_extractions(db, system.id, fifth.id)["workbooks"]["devices"]["status"], "stale")
            self.assertEqual(extraction.list_run_extractions(db, system.id, first.id), original)
            for snapshot in db.query(WorkbookExtraction).all():
                self.assertNotIn("secret", snapshot.sheets_json + snapshot.comparison_json + snapshot.changes_json)
                self.assertIsNone(snapshot.summary_status)
            system.latest_run_id = fifth.id
            db.commit()
            system_id, first_id = system.id, first.id
        app = FastAPI()
        app.include_router(extraction_router.router, prefix="/api")
        with patch.object(extraction_router, "SessionLocal", self.Session), TestClient(app) as client:
            response = client.get(f"/api/systems/{system_id}/extractions?run_id={first_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()["workbooks"]), {"devices", "accounts"})

    def test_missing_ambiguous_and_invalid_workbooks(self):
        self.assertTrue(all(item["status"] == "missing" for item in extraction.extract_workbooks(archive_bytes({}), "OS").values()))
        path = extraction.TEMPLATES["OS"]["accounts"]
        duplicate = extraction.extract_workbooks(archive_bytes({"a/" + path: account_bytes(), "b/" + path: account_bytes()}), "OS")
        self.assertEqual(duplicate["accounts"]["status"], "ambiguous")
        invalid = extraction.extract_workbooks(archive_bytes({path: b"invalid"}), "OS")
        self.assertEqual(invalid["accounts"]["status"], "failed")

    def test_all_os_partial_directories_and_rules(self):
        rules = [rule for rule in load_rules() if "OS" in rule["domains"]]
        self.assertEqual(len(rules), 11)
        synonyms = load_synonyms()
        for index, rule in enumerate(rules, 1):
            partial = self.root / str(index)
            (partial / f"{index}.{rule['name']}").mkdir(parents=True)
            detected = detect_domain(str(partial))
            self.assertEqual(detected["domain"], "OS")
            with self.assertLogs("pipeline.orchestrator", level="WARNING"):
                items = match_check_items("OS", detected["check_dirs"], load_rules())
            self.assertEqual(len(items), 11)
            self.assertTrue(all(field in synonyms for field in rule["required_fields"]), rule["name"])
            self.assertNotIn("密码", rule["required_fields"])

    def test_sanitizes_ai_source_and_evidence_without_changing_archive(self):
        content = account_bytes()
        directory = self.root / "11.后台账号"
        directory.mkdir()
        source = directory / "11.1 主机账号清单.xlsx"
        source.write_bytes(content)
        sanitize_os_account_workbooks(str(self.root))
        workbook = load_workbook(source)
        self.assertNotIn("secret-value", repr(list(workbook.active.values)))
        self.assertTrue(all(cell.comment is None for row in workbook.active for cell in row))
        workbook.close()
        archive = self.root / "original.zip"
        path = extraction.TEMPLATES["OS"]["accounts"]
        archive.write_bytes(archive_bytes({path: content}))
        with zipfile.ZipFile(archive) as original:
            preview = _read_source_member(original, original.getinfo(path), path)
        workbook = load_workbook(io.BytesIO(preview))
        self.assertNotIn("secret-value", repr(list(workbook.active.values)))
        workbook.close()
        with zipfile.ZipFile(archive) as original:
            self.assertEqual(original.read(path), content)

    def test_sanitization_precedes_material_classification_and_review(self):
        directory = self.root / "11.后台账号"
        directory.mkdir()
        source = directory / "11.1 主机账号清单.xlsx"
        source.write_bytes(account_bytes())
        def inspect_material(*args, **kwargs):
            workbook = load_workbook(source)
            self.assertNotIn("secret-value", repr(list(workbook.active.values)))
            self.assertNotIn("密码", list(workbook.active.values)[0])
            workbook.close()
            return None
        def inspect_review(*args, **kwargs):
            inspect_material()
            return [], [], []
        with patch.object(orchestrator, "extract_and_filter", return_value=str(self.root)), patch.object(orchestrator, "build_material_index", side_effect=inspect_material), patch.object(orchestrator, "_run_check_items", side_effect=inspect_review), patch.object(orchestrator, "analyze_coverage", return_value={}):
            with self.assertLogs("pipeline.orchestrator", level="WARNING"):
                report = orchestrator.run(b"archive", target_item_names=["后台账号"])
        self.assertEqual(report["domain"], "S")
        self.assertEqual(report["review_domain"], "S-OS")
        self.assertEqual(report["system_type"], "OS纳管")

    def test_os_semantic_criteria_reach_field_extraction_prompt(self):
        rule = next(rule for rule in load_rules() if rule["name"] == "主机镜像配置")
        docs = [{"file_name": "源配置.txt", "path": "源配置.txt", "content": "Windows采用WSUS更新方案。"}]
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({f:{"found":False} for k in ("required_fields","optional_fields","critical_fields") for f in rule.get(k,[])} )))])
        with patch.object(ai_extractor, "create_chat_completion", return_value=response) as request:
            ai_extractor.extract_fields(rule, docs, load_synonyms())
        prompt = request.call_args.kwargs["messages"][1]["content"]
        self.assertIn("Windows允许WSUS", prompt)
        self.assertIn("不能将未填写或缺失猜测为不适用", prompt)

    def test_invalid_account_source_is_excluded_before_ai(self):
        directory = self.root / "11.后台账号"
        directory.mkdir()
        source = directory / "11.1 主机账号清单.xlsx"
        source.write_bytes(b"invalid account file")
        with self.assertLogs("pipeline.archive_handler", level="WARNING"):
            sanitize_os_account_workbooks(str(self.root))
        self.assertFalse(source.exists())

    def test_old_constraint_migration_preserves_rows_and_indexes(self):
        with self.Session() as db:
            system = self.create_system(db)
            run = self.create_run(db, system, 1)
            system_id, run_id = system.id, run.id
            db.commit()
        with self.engine.begin() as connection:
            definition = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE name='workbook_extractions' AND type='table'").scalar_one()
            connection.exec_driver_sql("DROP TABLE workbook_extractions")
            connection.exec_driver_sql(definition.replace("'interfaces', 'assets', 'devices', 'accounts'", "'interfaces', 'assets'"))
            connection.exec_driver_sql("CREATE INDEX custom_snapshot_index ON workbook_extractions(status)")
        with self.Session() as db:
            db.add(WorkbookExtraction(system_id=system_id, review_run_id=run_id, workbook_type="interfaces", status="ready", sheets_json='[{"name":"old"}]'))
            db.commit()
        with patch.object(database_init, "engine", self.engine):
            database_init._migrate_workbook_extractions()
            database_init._migrate_workbook_extractions()
        self.assertIn("custom_snapshot_index", {index["name"] for index in inspect(self.engine).get_indexes("workbook_extractions")})
        with self.Session() as db:
            old = db.query(WorkbookExtraction).one()
            self.assertEqual(old.sheets_json, '[{"name":"old"}]')
            run = self.create_run(db, db.get(System, system_id), 2)
            extraction.stage_run_extractions(db, run, self.extract())
            db.commit()
            self.assertEqual(set(extraction.list_run_extractions(db, system_id, run.id)["workbooks"]), {"devices", "accounts"})

    def test_updated_real_os_template(self):
        from material_template_router import TEMPLATE_DIR, TEMPLATES
        from pipeline.archive_handler import _fix_filename

        download = TEMPLATE_DIR / TEMPLATES["os-v1"]["filename"]
        root = download.with_suffix("")
        self.assertFalse(list(root.rglob("1.3*")))
        result = extraction.extract_workbooks(download.read_bytes(), "OS", new_review=True)
        self.assertTrue(all(item["status"] == "ready" for item in result.values()))
        devices = {sheet["name"]: sheet["headers"] for sheet in result["devices"]["sheets"]}
        self.assertEqual(len(devices), 6)
        self.assertEqual(len(devices["云主机清单"]), 29)
        self.assertEqual(len(devices["物理主机清单"]), 39)
        self.assertIn("存储网IP", devices["云主机清单"])
        self.assertNotIn("密码", result["accounts"]["sheets"][0]["headers"])
        with zipfile.ZipFile(download) as archive:
            members = {_fix_filename(entry): entry for entry in archive.infolist()}
            self.assertFalse(any(Path(name).name.startswith("1.3") for name in members))
            for path in root.rglob("*"):
                if path.is_file() and not path.name.startswith("~$"):
                    self.assertEqual(archive.read(members[path.relative_to(root).as_posix()]), path.read_bytes())


if __name__ == "__main__":
    unittest.main()
