import asyncio
import json
import sys
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
from db.models import ReviewRun, System
from services.pdf_report import _rectification_items
from services.report_export import (
    XLSX_CELL_TEXT_LIMIT,
    build_content_disposition,
    build_report_filename,
    get_rectification_items,
    safe_excel_text,
)
from services.xlsx_report import build_review_xlsx


def sample_run(run_id=12):
    return SimpleNamespace(
        id=run_id,
        system_id=3,
        run_no=2,
        review_type="full",
        created_at=datetime(2026, 7, 20, 2, 30, 0),
        status="failed",
        system_name="订单系统",
        domain="S",
    )


def sample_report():
    return {
        "system_name": "订单系统",
        "domain": "S",
        "summary": {
            "total": 2,
            "passed": 1,
            "failed": 1,
            "pass_rate": 0.5,
            "average_score": 77.5,
            "min_score": 55,
            "max_score": 100,
            "threshold": 80,
            "coverage_total": 2,
            "coverage_found": 1,
            "coverage_rate": 0.5,
        },
        "check_results": [
            {
                "item_name": "=工程管理",
                "score": 55,
                "pass": False,
                "score_level": "fail",
                "reason": "@材料不完整",
                "missing_fields": ["负责人", "发布日期"],
                "deductions": [{"dimension": "完整性", "points": 20, "reason": "缺失字段"}],
                "suggestions": ["补齐负责人", "补齐发布日期"],
                "fields": {
                    "负责人": {
                        "found": False,
                        "value": "",
                        "source": "工程管理.docx",
                        "evidence": "+未找到负责人",
                    }
                },
            },
            {
                "item_name": "监控服务",
                "score": 100,
                "passed": True,
                "fields": {},
            },
        ],
        "coverage": {"工程管理文档": True, "监控策略": False},
        "extracted_information": {"hosts": [{"hostname": "should-not-export"}]},
    }


class ReportExportHelpersTest(unittest.TestCase):
    def test_filename_prefers_alias_and_sanitizes_unsafe_characters(self):
        system = SimpleNamespace(system_alias=" 订单/系统\n交维 ", system_name="原始系统")

        self.assertEqual(
            build_report_filename(system, 12, "xlsx"),
            "订单_系统_交维-12-report.xlsx",
        )

    def test_filename_falls_back_to_original_name_and_limits_length(self):
        system = SimpleNamespace(system_alias=None, system_name="系" * 140)
        filename = build_report_filename(system, 8, "pdf")

        self.assertEqual(filename, f"{'系' * 120}-8-report.pdf")

    def test_content_disposition_has_ascii_and_utf8_names(self):
        value = build_content_disposition("订单系统-12-report.xlsx", 12, "xlsx")

        self.assertIn('filename="review-run-12-report.xlsx"', value)
        self.assertIn("filename*=UTF-8''", value)
        self.assertIn("%E8%AE%A2%E5%8D%95", value)

    def test_excel_text_neutralizes_formulas_controls_and_long_values(self):
        self.assertEqual(safe_excel_text(" =SUM(A1:A2)"), "'=SUM(A1:A2)")
        self.assertEqual(safe_excel_text("abc\x00def"), "abcdef")
        long_value = safe_excel_text("x" * (XLSX_CELL_TEXT_LIMIT + 50))
        self.assertLessEqual(len(long_value), XLSX_CELL_TEXT_LIMIT)
        self.assertTrue(long_value.endswith("...（内容过长，已截断）"))


