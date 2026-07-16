import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db import handover_models  # noqa: F401
from db.handover_models import SystemInformationProfile
from db.models import Base, ReviewRun, System
from services.handover_draft import create_or_get_draft
from services.handover_profile import (
    _build_profile,
    _merge_candidates,
    normalize_profile_entry,
)
from services.handover_security import SECRET_RULE_VERSION
from services.handover_template import PENDING, _value, render_template


def candidate(value, confidence="low", source="source.docx", evidence="evidence"):
    return {
        "value": value,
        "source_file": source,
        "evidence": evidence,
        "confidence": confidence,
        "review_item": "测试项",
        "extracted_at": "2026-07-16T00:00:00Z",
        "source_redacted": False,
        "evidence_redacted": False,
        "secret_rule_version": SECRET_RULE_VERSION,
    }


class HandoverProfileContractTest(unittest.TestCase):
    def setUp(self):
        self.run = SimpleNamespace(
            system_name="测试系统",
            source_file_name="材料.zip",
            created_at=datetime(2026, 7, 16),
        )

    def _profile_for(self, fields):
        report = {"check_results": [{"item_name": "检查项", "fields": fields}]}
        return _build_profile(report, self.run)[0]

    def test_medium_and_low_values_without_metadata_are_kept(self):
        profile = self._profile_for({
            "系统等级": {"found": True, "value": "三级", "confidence": "medium"},
            "运维主管": {"found": True, "value": "张三", "confidence": "low"},
        })

        self.assertEqual(profile["system_level"]["value"], "三级")
        self.assertEqual(profile["system_level"]["selection_method"], "unique")
        self.assertEqual(profile["operations_manager"]["value"], "张三")
        self.assertEqual(profile["operations_manager"]["source_file"], "")
        self.assertEqual(profile["operations_manager"]["evidence"], "")

    def test_sensitive_metadata_is_cleared_but_safe_value_is_kept(self):
        profile = self._profile_for({
            "系统等级": {
                "found": True,
                "value": "三级",
                "source": "password=source-secret",
                "evidence": "token=abcdefghi",
                "confidence": "medium",
            },
        })
        entry = profile["system_level"]
        selected = entry["candidates"][0]

        self.assertEqual(entry["value"], "三级")
        self.assertEqual(selected["source_file"], "")
        self.assertEqual(selected["evidence"], "")
        self.assertTrue(selected["source_redacted"])
        self.assertTrue(selected["evidence_redacted"])
        self.assertEqual(selected["secret_rule_version"], SECRET_RULE_VERSION)
        serialized = json.dumps(profile, ensure_ascii=False)
        self.assertNotIn("source-secret", serialized)
        self.assertNotIn("abcdefghi", serialized)

    def test_sensitive_value_is_discarded_without_retaining_content(self):
        secret = "password=not-for-storage"
        profile = self._profile_for({
            "系统等级": {"found": True, "value": secret, "source": "source.docx"},
        })
        entry = profile["system_level"]

        self.assertIsNone(entry["value"])
        self.assertEqual(entry["selection_method"], "none")
        self.assertEqual(entry["sensitive_value_discarded_count"], 1)
        self.assertNotIn(secret, json.dumps(profile, ensure_ascii=False))

    def test_internal_ai_selection_wins_and_fallback_preserves_conflict(self):
        candidates = [candidate("first", "low"), candidate("second", "high")]
        with patch("services.handover_profile._resolve_with_internal_ai", return_value=candidates[1]):
            resolved = _merge_candidates(candidates)
        with patch("services.handover_profile._resolve_with_internal_ai", return_value=None):
            fallback = _merge_candidates(candidates)

        self.assertEqual(resolved["value"], "second")
        self.assertEqual(resolved["selection_method"], "internal_ai")
        self.assertEqual(resolved["status"], "resolved")
        self.assertEqual(fallback["value"], "first")
        self.assertEqual(fallback["selection_method"], "first_candidate_fallback")
        self.assertEqual(fallback["status"], "conflict")

    def test_candidate_order_and_whitespace_deduplication_are_stable(self):
        values = [candidate(" First  Value ", "low"), candidate("first value", "high"), candidate("Second", "high")]
        with patch("services.handover_profile._resolve_with_internal_ai", return_value=None):
            entry = _merge_candidates(values)

        self.assertEqual([item["value"] for item in entry["candidates"]], [" First  Value ", "Second"])
        self.assertEqual(entry["value"], " First  Value ")

    def test_legacy_conflict_is_normalized_without_mutating_input(self):
        raw = {
            "value": None,
            "status": "conflict",
            "candidates": [candidate("first"), candidate("second")],
        }
        before = json.dumps(raw, ensure_ascii=False, sort_keys=True)
        normalized = normalize_profile_entry(raw)

        self.assertEqual(normalized["value"], "first")
        self.assertEqual(normalized["selection_method"], "first_candidate_fallback")
        self.assertEqual(normalized["status"], "conflict")
        self.assertEqual(json.dumps(raw, ensure_ascii=False, sort_keys=True), before)

    def test_unknown_selection_and_malformed_candidates_fail_closed(self):
        entry = normalize_profile_entry({
            "value": " ",
            "status": "resolved",
            "selection_method": "future_method",
            "candidates": [None, {}, {"value": "password=hidden-value"}],
        })

        self.assertIsNone(entry["value"])
        self.assertEqual(entry["selection_method"], "none")
        self.assertEqual(entry["sensitive_value_discarded_count"], 1)

        explicitly_unsafe = normalize_profile_entry({"value": "标记值", "secret_free": False})
        self.assertIsNone(explicitly_unsafe["value"])
        self.assertEqual(explicitly_unsafe["sensitive_value_discarded_count"], 1)


