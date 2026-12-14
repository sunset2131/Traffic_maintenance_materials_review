import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import ai_decision, orchestrator
from pipeline.workbook_review import review_workbooks
from services.asset_ledger import validation
from services.asset_ledger.registry import TABLES, UPDATED_TEMPLATE_HEADERS
from services.workbook_extraction_service import TEMPLATES, extract_workbooks, parse_workbook


def sheet(code, record):
    fields = UPDATED_TEMPLATE_HEADERS.get(code, TABLES[code]["fields"])
    return {"name": TABLES[code]["sheet"], "headers": [label for label, _ in fields],
            "rows": [{"row_number": 2, "values": [record.get(column) for _, column in fields]}]}


class AssetWorkbookValidationTests(unittest.TestCase):
    def test_all_tables_export_validation_and_validate_identifiers(self):
        keys = {"workbook_required", "optional_when_empty", "required_fields",
                "any_of_groups", "conditional_required", "domain_constraints"}
        for code in TABLES:
            with self.subTest(code=code):
                rules = validation.catalog_validation_rules(code)
                self.assertEqual(set(rules), keys)
                record = dict.fromkeys(rules["required_fields"], "测试")
                if code == "system_profile":
                    record["business_domain"] = "Ｂ域-其他"
                for group in rules["any_of_groups"]:
                    record[group["fields"][0]] = "1"
                self.assertEqual(validation.validate_record(code, record, allowed_domains=("B",))[0], [])
                self.assertEqual(bool(validation.validate_record(code, {})[0]), code not in validation.UNCHANGED_TABLES)

    def test_domain_and_workbook_profile(self):
        for value, expected in ((" Ｍ域OA类 ", "M"), ("S域核心网", "S"), ("BM域", None),
                                ("P域", None), ("B域-TBD", None), ("M域-", None)):
            with self.subTest(value=value):
                self.assertEqual(validation.parse_business_domain(value), expected)
        profile = sheet("system_profile", {"system_name": "系统", "business_domain": "M域OA类"})
        self.assertEqual(validation.inspect_table(profile, "system_profile", allowed_domains=("B",))["violations"][0]["code"],
                         "BUSINESS_DOMAIN_MISMATCH")
        self.assertFalse(validation.inspect_table(profile, "system_profile", allowed_domains=("B", "M"))["violations"])

    def test_container_headings_and_half_filled_rows(self):
        workbook = Workbook()
        workbook.active.title = "系统信息"
        workbook.active.append(["系统名称", "所属域"])
        workbook.active.append(["真实系统", "M域OA类"])
        k8s = workbook.create_sheet("容器资产清单")
        k8s.append(["环境状态", "集群信息"])
        headers = sheet("k8s_service", {})["headers"]
        k8s.append(headers)
        for record in ({"purpose": "用户中心服务"}, {"purpose": "订单服务"},
                       {"cluster_name": "prod", "namespace_name": "order", "service_name": "api", "replica_count": 0}):
            k8s.append([record.get(column) for _, column in TABLES["k8s_service"]["fields"]])
        buffer = BytesIO()
        workbook.save(buffer)
        workbook.close()
        snapshot = parse_workbook(buffer.getvalue(), "assets", TEMPLATES["M"]["assets"])
        inner = validation.find_sheet(snapshot["sheets"], "k8s_service")
        self.assertEqual([row["row_number"] for row in inner["rows"]], [4, 5])
        checked = validation.inspect_table(inner, "k8s_service")
        self.assertEqual([issue["code"] for issue in checked["violations"]],
                         ["REQUIRED_FIELD_MISSING", "CONDITIONAL_REQUIRED_FIELD_MISSING"])

    def test_certificate_note_is_a_data_row_and_must_be_validated(self):
        cert = sheet("certificate", {"sequence_no": 1, "remarks": "还有旧证书"})
        checked = validation.inspect_table(cert, "certificate")
        self.assertEqual(checked["violations"][0]["row_number"], 2)
        self.assertEqual(checked["violations"][0]["missing_fields"], ["域名", "证书类型", "部署组件", "服务器"])

    def test_shared_archive_locator_prefers_exact_and_reports_ambiguity(self):
        workbook = Workbook()
        workbook.active.append(["IP网段"])
        stream = BytesIO()
        workbook.save(stream)
        workbook.close()
        expected = TEMPLATES["S-OS"]["devices"]
        first, second = (expected.replace(".xlsx", f"-{suffix}.xlsx") for suffix in ("2", "3"))
        for filenames, status, source in (((first,), "ready", first),
                                           ((first, second), "ambiguous", expected),
                                           ((first, second, expected), "ready", expected)):
            with self.subTest(filenames=filenames):
                buffer = BytesIO()
                with ZipFile(buffer, "w") as archive:
                    for name in filenames:
                        archive.writestr(name, stream.getvalue())
                result = extract_workbooks(buffer.getvalue(), "S-OS")["devices"]
                self.assertEqual((result["status"], result["source_file"]), (status, source))

    def test_official_archives_keep_real_rows_distinct_from_template_samples(self):
        root = Path(__file__).resolve().parents[2] / "resources" / "material-templates"
        for path in sorted(root.glob("*.zip")):
            domain = "S-OS" if "_OS" in path.name else "B" if "_BM" in path.name else "S"
            contents = extract_workbooks(path.read_bytes(), domain)
            with self.subTest(archive=path.name):
                if domain == "S-OS":
                    self.assertEqual(contents["devices"]["status"], "ready")
                else:
                    self.assertEqual(contents["assets"]["status"], "ready")
                    for kind in ("assets", "k8s"):
                        for table in contents[kind].get("sheets", []):
                            if validation.is_k8s_sheet_name(table["name"]):
                                self.assertEqual(validation.inspect_table(table, "k8s_service")["violations"], [])

    def test_program_findings_block_even_with_high_ai_scores_and_exemptions_skip_scoring(self):
        rule = next(item for item in orchestrator.load_rules() if item["name"] == "资产配置管理")
        profile = sheet("system_profile", {"system_name": "系统", "business_domain": "B"})
        extracted = {}
        workbook = {"status": "ready", "source_file": TEMPLATES["B"]["assets"], "comparison": [profile], "sheets": []}
        result, excluded = review_workbooks(rule, {"assets": workbook}, ("B",), extracted)
        self.assertFalse(result["violations"])
        self.assertTrue({"中间件路径", "证书清单", "主机交维情况"} <= excluded)
        with patch.object(ai_decision, "_request_ai_score", return_value={"score_detail":{"compliance":30, "defect_risk":15, "evidence_quality":15}}) as score:
            finding = {"field": "certificate", "issue": "缺少域名", "blocking": True, "verified_by": "program"}
            result = ai_decision.make_decision(rule, extracted, [], "", program_findings=[finding], not_applicable=excluded)
        self.assertFalse(result["pass"])
        self.assertIn(finding, result["critical_semantic_findings"])
        self.assertTrue(excluded.isdisjoint(score.call_args.kwargs["missing_fields"]))
        self.assertTrue(excluded.isdisjoint(score.call_args.kwargs["optional_missing_fields"]))
