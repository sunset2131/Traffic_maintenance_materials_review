import json
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db import handover_models  # noqa: F401
from db.handover_models import HandoverEmailDelivery, HandoverEmailDeliveryEvent, HandoverEmailDraft
from db.init_db import _migrate_continuous_handover_email
from db.models import Base, ReviewRun, System
from services.handover_delivery import FORMAL_CONFIRMATION, RECONCILE_CONFIRMATION, _create_pending, _snapshot, get_delivery, list_system_deliveries, resolve_pending, send_formal
from services.handover_draft import create_or_get_draft, draft_resource, replace_recipients, save_draft
from services.handover_errors import HandoverError


class AcceptingSmtp:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def login(self, *_args):
        return None

    def sendmail(self, _sender, _targets, _message):
        return {}


class RefusingLastSmtp(AcceptingSmtp):
    def sendmail(self, _sender, targets, _message):
        return {targets[-1]: (550, b"rejected")}


class UnknownOutcomeSmtp(AcceptingSmtp):
    def sendmail(self, _sender, _targets, _message):
        raise TimeoutError("outcome unknown")


class BlockingSmtp(AcceptingSmtp):
    def __init__(self, entered, release):
        self.entered = entered
        self.release = release

    def sendmail(self, _sender, _targets, _message):
        self.entered.set()
        self.release.wait(timeout=5)
        return {}


class ContinuousHandoverEmailTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.temp.name) / 'test.db'}")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        with self.Session() as db:
            system = System(system_key="continuous:test", system_name="持续交维", normalized_name="持续交维", domain="S")
            db.add(system)
            db.flush()
            for run_no in (1, 2):
                report = {"system_name": system.system_name, "summary": {"failed": 0}, "check_results": []}
                db.add(ReviewRun(system_id=system.id, run_no=run_no, review_type="full", status="passed", result_message="通过", domain="S", system_name=system.system_name, total=0, passed=0, failed=0, pass_rate=100, merged_report_json=json.dumps(report, ensure_ascii=False), raw_report_json=json.dumps(report, ensure_ascii=False)))
            db.commit()
            self.system_id = system.id
            self.run_ids = db.execute(select(ReviewRun.id).order_by(ReviewRun.run_no)).scalars().all()

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def _formal_payload(self, revision, latest_id):
        return {
            "expected_revision": revision,
            "expected_latest_formal_id": latest_id,
            "idempotency_key": str(uuid.uuid4()),
            "confirmed": True,
            "confirmation_text": FORMAL_CONFIRMATION,
        }

    def _delivery_patches(self, smtp):
        return (
            patch.multiple("services.handover_delivery", SMTP_HOST="smtp.internal", SMTP_FROM="sender@example.com", HANDOVER_REPLY_TO="reply@example.com"),
            patch("services.handover_delivery.delivery_config_status", return_value=(True, [])),
            patch("services.handover_delivery._smtp_client", return_value=smtp),
        )

    def test_sent_email_remains_current_editable_and_snapshots_are_immutable(self):
        with self.Session() as db:
            draft, created = create_or_get_draft(db, self.run_ids[0], "template_only", "v1")
            self.assertTrue(created)
            draft = replace_recipients(db, draft["id"], draft["revision"], [{"email": "first@example.com", "type": "to"}])
            patches = self._delivery_patches(AcceptingSmtp())
            with patches[0], patches[1], patches[2]:
                first = send_formal(db, draft["id"], self._formal_payload(draft["revision"], None), "127.0.0.1", "test")
            first_sent_at = db.get(HandoverEmailDraft, draft["id"]).sent_at
            current = draft_resource(db, db.get(HandoverEmailDraft, draft["id"]))
            self.assertEqual(current["status"], "sent")
            self.assertTrue(current["is_current"])
            self.assertIn("edit", current["allowed_actions"])
            self.assertIsNone(first["operator"])

            edited = save_draft(db, draft["id"], current["revision"], "第二版主题", "<p>第二版正文</p>")
            edited = replace_recipients(db, draft["id"], edited["revision"], [{"email": "second@example.com", "type": "to"}, {"email": "copy@example.com", "type": "cc"}])
            patches = self._delivery_patches(AcceptingSmtp())
            with patches[0], patches[1], patches[2]:
                second = send_formal(db, draft["id"], self._formal_payload(edited["revision"], first["id"]), "127.0.0.1", "test")

            self.assertNotEqual(first["id"], second["id"])
            self.assertEqual(db.get(HandoverEmailDraft, draft["id"]).sent_at, first_sent_at)
            first_detail = get_delivery(db, first["id"])
            second_detail = get_delivery(db, second["id"])
            self.assertEqual(first_detail["subject"], draft["subject"])
            self.assertEqual([item["email"] for item in first_detail["recipients"]], ["first@example.com"])
            self.assertEqual(second_detail["subject"], "第二版主题")
            self.assertEqual([item["email"] for item in second_detail["recipients"]], ["second@example.com", "copy@example.com"])
            refreshed = draft_resource(db, db.get(HandoverEmailDraft, draft["id"]))
            self.assertEqual(refreshed["latest_formal"]["id"], second["id"])
            self.assertTrue(refreshed["current_revision_fully_sent"])
            self.assertEqual(refreshed["last_fully_sent_formal"]["id"], second["id"])

    def test_full_resend_closes_old_incomplete_root_and_system_history_is_cross_run(self):
        with self.Session() as db:
            first_draft, _ = create_or_get_draft(db, self.run_ids[0], "template_only", "v1")
            first_draft = replace_recipients(db, first_draft["id"], first_draft["revision"], [{"email": "one@example.com", "type": "to"}, {"email": "two@example.com", "type": "cc"}])
            patches = self._delivery_patches(RefusingLastSmtp())
            with patches[0], patches[1], patches[2]:
                partial = send_formal(db, first_draft["id"], self._formal_payload(first_draft["revision"], None), "127.0.0.1", "test")
            self.assertEqual(partial["status"], "partial")

            patches = self._delivery_patches(AcceptingSmtp())
            with patches[0], patches[1], patches[2]:
                replacement = send_formal(db, first_draft["id"], self._formal_payload(first_draft["revision"], partial["id"]), "127.0.0.1", "test")
            old_detail = get_delivery(db, partial["id"])
            self.assertEqual(old_detail["chain_state"], "closed_by_full_resend")
            self.assertEqual(old_detail["replacement_delivery_id"], replacement["id"])
            event = db.execute(select(HandoverEmailDeliveryEvent).where(HandoverEmailDeliveryEvent.delivery_id == partial["id"])).scalar_one()
            self.assertEqual(event.related_delivery_id, replacement["id"])
            self.assertEqual(db.get(HandoverEmailDelivery, partial["id"]).status, "partial")

            second_draft, _ = create_or_get_draft(db, self.run_ids[1], "template_only", "v1")
            second_draft = replace_recipients(db, second_draft["id"], second_draft["revision"], [{"email": "other@example.com", "type": "to"}])
            patches = self._delivery_patches(AcceptingSmtp())
            with patches[0], patches[1], patches[2]:
                send_formal(db, second_draft["id"], self._formal_payload(second_draft["revision"], None), "127.0.0.1", "test")

            history = list_system_deliveries(db, self.system_id, page=1, page_size=2, delivery_type="formal")
            self.assertEqual(history["total"], 3)
            self.assertEqual(len(history["items"]), 2)
            self.assertEqual({item["review_run_no"] for item in history["items"]}, {1, 2})

    def test_stale_formal_confirmation_is_rejected(self):
        with self.Session() as db:
            draft, _ = create_or_get_draft(db, self.run_ids[0], "template_only", "v1")
            draft = replace_recipients(db, draft["id"], draft["revision"], [{"email": "to@example.com", "type": "to"}])
            patches = self._delivery_patches(AcceptingSmtp())
            with patches[0], patches[1], patches[2]:
                send_formal(db, draft["id"], self._formal_payload(draft["revision"], None), "127.0.0.1", "test")
                with self.assertRaises(HandoverError) as caught:
                    send_formal(db, draft["id"], self._formal_payload(draft["revision"], None), "127.0.0.1", "test")
            self.assertEqual(caught.exception.code, "FORMAL_HISTORY_CHANGED")

    def test_pending_blocks_edit_until_reconciled_without_operator(self):
        with self.Session() as db:
            draft_resource_value, _ = create_or_get_draft(db, self.run_ids[0], "template_only", "v1")
            draft_resource_value = replace_recipients(db, draft_resource_value["id"], draft_resource_value["revision"], [{"email": "to@example.com", "type": "to"}])
            draft = db.get(HandoverEmailDraft, draft_resource_value["id"])
            patches = self._delivery_patches(AcceptingSmtp())
            with patches[0], patches[1], patches[2]:
                snapshot = _snapshot(db, draft)
                pending = _create_pending(db, draft, "formal", str(uuid.uuid4()), {"type": "formal", "draft_id": draft.id}, snapshot, {}, "127.0.0.1", "test", FORMAL_CONFIRMATION, None, None)
                with self.assertRaises(HandoverError) as caught:
                    save_draft(db, draft.id, draft.revision, "阻断", "<p>阻断</p>")
                self.assertEqual(caught.exception.code, "PENDING_RECONCILIATION_REQUIRED")
                resolved = resolve_pending(db, pending.id, {"resolution": "sent", "reason": "已核对网关", "confirmed": True, "confirmation_text": RECONCILE_CONFIRMATION}, "127.0.0.1", "test")
            self.assertIsNone(resolved["operator"])
            current = draft_resource(db, db.get(HandoverEmailDraft, draft.id))
            self.assertIn("edit", current["allowed_actions"])
            saved = save_draft(db, draft.id, current["revision"], "恢复编辑", "<p>恢复编辑</p>")
            self.assertEqual(saved["subject"], "恢复编辑")

    def test_existing_database_current_backfill_prefers_active_then_latest_sent(self):
        legacy_path = Path(self.temp.name) / "legacy.db"
        legacy_engine = create_engine(f"sqlite:///{legacy_path}")
        with legacy_engine.begin() as connection:
            connection.execute(text("""
                CREATE TABLE handover_email_drafts (
                    id INTEGER PRIMARY KEY, review_run_id INTEGER NOT NULL, status VARCHAR(16) NOT NULL,
                    html_body TEXT NOT NULL, updated_at DATETIME NOT NULL
                )
            """))
            connection.execute(text("""
                CREATE TABLE handover_email_delivery_events (
                    id INTEGER PRIMARY KEY, delivery_id INTEGER NOT NULL, event_type VARCHAR(64) NOT NULL
                )
            """))
            connection.execute(text("""
                INSERT INTO handover_email_drafts (id, review_run_id, status, html_body, updated_at) VALUES
                (1, 10, 'sent', '', '2026-07-14 10:00:00'),
                (2, 10, 'active', '', '2026-07-14 09:00:00'),
                (3, 20, 'sent', '', '2026-07-14 10:00:00'),
                (4, 20, 'sent', '', '2026-07-14 11:00:00'),
                (5, 30, 'abandoned', '', '2026-07-14 12:00:00')
            """))
        with patch("db.init_db.engine", legacy_engine):
            _migrate_continuous_handover_email()
        with legacy_engine.connect() as connection:
            current_ids = connection.execute(text("SELECT id FROM handover_email_drafts WHERE is_current = 1 ORDER BY id")).scalars().all()
        columns = {column["name"] for column in inspect(legacy_engine).get_columns("handover_email_delivery_events")}
        indexes = {index["name"] for index in inspect(legacy_engine).get_indexes("handover_email_drafts")}
        self.assertEqual(current_ids, [2, 4])
        self.assertIn("related_delivery_id", columns)
        self.assertIn("uq_handover_current_draft_per_run", indexes)
        legacy_engine.dispose()

    def test_unknown_smtp_outcome_stays_pending(self):
        with self.Session() as db:
            draft, _ = create_or_get_draft(db, self.run_ids[0], "template_only", "v1")
            draft = replace_recipients(db, draft["id"], draft["revision"], [{"email": "to@example.com", "type": "to"}])
            patches = self._delivery_patches(UnknownOutcomeSmtp())
            with patches[0], patches[1], patches[2]:
                delivery = send_formal(db, draft["id"], self._formal_payload(draft["revision"], None), "127.0.0.1", "test")
            self.assertEqual(delivery["status"], "pending")
            self.assertEqual(db.get(HandoverEmailDraft, draft["id"]).status, "active")
            current = draft_resource(db, db.get(HandoverEmailDraft, draft["id"]))
            self.assertEqual(current["allowed_actions"], [])

    def test_concurrent_formal_commands_create_only_one_pending_snapshot(self):
        with self.Session() as db:
            draft, _ = create_or_get_draft(db, self.run_ids[0], "template_only", "v1")
            draft = replace_recipients(db, draft["id"], draft["revision"], [{"email": "to@example.com", "type": "to"}])
        entered = threading.Event()
        release = threading.Event()
        first_result = {}

        def first_command():
            with self.Session() as thread_db:
                try:
                    first_result["delivery"] = send_formal(thread_db, draft["id"], self._formal_payload(draft["revision"], None), "127.0.0.1", "thread-1")
                except Exception as exc:  # pragma: no cover - assertion reports unexpected thread errors
                    first_result["error"] = exc

        patches = self._delivery_patches(BlockingSmtp(entered, release))
        with patches[0], patches[1], patches[2]:
            thread = threading.Thread(target=first_command)
            thread.start()
            self.assertTrue(entered.wait(timeout=5))
            with self.Session() as second_db:
                with self.assertRaises(HandoverError) as caught:
                    send_formal(second_db, draft["id"], self._formal_payload(draft["revision"], None), "127.0.0.1", "thread-2")
            release.set()
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", first_result)
        self.assertEqual(caught.exception.code, "PENDING_RECONCILIATION_REQUIRED")
        with self.Session() as db:
            self.assertEqual(len(db.execute(select(HandoverEmailDelivery)).scalars().all()), 1)


if __name__ == "__main__":
    unittest.main()
