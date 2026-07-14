import io
import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db import handover_models  # noqa: F401
from db.models import Base, ReviewRun, System
from db.handover_models import HandoverEmailDelivery, HandoverEmailDeliveryEvent, HandoverEmailDraft
from services.handover_delivery import (
    FORMAL_CONFIRMATION,
    RECONCILE_CONFIRMATION,
    _create_pending,
    _snapshot,
    resolve_pending,
    retry_unchanged,
    send_formal,
)
from services.handover_draft import (
    create_or_get_draft,
    preview_recipient_import,
    replace_recipients,
    save_draft,
)
from services.handover_errors import HandoverError
from services.handover_profile import generate_profile
from services.handover_security import sanitize_html, scan_secret


class FakeSmtp:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def login(self, *_args):
        return None

    def sendmail(self, _sender, _targets, _message):
        return {}


class RefusingSmtp(FakeSmtp):
    def sendmail(self, _sender, targets, _message):
        return {targets[-1]: (550, b"rejected")}


class HandoverTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.temp.name) / 'test.db'}")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        with self.Session() as db:
            system = System(system_key="s:test", system_name="标签库", normalized_name="标签库", domain="S")
            db.add(system)
            db.flush()
            report = {
                "system_name": "标签库",
                "summary": {"failed": 0},
                "check_results": [{
                    "item_name": "系统基本信息",
                    "fields": {"系统等级": {"found": True, "value": "三级", "source": "系统信息.xlsx", "evidence": "系统等级：三级", "confidence": "high"}},
                }],
            }
            run = ReviewRun(system_id=system.id, run_no=1, review_type="full", status="passed", result_message="通过", domain="S", system_name="标签库", total=1, passed=1, failed=0, pass_rate=100, merged_report_json=json.dumps(report, ensure_ascii=False), raw_report_json=json.dumps(report, ensure_ascii=False))
            db.add(run)
            db.commit()
            self.run_id = run.id

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def test_profile_draft_revision_and_secret_block(self):
        with self.Session() as db:
            profile, generating = generate_profile(db, self.run_id)
            self.assertFalse(generating)
            self.assertEqual(profile["status"], "partial")
            draft, created = create_or_get_draft(db, self.run_id, "ai", "v1")
            self.assertTrue(created)
            self.assertIn("三级", draft["html_body"])
            same, created = create_or_get_draft(db, self.run_id, "ai", "v1")
            self.assertFalse(created)
            self.assertEqual(same["id"], draft["id"])
            saved = save_draft(db, draft["id"], draft["revision"], "主题", "<p>正文</p>")
            self.assertEqual(saved["revision"], 2)
            with self.assertRaises(HandoverError) as caught:
                save_draft(db, draft["id"], 2, "主题", "<p>password=secret123</p>")
            self.assertEqual(caught.exception.code, "ACCOUNT_SECRET_DETECTED")

    def test_html_sanitization_and_secret_rules(self):
        cleaned, removed = sanitize_html('<p onclick="x()">ok<script>alert(1)</script></p>')
        self.assertEqual(cleaned, "<p>ok</p>")
        self.assertTrue(removed)
        self.assertTrue(scan_secret("Authorization: Bearer abcdefghijk"))
        self.assertFalse(scan_secret("host=10.0.0.1 port=8080 account=service_user"))

    def test_xlsx_any_error_blocks_apply(self):
        with self.Session() as db:
            generate_profile(db, self.run_id)
            draft, _ = create_or_get_draft(db, self.run_id, "ai", "v1")
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(["邮箱", "类型"])
            sheet.append(["valid@example.com", "收件人"])
            sheet.append(["broken", "抄送"])
            output = io.BytesIO(); workbook.save(output)
            preview = preview_recipient_import(db, draft["id"], draft["revision"], output.getvalue())
            self.assertFalse(preview["can_apply"])
            self.assertEqual(preview["errors"][0]["row"], 3)
            self.assertEqual(db.get(HandoverEmailDraft, draft["id"]).revision, 1)

    def test_formal_send_is_idempotent_and_locks_root(self):
        with self.Session() as db:
            generate_profile(db, self.run_id)
            draft, _ = create_or_get_draft(db, self.run_id, "ai", "v1")
            draft = replace_recipients(db, draft["id"], draft["revision"], [{"email": "to@example.com", "type": "to"}, {"email": "cc@example.com", "type": "cc"}])
            key = str(uuid.uuid4())
            payload = {"expected_revision": draft["revision"], "idempotency_key": key, "operator": {"name": "张三", "email": "operator@example.com"}, "confirmed": True, "confirmation_text": FORMAL_CONFIRMATION}
            settings = {"SMTP_HOST": "smtp.internal", "SMTP_FROM": "sender@example.com", "HANDOVER_REPLY_TO": "reply@example.com"}
            with patch.multiple("services.handover_delivery", **settings), patch("services.handover_delivery.delivery_config_status", return_value=(True, [])), patch("services.handover_delivery._smtp_client", return_value=FakeSmtp()):
                first = send_formal(db, draft["id"], payload, "127.0.0.1", "test")
                second = send_formal(db, draft["id"], payload, "127.0.0.1", "test")
            self.assertEqual(first["id"], second["id"])
            self.assertEqual(first["status"], "sent")
            self.assertEqual(db.get(HandoverEmailDraft, draft["id"]).status, "sent")
            self.assertEqual(db.execute(select(HandoverEmailDelivery)).scalars().all().__len__(), 1)

    def test_partial_retry_uses_failed_target_and_completes_root(self):
        with self.Session() as db:
            generate_profile(db, self.run_id)
            draft, _ = create_or_get_draft(db, self.run_id, "ai", "v1")
            draft = replace_recipients(db, draft["id"], draft["revision"], [{"email": "one@example.com", "type": "to"}, {"email": "two@example.com", "type": "cc"}])
            operator = {"name": "张三", "email": "operator@example.com"}
            settings = {"SMTP_HOST": "smtp.internal", "SMTP_FROM": "sender@example.com", "HANDOVER_REPLY_TO": "reply@example.com"}
            formal_payload = {"expected_revision": draft["revision"], "idempotency_key": str(uuid.uuid4()), "operator": operator, "confirmed": True, "confirmation_text": FORMAL_CONFIRMATION}
            with patch.multiple("services.handover_delivery", **settings), patch("services.handover_delivery.delivery_config_status", return_value=(True, [])), patch("services.handover_delivery._smtp_client", return_value=RefusingSmtp()):
                first = send_formal(db, draft["id"], formal_payload, "127.0.0.1", "test")
            self.assertEqual(first["status"], "partial")
            retry_payload = {"idempotency_key": str(uuid.uuid4()), "operator": operator, "confirmed": True, "confirmation_text": FORMAL_CONFIRMATION}
            with patch.multiple("services.handover_delivery", **settings), patch("services.handover_delivery.delivery_config_status", return_value=(True, [])), patch("services.handover_delivery._smtp_client", return_value=FakeSmtp()):
                retry = retry_unchanged(db, first["id"], retry_payload, "127.0.0.1", "test")
            envelope = [item for item in retry["recipients"] if item["is_envelope_recipient"]]
            self.assertEqual([item["email"] for item in envelope], ["two@example.com"])
            self.assertEqual(db.get(HandoverEmailDraft, draft["id"]).status, "sent")

    def test_pending_reconciliation_is_append_only_and_once(self):
        with self.Session() as db:
            generate_profile(db, self.run_id)
            draft_resource, _ = create_or_get_draft(db, self.run_id, "ai", "v1")
            draft_resource = replace_recipients(db, draft_resource["id"], draft_resource["revision"], [{"email": "to@example.com", "type": "to"}])
            draft = db.get(HandoverEmailDraft, draft_resource["id"])
            settings = {"SMTP_HOST": "smtp.internal", "SMTP_FROM": "sender@example.com", "HANDOVER_REPLY_TO": "reply@example.com"}
            operator = {"name": "张三", "email": "operator@example.com"}
            with patch.multiple("services.handover_delivery", **settings), patch("services.handover_delivery.delivery_config_status", return_value=(True, [])):
                snapshot = _snapshot(db, draft)
                pending = _create_pending(db, draft, "formal", str(uuid.uuid4()), {"type": "formal", "draft_id": draft.id}, snapshot, operator, "127.0.0.1", "test", FORMAL_CONFIRMATION, None, None)
                payload = {"resolution": "sent", "reason": "已核对 SMTP 网关日志", "external_reference": "INC-1", "operator": operator, "confirmed": True, "confirmation_text": RECONCILE_CONFIRMATION}
                result = resolve_pending(db, pending.id, payload, "127.0.0.1", "test")
                self.assertEqual(result["status"], "sent")
                with self.assertRaises(HandoverError) as caught:
                    resolve_pending(db, pending.id, payload, "127.0.0.1", "test")
            self.assertEqual(caught.exception.code, "DELIVERY_NOT_PENDING")
            self.assertEqual(len(db.execute(select(HandoverEmailDeliveryEvent)).scalars().all()), 1)


if __name__ == "__main__":
    unittest.main()
