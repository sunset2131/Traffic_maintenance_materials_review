"""Opt-in live-model paraphrase checks against a disposable fixture database."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import logging
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_asset_semantics import SemanticTests
from db.models import ReviewRun
from services.asset_answer import answer_question


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="显式允许调用实际配置的资产模型，可能产生费用")
    parser.add_argument("--output", default="outputs/asset-semantic-live-check.json")
    args = parser.parse_args()
    if not args.run:
        parser.error("实际模型测试需要显式 --run；所有业务数据使用临时数据库。")
    logging.basicConfig(level=logging.WARNING)
    fixture = SemanticTests()
    fixture.setUp()
    try:
        system, fact_id = fixture.vendor_fixture()
        fixture.add_user_and_owner(1)
        from db.models import AssetFact, AssetKey
        from services.asset_common import decode, encode, vendor_name
        from sqlalchemy import select
        with fixture.Session() as db:
            fact = db.scalar(select(AssetFact).where(AssetFact.kind == "host"))
            fact.data_json = encode({**decode(fact.data_json), "OS维保厂商": "红帽软件（北京）有限公司", "操作系统类型及版本": "Red Hat Enterprise Linux 7.9"})
            db.add(AssetKey(fact_id=fact.id, key_type="vendor", value=vendor_name("红帽软件（北京）有限公司")))
            db.commit()
        passed, passed_run, index = fixture.seed(name="合格系统", address="10.252.10.12")
        with fixture.Session() as db:
            db.get(ReviewRun, passed_run).status = "passed"
            db.commit()
        patch.stopall()
        from services import asset_qa_ai
        actual_request = asset_qa_ai.request_json
        model_trace = threading.local()

        def traced_request(*arguments, **keywords):
            response = actual_request(*arguments, **keywords)
            model_trace.responses.append(response)
            return response
        cases = [
            ("红帽软件（北京）有限公司这家公司登记为哪些系统的设备或者产品的厂商？", "vendor"),
            ("哪些业务的操作系统是红帽软件(北京)有限公司负责维保的？", "vendor"),
            ("帮我看看红帽软件（北京）有限公司和哪些设备有关系", "vendor"),
            ("哪些系统没有通过交维？哪些系统通过了交维？", "both"),
            ("目前还有哪些业务没验收过关？", "failed"),
            ("把交维审核合格的系统列一下", "passed"),
            ("审核通过和未通过的分别有哪些？", "both"),
            ("给我讲讲甲系统的情况", "overview"),
            ("10.252.10.11这台机器用了什么中间件？", "middleware"),
            ("张三负责的是哪个业务？", "owner"),
            ("查一下甲系统配置为8核的机器", "cpu"),
            ("甲系统都规划了哪些账户？", "user"),
            ("甲系统的 Nginx 日志放哪儿？", "details"),
            ("甲系统中的 Redis 监听哪个端口？", "missing"),
        ]

        def run_case(case):
            question, expectation = case
            model_trace.responses = []
            started = time.monotonic()
            try:
                result, context, status = answer_question(fixture.Session, {"question": question, "scope": {}}, {"system_ids": []}, time.monotonic() + 120, lambda: False)
                systems = {source.get("system_id") for source in result["sources"]}
                progress_systems = {row.get("system_id") for row in result.get("progress", [])}
                correct = status == "succeeded"
                if expectation in {"vendor", "owner", "overview"}:
                    correct &= system in systems
                if expectation == "vendor":
                    correct &= any("红帽" in json.dumps(source.get("values", {}), ensure_ascii=False) for source in result["sources"])
                if expectation in {"both", "failed", "passed"}:
                    correct &= progress_systems == ({system, passed} if expectation == "both" else {system} if expectation == "failed" else {passed})
                if expectation == "middleware":
                    correct &= "Nginx" in json.dumps(result, ensure_ascii=False)
                if expectation == "cpu":
                    correct &= any(source.get("values", {}).get("CPU") == "8核" for source in result["sources"])
                if expectation == "user":
                    correct &= "appuser" in json.dumps(result, ensure_ascii=False)
                if expectation == "details":
                    correct &= "/var/log/nginx" in result["answer"]
                if expectation == "missing":
                    correct &= not result["tables"] and "6379" not in result["answer"]
                return {"question": question, "expectation": expectation, "passed": bool(correct), "status": status, "seconds": round(time.monotonic() - started, 2), "answer": result["answer"], "presentation": result.get("presentation"), "steps": result.get("query_steps"), "warnings": result["warnings"], "model_responses": model_trace.responses}
            except Exception as exc:
                return {"question": question, "passed": False, "error_type": type(exc).__name__, "seconds": round(time.monotonic() - started, 2)}

        with patch("services.asset_qa_ai.request_json", side_effect=traced_request), ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(run_case, cases))
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        for result in results:
            print(("PASS " if result["passed"] else "FAIL ") + result["question"], flush=True)
        print(f"取数断言：{sum(result['passed'] for result in results)}/{len(results)}；语义化展示：{sum(bool(result.get('presentation')) for result in results)}/{len(results)}；结果：{output}")
        return 0 if all(result["passed"] for result in results) else 1
    finally:
        patch.stopall()
        fixture.tearDown()


if __name__ == "__main__":
    raise SystemExit(main())