class HandoverTemplatePrefillTest(unittest.TestCase):
    def test_value_ignores_confidence_source_evidence_and_conflict_status(self):
        entry = {"value": "  可用值  ", "status": "conflict", "confidence": "low"}
        with patch("services.handover_template.HANDOVER_AI_DIRECT_PREFILL_ENABLED", True):
            self.assertEqual(_value(entry, "字段"), "可用值")

    def test_disabled_empty_and_sensitive_values_use_placeholder(self):
        with patch("services.handover_template.HANDOVER_AI_DIRECT_PREFILL_ENABLED", False):
            self.assertEqual(_value({"value": "可用值"}, "字段"), PENDING.format("字段"))
        with patch("services.handover_template.HANDOVER_AI_DIRECT_PREFILL_ENABLED", True):
            self.assertEqual(_value({"value": " "}, "字段"), PENDING.format("字段"))
            self.assertEqual(_value({"value": "token=abcdefgh"}, "字段"), PENDING.format("字段"))
            self.assertEqual(_value({"value": "标记值", "secret_free": False}, "字段"), PENDING.format("字段"))

    def test_template_escapes_profile_values(self):
        profile = {"system_name": {"value": "<研发系统>", "status": "resolved", "candidates": []}}
        with patch("services.handover_template.HANDOVER_AI_DIRECT_PREFILL_ENABLED", True):
            _subject, html = render_template("v1", profile, "fallback")
        self.assertIn("&lt;研发系统&gt;", html)
        self.assertNotIn("<研发系统>", html)


class HandoverDraftPolicyTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.temp.name) / 'draft.db'}")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        with self.Session() as db:
            system = System(system_key="prefill:test", system_name="策略测试", normalized_name="策略测试", domain="S")
            db.add(system)
            db.flush()
            report = {"system_name": system.system_name, "summary": {"failed": 0}, "check_results": []}
            run_ids = []
            for run_no in (1, 2, 3):
                run = ReviewRun(
                    system_id=system.id, run_no=run_no, review_type="full", status="passed", result_message="通过",
                    domain="S", system_name=system.system_name, total=0, passed=0, failed=0, pass_rate=100,
                    merged_report_json=json.dumps(report, ensure_ascii=False), raw_report_json=json.dumps(report, ensure_ascii=False),
                )
                db.add(run)
                db.flush()
                run_ids.append(run.id)
                if run_no <= 2:
                    db.add(SystemInformationProfile(
                        review_run_id=run.id, status="ready", generation_no=1,
                        attempt_id=f"prefill-policy-test-{run_no}", source_report_hash="a" * 64,
                        provider_type="deterministic", profile_schema_version="v1",
                        profile_json=json.dumps({"system_name": {"value": "策略测试", "status": "resolved", "candidates": []}}, ensure_ascii=False),
                    ))
            db.commit()
            self.run_ids = run_ids

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def test_new_ai_draft_persists_policy_and_normalized_profile(self):
        with self.Session() as db, \
             patch("services.handover_draft.HANDOVER_AI_DIRECT_PREFILL_ENABLED", True), \
             patch("services.handover_template.HANDOVER_AI_DIRECT_PREFILL_ENABLED", True):
            resource, created = create_or_get_draft(db, self.run_ids[0], "ai", "v1")

        self.assertTrue(created)
        self.assertEqual(resource["prefill_policy"], "any_safe_value")
        self.assertEqual(resource["profile"]["profile"]["system_name"]["selection_method"], "unique")
        self.assertIn("策略测试", resource["html_body"])

    def test_disabled_and_template_only_policies_are_persisted(self):
        with self.Session() as db, \
             patch("services.handover_draft.HANDOVER_AI_DIRECT_PREFILL_ENABLED", False), \
             patch("services.handover_template.HANDOVER_AI_DIRECT_PREFILL_ENABLED", False):
            disabled, _created = create_or_get_draft(db, self.run_ids[1], "ai", "v1")
        with self.Session() as db:
            manual, _created = create_or_get_draft(db, self.run_ids[2], "template_only", "v1")

        self.assertEqual(disabled["prefill_policy"], "disabled")
        self.assertIn(PENDING.format("系统名称"), disabled["html_body"])
        self.assertEqual(manual["prefill_policy"], "template_only")


class HandoverPrefillMigrationTest(unittest.TestCase):
    def test_migration_is_idempotent_and_preserves_existing_policy(self):
        with tempfile.TemporaryDirectory() as temp:
            engine = create_engine(f"sqlite:///{Path(temp) / 'migration.db'}")
            with engine.begin() as connection:
                connection.execute(text("""
                    CREATE TABLE handover_email_drafts (
                        id INTEGER PRIMARY KEY, review_run_id INTEGER NOT NULL, creation_mode VARCHAR(24) NOT NULL,
                        status VARCHAR(16) NOT NULL, html_body TEXT NOT NULL, revision INTEGER NOT NULL,
                        updated_at DATETIME NOT NULL
                    )
                """))
                connection.execute(text("""
                    INSERT INTO handover_email_drafts
                        (id, review_run_id, creation_mode, status, html_body, revision, updated_at)
                    VALUES
                        (1, 10, 'ai', 'sent', '<p>unchanged</p>', 7, '2026-07-16 10:00:00'),
                        (2, 20, 'template_only', 'active', '<p>manual</p>', 3, '2026-07-16 11:00:00')
                """))

            with patch("db.init_db.engine", engine):
                from db.init_db import _migrate_continuous_handover_email
                _migrate_continuous_handover_email()
                with engine.connect() as connection:
                    initial_policies = connection.execute(text(
                        "SELECT id, prefill_policy FROM handover_email_drafts ORDER BY id"
                    )).all()
                with engine.begin() as connection:
                    connection.execute(text("UPDATE handover_email_drafts SET prefill_policy='any_safe_value' WHERE id=1"))
                _migrate_continuous_handover_email()

            with engine.connect() as connection:
                rows = connection.execute(text("""
                    SELECT id, prefill_policy, html_body, revision
                    FROM handover_email_drafts ORDER BY id
                """)).all()
            columns = {column["name"] for column in inspect(engine).get_columns("handover_email_drafts")}
            engine.dispose()

        self.assertIn("prefill_policy", columns)
        self.assertEqual(initial_policies, [(1, "legacy_high_only"), (2, "template_only")])
        self.assertEqual(rows[0], (1, "any_safe_value", "<p>unchanged</p>", 7))
        self.assertEqual(rows[1], (2, "template_only", "<p>manual</p>", 3))


if __name__ == "__main__":
    unittest.main()
