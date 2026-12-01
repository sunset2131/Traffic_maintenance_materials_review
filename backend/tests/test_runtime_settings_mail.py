import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from db.models import Base, ReviewMilestoneSummary, ReviewNotification, ReviewRun, System, SystemContact
from services import email_service, notification_service
from services.milestone_summary_manager import MilestoneSummaryManager, discard_pending_notifications
from services.runtime_settings import boundary


class RuntimeSettingsMailTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(engine, expire_on_commit=False)
        self.manager = MilestoneSummaryManager(self.sessions)
        self.values = {
            "NOTIFICATION_ENABLED": True,
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": 465,
            "SMTP_FROM": "sender@example.test",
            "SMTP_USERNAME": "old-user",
            "SMTP_PASSWORD": "old-test-secret",
            "SMTP_USE_SSL": True,
            "SMTP_TIMEOUT": 7,
        }
        self.enterContext(patch.object(config, "_settings_provider", lambda: dict(self.values)))
        self.validate = self.enterContext(patch.object(
            boundary, "validate_target", side_effect=lambda field, host, *, port: boundary.Endpoint(host, port, "192.0.2.1")
        ))
        self.ssl_client = self.enterContext(patch.object(email_service.smtplib, "SMTP_SSL"))
        self.starttls_client = self.enterContext(patch.object(email_service.smtplib, "SMTP"))
        self.ssl_client.return_value.connect.return_value = (220, b"OK")
        self.starttls_client.return_value.connect.return_value = (220, b"OK")
        self.enterContext(patch.object(notification_service, "build_review_pdf", return_value=b"%PDF"))

    def queue_review(self, *, contacts=1, status="ready"):
        with self.sessions.begin() as db:
            system = System(
                system_key=f"mail-{db.query(System).count()}",
                system_name="Mail settings",
                normalized_name="mail settings",
                domain="S",
            )
            db.add(system)
            db.flush()
            run = ReviewRun(
                system_id=system.id, run_no=1, review_type="full", status="passed", result_message="",
                domain="S", system_name=system.system_name, merged_report_json="{}", raw_report_json="{}",
            )
            db.add(run)
            db.flush()
            summary = ReviewMilestoneSummary(
                review_run_id=run.id, status=status, notification_requested=True, source_report_hash="hash",
            )
            db.add(summary)
            for position in range(contacts):
                db.add(SystemContact(system_id=system.id, email=f"reviewer-{position}@example.test", enabled=True))
            db.flush()
            return run.id, summary.id

    def test_disable_consumes_ready_and_waiting_notifications_without_replay(self):
        first_run, ready_summary = self.queue_review()
        waiting_run, waiting_summary = self.queue_review(status="pending")
        self.values["NOTIFICATION_ENABLED"] = False
        self.ssl_client.assert_not_called()

        self.manager._dispatch_terminal_notification(ready_summary)
        self.manager._dispatch_pending_notifications()
        self.ssl_client.assert_not_called()
        with self.sessions.begin() as db:
            self.assertTrue(db.get(ReviewMilestoneSummary, ready_summary).notification_dispatched)
            waiting = db.get(ReviewMilestoneSummary, waiting_summary)
            self.assertTrue(waiting.notification_dispatched)
            waiting.status = "ready"

        self.values["NOTIFICATION_ENABLED"] = True
        self.manager._dispatch_pending_notifications()
        self.ssl_client.assert_not_called()
        new_run, _ = self.queue_review()
        self.manager._dispatch_pending_notifications()
        with self.sessions() as db:
            notifications = db.scalars(select(ReviewNotification)).all()
            self.assertEqual([(row.run_id, row.status) for row in notifications], [(new_run, "sent")])
        self.assertNotIn(new_run, {first_run, waiting_run})

    def test_transition_hook_consumes_queue_even_without_worker_poll(self):
        _, summary_id = self.queue_review()
        with self.sessions.begin() as db:
            discard_pending_notifications(db)
        self.manager._dispatch_pending_notifications()
        self.ssl_client.assert_not_called()
        with self.sessions() as db:
            self.assertTrue(db.get(ReviewMilestoneSummary, summary_id).notification_dispatched)

    def test_disable_during_report_render_skips_manual_delivery(self):
        run_id, _ = self.queue_review()

        def render_report(*args, **kwargs):
            self.values["NOTIFICATION_ENABLED"] = False
            return b"%PDF"

        notification_service.build_review_pdf.side_effect = render_report
        with self.sessions() as db:
            result = notification_service.send_review_run_notification(db, run_id)
            self.assertEqual(result["reason"], "notification_disabled")
            self.assertIsNone(db.scalar(select(ReviewNotification)))
        self.ssl_client.assert_not_called()

    def test_running_session_keeps_settings_and_history_after_disable(self):
        run_id, _ = self.queue_review(contacts=2)
        original_session = self.ssl_client.return_value

        def switch_settings(*args):
            self.values.update(
                NOTIFICATION_ENABLED=False,
                SMTP_HOST="other.example.test",
                SMTP_PORT=587,
                SMTP_FROM="other@example.test",
                SMTP_USERNAME="new-user",
                SMTP_PASSWORD="new-test-secret",
                SMTP_USE_SSL=False,
                SMTP_TIMEOUT=8,
            )
            return 220, b"OK"

        original_session.connect.side_effect = switch_settings
        with self.sessions() as db:
            result = notification_service.send_review_run_notification(db, run_id)
            self.assertEqual((result["status"], result["reason"], result["sent"]), ("sent", "notification_disabled", 1))
            history = db.scalars(select(ReviewNotification)).one()
            self.assertEqual(history.status, "sent")
            self.assertIsNotNone(history.sent_at)
        self.validate.assert_called_once_with("SMTP_HOST", "smtp.example.test", port=465)
        original_session.connect.assert_called_once_with("192.0.2.1", 465)
        self.assertEqual(original_session._host, "smtp.example.test")
        self.assertEqual(self.ssl_client.call_args.kwargs["timeout"], 7)
        original_session.login.assert_called_once_with("old-user", "old-test-secret")
        self.assertEqual(original_session.send_message.call_args.args[0]["From"], "sender@example.test")
        self.starttls_client.assert_not_called()

        self.values["NOTIFICATION_ENABLED"] = True
        email_service.send_email("reviewer@example.test", "Subject", "Body")
        next_session = self.starttls_client.return_value
        next_session.connect.assert_called_once_with("192.0.2.1", 587)
        self.assertEqual(next_session._host, "other.example.test")
        self.assertTrue(next_session.starttls.call_args.kwargs["context"].check_hostname)
        next_session.login.assert_called_once_with("new-user", "new-test-secret")
        self.assertEqual(next_session.send_message.call_args.args[0]["From"], "other@example.test")

    def test_runtime_send_failure_keeps_a_sanitized_history_record(self):
        run_id, _ = self.queue_review()
        self.ssl_client.return_value.login.side_effect = email_service.smtplib.SMTPAuthenticationError(
            535, b"old-test-secret from remote error"
        )
        with self.sessions() as db:
            result = notification_service.send_review_run_notification(db, run_id)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(db.scalars(select(ReviewNotification)).one().error_message, "SMTP 邮件发送失败")


if __name__ == "__main__":
    unittest.main()
