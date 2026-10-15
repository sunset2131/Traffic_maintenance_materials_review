import copy
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import Base, K8SWorkbookExtraction, ReviewItem, ReviewMilestoneSummary, ReviewRun, ReviewTask, System, WorkbookExtraction
from services import review_store as store
from services import review_task_runner as runner
from services import workbook_extraction_service as extraction
from services import force_pass_service as force_pass


class ReviewPersistencePerformanceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine(
            f"sqlite:///{(Path(self.temp.name) / 'persistence.db').as_posix()}",
            connect_args={"timeout": 0.2},
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        self.report = {
            "system_name": "Persistence fixture", "domain": "BM",
            "summary": {"total": 2, "passed": 1, "failed": 1, "average_score": 70},
            "check_results": [
                {"item_name": "first", "pass": True, "score": 90, "fields": {"ip": {"value": "10.20.30.40"}}, "evidence_run_id": 999},
                {"item_name": "second", "pass": False, "score": 50, "reason": 'literal "evidence_run_id":999', "fields": {}},
            ],
            "extracted_information": {"secret": "must disappear"},
        }
        self.parsed = {
            kind: {"status": "ready", "sheets": [{"name": "Sheet", "headers": ["name"], "rows": [{"row_number": 2, "values": ["value"]}]}]}
            for kind in ("interfaces", "assets", "k8s")
        }
        self.parsed["assets"]["summary_input"] = "[]"

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def _seed(self):
        with self.Session() as db:
            existing = db.scalar(select(System).where(System.system_name == self.report["system_name"]))
            if existing:
                system, run = store.stage_full_review_for_system(db, existing.id, self.report)
            else:
                system, run = store.stage_full_review(db, self.report)
            extraction.stage_run_extractions(db, run, self.parsed)
            db.commit()
            return system.id, run.id

    def _task(self, task_type="new_full", system_id=None, base_run_id=None):
        with self.Session() as db:
            task = ReviewTask(
                task_type=task_type, status="running", system_id=system_id, base_run_id=base_run_id,
                source_file_name="fixture.zip", source_file_path="fixture.zip", source_file_size=3,
                request_payload_json="{}",
            )
            db.add(task)
            db.commit()
            return runner.TaskInput(task.id, task_type, system_id, base_run_id, "fixture.zip", 3, Path("fixture.zip"), {"contacts": [{"name": "Owner", "email": "owner@example.com", "enabled": True}]})

    def test_existing_full_switch_keeps_identity_and_persists_selected_domain(self):
        system_id, base_run_id = self._seed()
        task = self._task("existing_full", system_id, base_run_id)
        task = runner.TaskInput(
            task.id, task.task_type, task.system_id, task.base_run_id,
            task.source_file_name, task.source_file_size, task.source_path, task.request_payload,
            requested_domain="S", previous_domain="BM",
        )
        with self.Session() as db:
            persisted_task = db.get(ReviewTask, task.id)
            persisted_task.requested_domain = "S"
            persisted_task.previous_domain = "BM"
            db.commit()
        result = self._result()
        result["report"]["domain"] = "BM"
        run_id, run_no, _ = runner._persist_result(self.Session, task, result)
        with self.Session() as db:
            system = db.get(System, system_id)
            run = db.get(ReviewRun, run_id)
            self.assertEqual((run_no, system.domain, run.domain), (2, "S", "S"))
            self.assertEqual(system.system_name, "Persistence fixture")
            self.assertEqual(run.system_name, "Persistence fixture")
            self.assertEqual(system.latest_run_id, run.id)

    def _result(self):
        return {"report": copy.deepcopy(self.report), "extractions": copy.deepcopy(self.parsed)}

    def test_force_pass_prepares_report_and_workbooks_before_write_lock(self):
        system_id, base_run_id = self._seed()
        locked = []

        def track_lock(_connection, _cursor, statement, _parameters, _context, _many):
            if statement == "BEGIN IMMEDIATE":
                locked.append(True)

        def verify_preparation(original):
            def checked(*args, **kwargs):
                self.assertFalse(locked)
                return original(*args, **kwargs)
            return checked

        event.listen(self.engine, "before_cursor_execute", track_lock)
        try:
            with self.Session() as db, \
                 patch.object(store, "_report_for_storage", side_effect=verify_preparation(store._report_for_storage)), \
                 patch.object(extraction, "_json", side_effect=verify_preparation(extraction._json)):
                result = force_pass.force_pass_system(db, system_id)
                self.assertEqual(result["run"]["run_no"], 2)
                self.assertTrue(locked)
                for kind in (WorkbookExtraction, K8SWorkbookExtraction):
                    self.assertTrue(db.scalars(select(kind).where(kind.review_run_id == result["run"]["id"])).all())
                report = json.loads(db.get(ReviewRun, result["run"]["id"]).merged_report_json)
                self.assertTrue(all(item["evidence_run_id"] == base_run_id for item in report["check_results"]))
        finally:
            event.remove(self.engine, "before_cursor_execute", track_lock)

    def test_force_pass_rejects_upload_started_during_preparation(self):
        from services.review_upload_service import create_upload
        system_id, base_run_id = self._seed()
        original = force_pass.prepare_run_extractions

        def prepare(*args, **kwargs):
            rows = original(*args, **kwargs)
            with self.Session() as db:
                create_upload(db, task_type="existing_full", system_id=system_id, base_run_id=base_run_id,
                              domain="B", file_name="parallel.zip", file_size=3, contacts=None)
            return rows

        with self.Session() as db, patch.object(force_pass, "prepare_run_extractions", side_effect=prepare):
            with self.assertRaises(force_pass.ForcePassError) as caught:
                force_pass.force_pass_system(db, system_id)
            self.assertEqual(caught.exception.status_code, 409)
            self.assertEqual(db.get(System, system_id).latest_run_id, base_run_id)
            self.assertEqual(db.query(ReviewRun).count(), 1)

    def test_force_pass_rejects_round_changed_during_preparation(self):
        system_id, base_run_id = self._seed()
        original = force_pass.prepare_run_extractions

        def prepare(*args, **kwargs):
            rows = original(*args, **kwargs)
            self._seed()
            return rows

        with self.Session() as db, patch.object(force_pass, "prepare_run_extractions", side_effect=prepare):
            with self.assertRaises(force_pass.ForcePassError) as caught:
                force_pass.force_pass_system(db, system_id)
            self.assertEqual(caught.exception.status_code, 409)
            self.assertNotEqual(db.get(System, system_id).latest_run_id, base_run_id)
            self.assertEqual(db.query(ReviewRun).count(), 2)

    def _after_preparation(self, action):
        original = runner._prepare_result

        def prepare(*args):
            result = original(*args)
            action()
            return result

        return patch.object(runner, "_prepare_result", side_effect=prepare)

    def test_large_preparation_runs_before_write_lock_and_all_rows_commit(self):
        system_id, _base_id = self._seed()
        task = self._task("existing_full", system_id)
        locked = []
        operations = []

        def track_lock(_connection, _cursor, statement, _parameters, _context, _many):
            if statement == "BEGIN IMMEDIATE":
                locked.append(True)

        def check_before_lock(name, original):
            def checked(*args, **kwargs):
                self.assertFalse(locked, name)
                operations.append(name)
                return original(*args, **kwargs)
            return checked

        event.listen(self.engine, "before_cursor_execute", track_lock)
        try:
            with patch.object(store, "_report_for_storage", side_effect=check_before_lock("redaction", store._report_for_storage)), patch.object(store, "_json_dumps", side_effect=check_before_lock("report_json", store._json_dumps)), patch.object(extraction, "compare_sheets", side_effect=check_before_lock("comparison", extraction.compare_sheets)), patch.object(extraction, "_json", side_effect=check_before_lock("workbook_json", extraction._json)):
                run_id, run_no, actual_system_id = runner._persist_result(self.Session, task, self._result())
        finally:
            event.remove(self.engine, "before_cursor_execute", track_lock)
        self.assertEqual(set(operations), {"redaction", "report_json", "comparison", "workbook_json"})
        self.assertEqual((run_no, actual_system_id), (2, system_id))
        with self.Session() as db:
            self.assertEqual(db.get(ReviewTask, task.id).status, "succeeded")
            self.assertEqual(len(db.scalars(select(ReviewItem).where(ReviewItem.run_id == run_id)).all()), 2)
            self.assertEqual(len(db.scalars(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run_id)).all()), 2)
            self.assertIsNotNone(db.scalar(select(K8SWorkbookExtraction).where(K8SWorkbookExtraction.review_run_id == run_id)))
            self.assertIsNotNone(db.scalar(select(ReviewMilestoneSummary).where(ReviewMilestoneSummary.review_run_id == run_id)))

    def test_another_writer_can_commit_during_report_preparation(self):
        task = self._task()
        original = store._report_for_storage

        def prepare(report):
            with self.Session() as db:
                db.execute(text("BEGIN IMMEDIATE"))
                db.get(ReviewTask, task.id).current_file = "parallel writer"
                db.commit()
            return original(report)

        with patch.object(store, "_report_for_storage", side_effect=prepare):
            runner._persist_result(self.Session, task, self._result())

    def test_failed_task_cannot_accept_late_result(self):
        task = self._task()

        def fail():
            with self.Session() as db:
                row = db.get(ReviewTask, task.id)
                row.status = "failed"
                row.error_code = "TIMEOUT"
                db.commit()

        with self._after_preparation(fail), self.assertRaises(runner.ReviewTaskRunError):
            runner._persist_result(self.Session, task, self._result())
        with self.Session() as db:
            self.assertEqual(db.get(ReviewTask, task.id).error_code, "TIMEOUT")
            for model in (System, ReviewRun, ReviewItem, WorkbookExtraction, K8SWorkbookExtraction, ReviewMilestoneSummary):
                self.assertEqual(db.query(model).count(), 0)

    def test_successful_task_cannot_accept_duplicate_result(self):
        task = self._task()
        run_id, _run_no, _system_id = runner._persist_result(self.Session, task, self._result())
        with self.assertRaises(runner.ReviewTaskRunError):
            runner._persist_result(self.Session, task, self._result())
        with self.Session() as db:
            self.assertEqual(db.get(ReviewTask, task.id).review_run_id, run_id)
            self.assertEqual(db.query(ReviewRun).count(), 1)

    def test_changed_baseline_rejects_full_and_recheck_results(self):
        for task_type in ("existing_full", "recheck"):
            with self.subTest(task_type=task_type):
                system_id, base_id = self._seed()
                task = self._task(task_type, system_id, base_id if task_type == "recheck" else None)
                result = self._result()
                if task_type == "recheck":
                    result.update(raw_report=self.report, merged_report=self.report, target_item_names=["second"])

                def advance():
                    with self.Session() as db:
                        store.stage_full_review_for_system(db, system_id, self.report)
                        db.commit()

                with self._after_preparation(advance), self.assertRaises(runner.ReviewTaskRunError) as raised:
                    runner._persist_result(self.Session, task, result)
                self.assertEqual(raised.exception.code, "RECHECK_BASE_RUN_STALE" if task_type == "recheck" else "REVIEW_PERSIST_FAILED")
                with self.Session() as db:
                    self.assertEqual(db.get(ReviewTask, task.id).status, "running")

    def test_report_redaction_and_evidence_round_trip_without_input_mutation(self):
        original = copy.deepcopy(self.report)
        task = self._task()
        result = self._result()
        with patch.object(store, "MATERIAL_PRIVACY_REDACTION_ENABLED", True):
            run_id, _run_no, _system_id = runner._persist_result(self.Session, task, result)
        self.assertEqual(result["report"], original)
        self.assertEqual(self.report, original)
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            report = json.loads(run.merged_report_json)
            self.assertEqual(run.raw_report_json, run.merged_report_json)
            self.assertNotIn("extracted_information", report)
            self.assertNotIn("10.20.30.40", run.merged_report_json)
            self.assertEqual(report["check_results"][1]["reason"], original["check_results"][1]["reason"])
            for item, stored in zip(report["check_results"], db.scalars(select(ReviewItem).where(ReviewItem.run_id == run_id).order_by(ReviewItem.id))):
                self.assertEqual(item["evidence_run_id"], run_id)
                self.assertEqual(item, json.loads(stored.raw_item_json))

    def test_recheck_keeps_inherited_evidence_and_raw_report(self):
        system_id, base_id = self._seed()
        task = self._task("recheck", system_id, base_id)
        merged = copy.deepcopy(self.report)
        merged["check_results"][0]["evidence_run_id"] = base_id
        raw = {**self.report, "check_results": [self.report["check_results"][1]]}
        result = {"raw_report": raw, "merged_report": merged, "target_item_names": ["second"], "extractions": {}}
        run_id, _run_no, _system_id = runner._persist_result(self.Session, task, result)
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            checks = json.loads(run.merged_report_json)["check_results"]
            self.assertEqual([item["evidence_run_id"] for item in checks], [base_id, run_id])
            self.assertNotIn("evidence_run_id", json.loads(run.raw_report_json)["check_results"][0])
            self.assertEqual(json.loads(run.target_item_names_json), ["second"])
            rows = db.scalars(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run_id)).all()
            self.assertTrue(all(row.status == "inherited" and row.source_run_id == base_id for row in rows))

    def test_transaction_failure_rolls_back_run_items_extractions_and_system(self):
        task = self._task()
        original = runner._stage_extractions

        def fail_after_extractions(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("injected persistence failure")

        with patch.object(runner, "_stage_extractions", side_effect=fail_after_extractions), self.assertRaises(runner.ReviewTaskRunError):
            runner._persist_result(self.Session, task, self._result())
        with self.Session() as db:
            self.assertEqual(db.get(ReviewTask, task.id).status, "running")
            for model in (System, ReviewRun, ReviewItem, WorkbookExtraction, K8SWorkbookExtraction, ReviewMilestoneSummary):
                self.assertEqual(db.query(model).count(), 0)

    def test_old_save_interface_matches_prepared_report_with_redaction_disabled(self):
        original = copy.deepcopy(self.report)
        with patch.object(store, "MATERIAL_PRIVACY_REDACTION_ENABLED", False), self.Session() as db:
            saved = store.save_full_review(db, self.report, "fixture.zip", 3)
            run = db.get(ReviewRun, saved["run"]["id"])
            expected = copy.deepcopy(original)
            expected.update(domain="B", review_domain="B", system_type="应用系统")
            expected.pop("extracted_information")
            for item in expected["check_results"]:
                item["evidence_run_id"] = run.id
            self.assertEqual(json.loads(run.merged_report_json), expected)
            self.assertEqual(self.report, original)

    def test_preparation_failure_preserves_review_and_records_extraction_failure(self):
        task = self._task()
        result = self._result()
        result["extractions"]["interfaces"] = {"status": "ready"}
        run_id, _run_no, _system_id = runner._persist_result(self.Session, task, result)
        with self.Session() as db:
            self.assertEqual(db.get(ReviewTask, task.id).status, "succeeded")
            rows = db.scalars(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run_id)).all()
            self.assertTrue(all(row.status == "failed" and row.error_code == "EXTRACTION_PERSIST_FAILED" for row in rows))

    def test_inherited_summary_refreshes_small_fields_after_preparation(self):
        system_id, base_id = self._seed()
        task = self._task("recheck", system_id, base_id)
        result = {"raw_report": self.report, "merged_report": self.report, "target_item_names": ["second"], "extractions": {}}

        def complete_summary():
            with self.Session() as db:
                row = db.scalar(select(WorkbookExtraction).where(
                    WorkbookExtraction.review_run_id == base_id, WorkbookExtraction.workbook_type == "assets",
                ))
                row.summary_status, row.summary_text = "ready", "Completed summary"
                db.commit()

        with self._after_preparation(complete_summary):
            run_id, _run_no, _system_id = runner._persist_result(self.Session, task, result)
        with self.Session() as db:
            row = db.scalar(select(WorkbookExtraction).where(
                WorkbookExtraction.review_run_id == run_id, WorkbookExtraction.workbook_type == "assets",
            ))
            self.assertEqual((row.summary_status, row.summary_text), ("ready", "Completed summary"))

    def test_initial_summary_lease_uses_total_timeout_and_preserves_override(self):
        now = datetime.utcnow()
        for override, seconds in ((None, 1020), (37, 37)):
            with self.subTest(override=override):
                _system_id, run_id = self._seed()
                with patch.object(extraction, "AI_TOTAL_TIMEOUT", 900), patch.object(extraction, "datetime", wraps=datetime) as clock:
                    clock.utcnow.return_value = now
                    extraction_id = extraction.claim_summary(self.Session, lease_seconds=override)
                with self.Session() as db:
                    row = db.get(WorkbookExtraction, extraction_id)
                    self.assertEqual(row.review_run_id, run_id)
                    self.assertEqual(row.summary_status, "generating")
                    self.assertEqual(row.summary_attempt_count, 1)
                    self.assertEqual(row.summary_lease_expires_at, now + timedelta(seconds=seconds))

    def test_inherited_generating_summary_does_not_open_idle_write_transaction(self):
        system_id, base_id = self._seed()
        with self.Session() as db:
            source = db.scalar(select(WorkbookExtraction).where(
                WorkbookExtraction.review_run_id == base_id, WorkbookExtraction.workbook_type == "assets",
            ))
            source.summary_status = "generating"
            source.summary_attempt_count = 1
            source.summary_lease_expires_at = datetime.utcnow() + timedelta(hours=1)
            run = store.stage_recheck_review(db, db.get(System, system_id), self.report, self.report, ["second"])
            extraction.stage_inherited_extractions(db, base_id, run)
            db.commit()
            source_id, inherited_run_id = source.id, run.id

        writes = []

        def track_write(_connection, _cursor, statement, _parameters, _context, _many):
            if statement == "BEGIN IMMEDIATE":
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", track_write)
        try:
            for _poll in range(3):
                self.assertIsNone(extraction.claim_summary(self.Session))
            self.assertEqual(writes, [])
        finally:
            event.remove(self.engine, "before_cursor_execute", track_write)

        with self.Session() as db:
            source = db.get(WorkbookExtraction, source_id)
            self.assertEqual((source.summary_status, source.summary_attempt_count), ("generating", 1))
            source.summary_status, source.summary_text = "ready", "Completed summary"
            db.commit()
        self.assertIsNone(extraction.claim_summary(self.Session))
        with self.Session() as db:
            inherited = db.scalar(select(WorkbookExtraction).where(
                WorkbookExtraction.review_run_id == inherited_run_id, WorkbookExtraction.workbook_type == "assets",
            ))
            self.assertTrue(inherited.summary_inherited)
            self.assertEqual((inherited.summary_status, inherited.summary_text), ("ready", "Completed summary"))


if __name__ == "__main__":
    unittest.main()
