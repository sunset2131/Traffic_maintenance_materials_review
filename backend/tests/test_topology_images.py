import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook
from openpyxl.drawing.image import Image as WorkbookImage
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import workbook_extraction_router as api
from db.models import Base, ReviewRun, ReviewTask, System
from pipeline.ai_decision import SCORE_LIMITS, make_decision
from pipeline.orchestrator import _topology_field
from services.topology_image import TOPOLOGY_SHEET
from services.workbook_extraction_service import TEMPLATES, compare_sheets, extract_workbooks, stage_run_extractions


def _workbook_picture(color, sheet_name=TOPOLOGY_SHEET):
    picture = BytesIO()
    Image.new("RGB", (64, 40), color).save(picture, "PNG")
    raw_picture = picture.getvalue()
    picture.seek(0)
    workbook = Workbook()
    workbook.active.title = "系统信息"
    workbook.active.append(["系统名称"])
    workbook.active.append(["正式系统"])
    hosts = workbook.create_sheet("物理主机清单")
    hosts.append(["主机名", "业务网IPV4"])
    hosts.append(["host01", "192.168.1.8"])
    diagram = workbook.create_sheet(TOPOLOGY_SHEET)
    target = diagram if sheet_name == TOPOLOGY_SHEET else hosts
    target.add_image(WorkbookImage(picture), "B2")
    workbook_data = BytesIO()
    workbook.save(workbook_data)
    workbook.close()
    return workbook_data.getvalue(), raw_picture


def _archive(workbook, domain="B"):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(f"正式系统/{TEMPLATES[domain]['assets']}", workbook)
    return data.getvalue()


def _diagram(assets):
    return next(sheet for sheet in assets["sheets"] if sheet["name"] == TOPOLOGY_SHEET)


