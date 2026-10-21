"""Semantic field selection, global progress and grounded natural language."""
from unittest.mock import patch

from sqlalchemy import select

from test_asset_qa import AssetTests as BaseAssetTests
from db.models import AssetFact, AssetIndex, ReviewRun
from services.asset_common import decode, encode
from services.asset_query_tools import AssetTools


class SemanticTests(BaseAssetTests):
    def vendor_fixture(self):
        system, run, index = self.seed()
        with self.Session() as db:
            fact = db.scalar(select(AssetFact).where(AssetFact.index_id == index, AssetFact.kind == "host"))
            fact.data_json = encode({**decode(fact.data_json), "OS维保厂商": "红帽软件（北京）有限公司", "操作系统类型及版本": "Red Hat Enterprise Linux 7.9", "OS维保厂商\n(联系人/电话)": "其他厂商/123456"})
            from services.asset_index import fact_keys
            from db.models import AssetKey
            for kind, value in fact_keys(fact.kind, fact.name, decode(fact.data_json)):
                if kind == "vendor":
                    db.add(AssetKey(fact_id=fact.id, key_type=kind, value=value))
            identifier = str(fact.id)
            db.commit()
        return system, identifier

    def test_vendor_paraphrases_use_field_catalog_not_keyword_routing(self):
        system, fact_id = self.vendor_fixture()
        questions = ["红帽软件（北京）有限公司这家公司登记为哪些系统的设备或者产品的厂商？", "哪些业务用了红帽软件（北京）有限公司的维保服务？", "查查红帽软件(北京)有限公司对应的设备", "谁的操作系统由这家红帽软件（北京）有限公司维护？", "材料里红帽软件（北京）有限公司跟哪些产品有关系？"]
        for question in questions:
            with self.subTest(question=question):
                def model(instruction, payload, *arguments):
                    if not payload["observations"]:
                        column = next(column for column in payload["field_catalog"]["items"] if column["name"] == "OS维保厂商")
                        return {"action": "tools", "calls": [{"id": "vendor", "tool": "search", "target": "all", "filters": [{"field_id": column["field_id"], "op": "eq", "value": "红帽软件(北京)有限公司"}]}]}
                    return {"action": "finish", "results": ["vendor"], "presentation": {"paragraphs": [{"text": "甲系统的台账将红帽软件（北京）有限公司登记为操作系统维保厂商，相关操作系统为 Red Hat Enterprise Linux 7.9。这是维保关系，不能据此认定它是硬件制造商。", "citations": [{"result_id": "vendor", "fact_id": fact_id, "fields": ["OS维保厂商", "操作系统类型及版本"]}]}], "tables": []}}
                with patch("services.asset_qa_ai.configured", return_value=True), patch("services.asset_qa_ai.request_json", side_effect=model):
                    result, context, status = self.answer(question, context={"system_ids": []})
                self.assertEqual(status, "succeeded")
                self.assertIn("维保关系", result["answer"])
                self.assertEqual({source["system_id"] for source in result["sources"]}, {system})
                self.assertEqual(result["tables"], [])

    def test_global_progress_paraphrases_include_both_classes_without_assets(self):
        failed, failed_run, index = self.seed(name="待整改系统")
        passed, passed_run, index = self.seed(name="合格系统")
        with self.Session() as db:
            db.get(ReviewRun, passed_run).status = "passed"
            for row in db.scalars(select(AssetIndex)):
                db.delete(row)
            db.commit()
        for question, statuses in [("哪些系统没有通过交维？哪些系统通过了交维？", ["failed", "passed"]), ("还有哪些没验收过关的系统？", ["failed"]), ("把交维合格的业务列出来", ["passed"]), ("目前哪些系统还需要整改？", ["failed"]), ("审核通过和没通过的各有哪些？", ["failed", "passed"]), ("帮我看看全部业务的纳管结果", ["all"])]:
            with self.subTest(question=question):
                responses = [{"action": "tools", "calls": [{"id": status, "tool": "progress", "target": "all", "status": status} for status in statuses]}, {"action": "finish", "results": statuses}]
                result, context, status = self.tool_answer(question, responses, context={"system_ids": []})
                expected = {failed, passed} if statuses == ["all"] or len(statuses) == 2 else {passed} if statuses == ["passed"] else {failed}
                self.assertEqual({source["system_id"] for source in result["sources"]}, expected)
                self.assertEqual(status, "succeeded")

    def test_vendor_lookup_excludes_contacts_and_normalizes_parentheses(self):
        system, fact_id = self.vendor_fixture()
        tools = AssetTools(self.Session, {}, {})
        tools.execute({"id": "vendor", "tool": "search", "target": "all", "vendor": "红帽软件(北京)有限公司"})
        self.assertEqual([row["id"] for row in tools.results["vendor"]["records"]], [fact_id])
        tools.execute({"id": "contact", "tool": "search", "target": "all", "vendor": "其他厂商/123456"})
        self.assertFalse(tools.results["contact"]["records"])

    def test_model_failure_vendor_fallback_uses_saved_names_not_question_prefix(self):
        system, fact_id = self.vendor_fixture()
        questions = ["哪些业务的操作系统是红帽软件(北京)有限公司负责维保的？", "请问红帽软件（北京）有限公司是什么的厂商？", "帮我看看红帽软件（北京）有限公司登记为哪些系统的厂商？"]
        for question in questions:
            with self.subTest(question=question), patch("services.asset_qa_ai.configured", return_value=True), patch("services.asset_qa_ai.request_json", side_effect=ValueError("INVALID_JSON")):
                result, context, status = self.answer(question, context={"system_ids": []})
                self.assertEqual(status, "succeeded")
                self.assertIn("维保服务关系", result["answer"])
                self.assertEqual({source["system_id"] for source in result["sources"]}, {system})
                self.assertIn("ASSET_PLAN_UNAVAILABLE", {warning["code"] for warning in result["warnings"]})
                self.assertNotIn("QUERY_BUDGET_EXHAUSTED", {warning["code"] for warning in result["warnings"]})
        other, run, index = self.seed(name="其他系统")
        tools = AssetTools(self.Session, {"system_id": other}, {})
        self.assertEqual(tools.explicit_vendors(questions[0]), [])

    def test_presentation_accepts_system_column_alias(self):
        self.seed()
        from services.asset_presentation import apply_presentation
        tools = AssetTools(self.Session, {}, {})
        tools.execute({"id": "hosts", "tool": "search", "kind": "host"})
        row = tools.results["hosts"]["records"][0]
        result = {"answer": "原始结果", "tables": [], "warnings": []}
        self.assertTrue(apply_presentation(result, tools, ["hosts"], {"paragraphs": [{"text": "甲系统的主机配置在台账中有登记。", "citations": [{"result_id": "hosts", "fact_id": row["id"], "fields": ["CPU"]}]}], "tables": [{"result_id": "hosts", "fields": ["系统名称", "材料域", "CPU"]}]}))
        self.assertEqual(len(result["tables"]), 1)

    def test_vendor_field_filter_keeps_role_explanation_without_presentation(self):
        self.vendor_fixture()
        result, context, status = self.tool_answer("这家公司的维保登记在哪里？", [{"action": "tools", "calls": [{"id": "vendor", "tool": "search", "target": "all", "filters": [{"field": "OS维保厂商", "op": "eq", "value": "红帽软件(北京)有限公司"}]}]}, {"action": "finish", "results": ["vendor"]}])
        self.assertEqual(status, "succeeded")
        self.assertIn("维保服务关系", result["answer"])

    def test_invalid_field_is_error_even_with_empty_result(self):
        self.seed()
        tools = AssetTools(self.Session, {}, {})
        for condition in ({"field_id": "f_invented", "op": "eq", "value": "x"}, {"field": "猜测字段", "op": "eq", "value": "x"}):
            with self.assertRaises(ValueError):
                tools.execute({"id": "invalid" + str(len(tools.calls)), "tool": "search", "name": "nonexistent", "filters": [condition]})

    def test_filter_before_limit_finds_late_record(self):
        system, run, index = self.seed()
        with self.Session() as db:
            for position in range(1005):
                db.add(AssetFact(index_id=index, source_run_id=run, kind="host", name="host-" + str(position), data_json=encode({"机房": "目标机房" if position == 1004 else "其他机房"}), source_json=encode({"sheet": "云主机清单"})))
            db.commit()
        tools = AssetTools(self.Session, {}, {})
        tools.execute({"id": "late", "tool": "search", "filters": [{"field": "机房", "op": "eq", "value": "目标机房"}]})
        self.assertEqual(len(tools.results["late"]["records"]), 1)
        self.assertFalse(tools.results["late"]["truncated"])

    def test_natural_answer_rejects_unreferenced_command(self):
        self.seed()
        from services.asset_presentation import apply_presentation
        tools = AssetTools(self.Session, {}, {})
        tools.execute({"id": "hosts", "tool": "search", "kind": "host"})
        fact = tools.results["hosts"]["records"][0]
        result = {"answer": "原始结果", "tables": [], "warnings": []}
        self.assertFalse(apply_presentation(result, tools, ["hosts"], {"paragraphs": [{"text": "启动执行 `systemctl start invented`。", "citations": [{"result_id": "hosts", "fact_id": fact["id"], "fields": ["CPU"]}]}], "tables": []}))
        self.assertEqual(result["answer"], "原始结果")

    def test_natural_progress_cannot_infer_history_for_uncited_system(self):
        first, run, index = self.seed(name="待整改系统")
        passed, passed_run, index = self.seed(name="合格系统")
        with self.Session() as db:
            db.get(ReviewRun, passed_run).status = "passed"
            db.commit()
        from services.asset_presentation import apply_presentation
        tools = AssetTools(self.Session, {}, {})
        tools.execute({"id": "passed", "tool": "progress", "target": "all", "status": "passed"})
        result = {"answer": "原始结果", "tables": [], "warnings": []}
        self.assertFalse(apply_presentation(result, tools, ["passed"], {"paragraphs": [{"text": "合格系统已通过，待整改系统没有任何通过记录。", "citations": [{"result_id": "passed"}]}], "tables": []}))

    def test_multiple_semantic_fields_are_or_and_scope_is_hard(self):
        first, fact_id = self.vendor_fixture()
        second, run, index = self.seed(name="其他系统")
        tools = AssetTools(self.Session, {"system_id": first}, {})
        catalog = tools.field_catalog()
        fields = [entry["field_id"] for entry in catalog["items"] if entry["name"] in {"OS维保厂商", "名称"}]
        tools.execute({"id": "matched", "tool": "search", "target": "all", "filters": [{"field_ids": fields, "op": "eq", "value": "红帽软件(北京)有限公司"}]})
        self.assertEqual(tools.results["matched"]["system_ids"], [first])

    def test_failed_global_lookup_without_ai_still_reads_saved_reviews(self):
        first, run, index = self.seed()
        result, context, status = self.answer("哪些系统没有通过交维？", context={"system_ids": []})
        self.assertEqual(status, "succeeded")
        self.assertEqual({source["system_id"] for source in result["sources"]}, {first})

    def test_vendor_index_uses_real_field_not_contacts_or_notes(self):
        from services.asset_index import fact_keys
        keys = fact_keys("host", "host-a", {"OS维保厂商": "红帽软件（北京）有限公司", "OS维保厂商\n(联系人/电话)": "其他公司", "备注": "无关公司"})
        self.assertIn(("vendor", "红帽软件(北京)有限公司"), keys)
        self.assertNotIn(("vendor", "其他公司"), keys)
        self.assertNotIn(("vendor", "无关公司"), keys)


for test_name in (name for name in vars(BaseAssetTests) if name.startswith("test_")):
    setattr(SemanticTests, test_name, None)
del BaseAssetTests
