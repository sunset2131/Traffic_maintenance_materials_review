import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from pipeline import ai_client as ai
from services import ai_execution as execution


def reply(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


def test_invalid_completed_json_has_one_deadline():
    fn = Mock(side_effect=[reply('{"a":1,"a":2}'), reply("not json"), reply('{"a":3}')])
    assert ai.validated_request(fn, "scoring", [], lambda obj: obj["a"], 3) == 3
    assert len({c.kwargs["deadline"] for c in fn.call_args_list}) == 1


@pytest.mark.parametrize("code", ["BUDGET_EXHAUSTED", "AIOS_RATE_LIMITED", "AIOS_BAD_RESPONSE"])
def test_no_retry_on_delivery_failure(code):
    fn = Mock(side_effect=ai.ModelRequestError(code))
    with pytest.raises(ai.ModelRequestError, match=code):
        ai.validated_request(fn, "extract", [], dict, 3)
    fn.assert_called_once()


def test_extract_is_normalized_and_never_exposes_item_name():
    with patch.object(ai, "execute_model_request") as request:
        ai.create_chat_completion(messages=[], purpose="extract:private-name")
        assert request.call_args.kwargs["purpose"] == "extract"
        assert "private-name" not in str(request.call_args)


def test_invalid_output_never_restarts_a_worker_without_one_second_left():
    send = Mock(return_value=reply("invalid"))
    with patch.object(ai, "remaining", return_value=0.5):
        with pytest.raises(ai.ModelRequestError, match="BUDGET_EXHAUSTED"):
            ai.validated_request(send, "scoring", [], dict, 3)
    send.assert_called_once()


def test_busy_global_slot_releases_purpose_and_times_out_without_child(monkeypatch, tmp_path):
    # Isolate this test's named mutex from other checkouts and concurrent test runs.
    monkeypatch.setattr("services.process_control.DATABASE_URL", str(tmp_path))
    slot = execution.InstanceLock("ai-global-0")
    assert slot.acquire()
    try:
        with patch.object(execution, "OwnedProcess") as process, patch.object(execution,"AIOS_MAX_CONCURRENCY",1):
            with pytest.raises(ai.ModelRequestError, match="BUDGET_EXHAUSTED"):
                execution.execute_model_request([], purpose="asset_summary", deadline=time.monotonic()+0.15)
            process.assert_not_called()
            local = execution.InstanceLock("ai-summary-0")
            try:
                assert local.acquire()
            finally:
                local.close()
    finally:
        slot.close()