class TopologyTests(unittest.TestCase):
    def test_image_only_sheet_and_wrong_sheet(self):
        first, _ = _workbook_picture("blue")
        second, _ = _workbook_picture("green")
        wrong_sheet, _ = _workbook_picture("blue", "物理主机清单")
        first_assets, second_assets, wrong_assets = (
            extract_workbooks(_archive(workbook), "B")["assets"] for workbook in (first, second, wrong_sheet)
        )
        self.assertEqual(_diagram(first_assets)["rows"], [])
        self.assertEqual(len(_diagram(first_assets)["images"]), 1)
        self.assertEqual(_diagram(wrong_assets)["images"], [])
        self.assertEqual(compare_sheets(first_assets["comparison"], second_assets["comparison"], 1)["changed"], [TOPOLOGY_SHEET])
        self.assertNotIn(TOPOLOGY_SHEET, first_assets["summary_input"])

    def test_shipped_example_is_not_submitted_evidence(self):
        from material_template_router import TEMPLATE_DIR, TEMPLATES as RELEASES

        for item in RELEASES.values():
            name = item["filename"]
            if "BM域" not in name and "S域" not in name:
                continue
            domain = "B" if "BM域" in name else "S"
            with self.subTest(archive=name):
                assets = extract_workbooks((TEMPLATE_DIR / name).read_bytes(), domain)["assets"]
                self.assertEqual(_diagram(assets)["images"], [])

    def test_missing_topology_is_critical_and_ai_cannot_fill_it(self):
        workbook, _ = _workbook_picture("blue")
        source = TEMPLATES["B"]["assets"].split("/")[-1]
        with tempfile.TemporaryDirectory() as folder:
            missing = _topology_field(folder, "BM")
            (Path(folder) / source).write_bytes(workbook)
            present = _topology_field(folder, "BM")
            self.assertFalse(_topology_field(folder, "S")["found"])
        self.assertFalse(missing["found"])
        self.assertTrue(present["found"])
        rule = {
            "required_fields": [TOPOLOGY_SHEET],
            "critical_fields": [TOPOLOGY_SHEET],
            "program_verified_fields": [TOPOLOGY_SHEET],
        }
        ai_result = {
            "score_detail": SCORE_LIMITS,
            "semantic_matches": [{
                "required_field": TOPOLOGY_SHEET, "matched": True, "value": "有图",
                "source": source, "evidence": TOPOLOGY_SHEET,
            }],
        }
        text_match = {"found": True, "value": "有图", "source": source, "evidence": TOPOLOGY_SHEET}
        with patch("pipeline.ai_decision._request_ai_score", return_value=ai_result):
            decision = make_decision(rule, {TOPOLOGY_SHEET: missing, "拓扑图": text_match}, [], TOPOLOGY_SHEET, {TOPOLOGY_SHEET: ["拓扑图"]})
            self.assertEqual(decision["critical_missing_fields"], [TOPOLOGY_SHEET])
            self.assertFalse(decision["pass"])
            self.assertNotIn(TOPOLOGY_SHEET, make_decision(rule, {TOPOLOGY_SHEET: present}, [], "")["critical_missing_fields"])

    def test_metadata_inheritance_and_picture_endpoint(self):
        workbook, raw_picture = _workbook_picture("blue")
        material = _archive(workbook)
        parsed = extract_workbooks(material, "B")
        image_id = _diagram(parsed["assets"])["images"][0]["id"]
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        session = sessionmaker(engine)

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / "source.zip"
            original.write_bytes(material)
            with session() as db:
                system = System(system_key="topology_b", system_name="拓扑测试", normalized_name="拓扑测试", domain="B", review_domain="B")
                db.add(system)
                db.flush()
                system_id = system.id
                full = ReviewRun(system_id=system_id, run_no=1, domain_run_no=1, review_type="full", status="passed", result_message="通过",
                                 system_name="拓扑测试", domain="B", review_domain="B", raw_report_json="{}", merged_report_json="{}")
                db.add(full)
                db.flush()
                source_run_id = full.id
                stage_run_extractions(db, full, parsed)
                db.add(ReviewTask(task_type="new_full", status="succeeded", system_id=system_id, review_run_id=full.id, source_file_name="source.zip", source_file_path="source.zip", source_file_size=len(material)))
                inherited = ReviewRun(system_id=system_id, run_no=2, domain_run_no=2, review_type="recheck", status="passed", result_message="通过",
                                      system_name="拓扑测试", domain="B", review_domain="B", raw_report_json="{}", merged_report_json="{}")
                db.add(inherited)
                db.flush()
                stage_run_extractions(db, inherited, inherit_from_run_id=full.id)
                current_run_id = inherited.id
                system.latest_run_id = current_run_id
                db.commit()

            app = FastAPI()
            app.include_router(api.router, prefix="/api")
            root_url = f"/api/systems/{system_id}"
            image_url = f"{root_url}/runs/{source_run_id}/extractions/topology/{image_id}"
            with patch.object(api, "SessionLocal", session), patch("services.source_evidence.UPLOAD_DIR", root), TestClient(app) as client:
                with patch.object(api, "MATERIAL_PRIVACY_REDACTION_ENABLED", True):
                    self.assertEqual(client.get(image_url).status_code, 403)
                with patch.object(api, "MATERIAL_PRIVACY_REDACTION_ENABLED", False):
                    response = client.get(f"{root_url}/extractions/metadata", params={"run_id": current_run_id})
                    self.assertEqual(response.status_code, 200, response.text)
                    assets = response.json()["workbooks"]["assets"]
                    self.assertEqual(assets["source_run_id"], source_run_id)
                    self.assertEqual(_diagram(assets)["images"][0]["id"], image_id)
                    self.assertFalse(_diagram(assets)["image_preview_restricted"])
                    merged = client.get(f"{root_url}/extractions/metadata", params={"review_domain": "all"})
                    self.assertEqual(merged.status_code, 200, merged.text)
                    image = _diagram(merged.json()["workbooks"]["assets"])["images"][0]
                    self.assertEqual((image["source_review_domain"], image["source_run_id"]), ("B", source_run_id))
                    response = client.get(image_url)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.headers["content-type"], "image/png")
                    self.assertEqual(response.content, raw_picture)
                    self.assertEqual(client.get(image_url.replace(f"/systems/{system_id}/", "/systems/9999/")).status_code, 404)
                    original.unlink()
                    self.assertEqual(client.get(image_url).json()["detail"]["code"], "TOPOLOGY_ARCHIVE_MISSING")


if __name__ == "__main__":
    unittest.main()