class ReviewXlsxTest(unittest.TestCase):
    def setUp(self):
        self.run = sample_run()
        self.report = sample_report()

    def workbook(self):
        return load_workbook(BytesIO(build_review_xlsx(self.run, self.report)), data_only=False)

    def test_workbook_contains_only_the_four_human_readable_sheets(self):
        workbook = self.workbook()

        self.assertEqual(
            workbook.sheetnames,
            ["审核概览", "检查项明细", "整改清单", "材料覆盖率"],
        )
        self.assertNotIn("信息提取", workbook.sheetnames)

    def test_workbook_maps_summary_details_rectification_and_coverage(self):
        workbook = self.workbook()
        overview = workbook["审核概览"]
        details = workbook["检查项明细"]
        rectification = workbook["整改清单"]
        coverage = workbook["材料覆盖率"]

        self.assertEqual(overview["B7"].value, 12)
        self.assertEqual(overview["B14"].value, 0.5)
        self.assertEqual(overview["B14"].number_format, "0.0%")
        self.assertEqual(details["A2"].value, "'=工程管理")
        self.assertEqual(details["F2"].value, "'@材料不完整")
        self.assertEqual(details["D3"].value, "通过")
        self.assertEqual(rectification.max_row, 2)
        self.assertEqual(rectification["B2"].value, "'=工程管理")
        self.assertEqual(coverage["F1"].value, 0.5)
        self.assertEqual(coverage["A4"].value, "工程管理文档")

    def test_old_report_rectification_fallback_is_shared_with_pdf(self):
        self.assertNotIn("rectification_items", self.report)

        xlsx_items = get_rectification_items(self.report)
        pdf_items = _rectification_items(self.report)

        self.assertEqual(xlsx_items, pdf_items)
        self.assertEqual([item["item_name"] for item in xlsx_items], ["=工程管理"])

    def test_malformed_optional_sections_still_produce_complete_workbook(self):
        report = {
            "system_name": "空报告",
            "summary": "invalid",
            "check_results": "invalid",
            "coverage": [],
        }

        workbook = load_workbook(BytesIO(build_review_xlsx(self.run, report)))

        self.assertEqual(len(workbook.worksheets), 4)
        self.assertEqual(workbook["检查项明细"]["A2"].value, "暂无检查项")
        self.assertEqual(workbook["材料覆盖率"]["A4"].value, "暂无材料覆盖数据")


class FakeSession:
    def __init__(self, run=None, system=None):
        self.run = run
        self.system = system

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def expunge_all(self):
        pass

    def close(self):
        pass

    def get(self, model, key):
        if model is ReviewRun:
            return self.run if self.run and self.run.id == key else None
        if model is System:
            return self.system if self.system and self.system.id == key else None
        raise AssertionError(f"unexpected model: {model}")


class ReportDownloadEndpointTest(unittest.TestCase):
    def setUp(self):
        self.run = sample_run(21)
        self.run.merged_report_json = json.dumps(sample_report(), ensure_ascii=False)
        self.system = SimpleNamespace(id=3, system_alias="订单交维", system_name="订单系统")

    def session_factory(self):
        return FakeSession(self.run, self.system)

    def test_xlsx_endpoint_returns_named_secure_attachment(self):
        with patch.object(main, "SessionLocal", self.session_factory):
            response = asyncio.run(main.download_review_run_xlsx(self.run.id))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.media_type,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertIn("filename*=UTF-8''", response.headers["content-disposition"])
        self.assertIn("%E8%AE%A2%E5%8D%95%E4%BA%A4%E7%BB%B4-21-report.xlsx", response.headers["content-disposition"])
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")

    def test_pdf_endpoint_uses_the_same_alias_naming_rule(self):
        with patch.object(main, "SessionLocal", self.session_factory), patch.object(
            main, "build_review_pdf", return_value=b"pdf"
        ):
            response = asyncio.run(main.download_review_run_pdf(self.run.id))

        self.assertIn("%E8%AE%A2%E5%8D%95%E4%BA%A4%E7%BB%B4-21-report.pdf", response.headers["content-disposition"])

    def test_missing_and_corrupt_review_runs_return_clear_errors(self):
        with patch.object(main, "SessionLocal", lambda: FakeSession()):
            with self.assertRaises(HTTPException) as missing:
                asyncio.run(main.download_review_run_xlsx(404))
        self.assertEqual(missing.exception.status_code, 404)

        self.run.merged_report_json = "{broken"
        with patch.object(main, "SessionLocal", self.session_factory):
            with self.assertRaises(HTTPException) as corrupt:
                asyncio.run(main.download_review_run_xlsx(self.run.id))
        self.assertEqual(corrupt.exception.status_code, 500)
        self.assertEqual(corrupt.exception.detail, "审核记录 JSON 解析失败")


if __name__ == "__main__":
    unittest.main()
