from unittest.mock import patch
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import json

from pipeline import material_index, ai_decision, ai_extractor
from services import handover_profile


import time
import httpx
import pytest

from services import aios_client as client


@pytest.mark.parametrize("status", [200, 301, 401, 403, 429, 500, 502, 503, 504])
def test_never_follow_or_retry(status):
    calls = []

    def respond(request):
        calls.append(1)
        return httpx.Response(status, headers={"location":"http://invalid.invalid"},
                              json={"detail":{"code":"SECRET"}, "choices":[]})

    with pytest.raises(client.ModelRequestError) as exc:
        client.send([dict(role="user",content="synthetic")], "probe", time.monotonic()+3,
                    "a"*64, transport=httpx.MockTransport(respond))
    assert calls == [1] and "SECRET" not in str(exc.value)


def test_no_send_past_deadline():
    with pytest.raises(client.ModelRequestError, match="BUDGET_EXHAUSTED"):
        client.send([], "probe", time.monotonic()-1, "a"*64,
                    transport=httpx.MockTransport(lambda r: pytest.fail("expired")))


def completion(data):
    message = SimpleNamespace(content=json.dumps(data))
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def test_limits_and_classification_coverage():
    blocks = [dict(path=f"{i}.txt",block_id=str(i),content="x"*800) for i in range(2)]
    index = material_index.MaterialIndex("/tmp", [], blocks)
    with patch.object(material_index, "MATERIAL_CLASSIFICATION_MAX_CHUNKS", 1), patch.object(
            material_index,"MATERIAL_CLASSIFICATION_CHUNK_SIZE",500), patch.object(
            material_index,"create_chat_completion") as send:
        with pytest.raises(client.ModelRequestError,match="AI_CLASSIFICATION_LIMIT"):
            index.classify_with_ai()
        send.assert_not_called()
    for ids in ([0], [0,1,1], [False,1], [0,2]):
        output = {"blocks":[{"id":i,"categories":["other"],"concrete":False} for i in ids]}
        with patch.object(material_index,"create_chat_completion",return_value=completion(output)):
            with pytest.raises(client.ModelRequestError, match="AI_INVALID_OUTPUT"):
                index.classify_with_ai()


def test_lazy_failure_is_not_replayed_by_other_items():
    index = material_index.MaterialIndex("/tmp", [], [])
    index._pending_paths = ["a.txt"]
    index._classify_ai = True
    blocks = [dict(path="a.txt", block_id="b", content="some text")]

    def expand(_):
        with pytest.raises(client.ModelRequestError, match="AIOS_UNAVAILABLE"):
            index.expand()

    with patch.object(material_index,"parse_material_directory",return_value=([], blocks)), patch.object(
            material_index,"create_chat_completion",side_effect=client.ModelRequestError()) as send:
        with ThreadPoolExecutor(2) as workers:
            list(workers.map(expand,range(2)))
        send.assert_called_once()


def test_extraction_rejects_missing_and_foreign_sources_but_accepts_explicit_absence():
    docs = [dict(file_name="a.txt", path="a.txt", content="task name sample")]
    item = {"required_fields":["name"]}
    valid = dict(found=True, source="a.txt", value="sample", evidence="name sample")
    for data in ({}, {"name":dict(valid, source="b.txt")}, {"name":dict(valid, evidence="foreign")}):
        with patch.object(ai_extractor,"create_chat_completion",return_value=completion(data)):
            with pytest.raises(client.ModelRequestError, match="AI_INVALID_OUTPUT"):
                ai_extractor.extract_fields(item,docs)
    for value in (valid, {"found":False}):
        with patch.object(ai_extractor,"create_chat_completion",return_value=completion({"name":value})):
            assert ai_extractor.extract_fields(item,docs)["name"]["found"] is value["found"]


@pytest.mark.parametrize("score", [-1, 31, True, "10", None])
def test_scores_are_rejected_before_normalization(score):
    raw = dict(reason="ok",missing_fields=[],suggestions=[],
               score_detail=dict(compliance=score, evidence_quality=15, defect_risk=15))
    with pytest.raises(ValueError):
        ai_decision._validate_decision(raw)


def test_prefill_needs_deployment_approval_and_closed_vocabulary():
    candidates = [{"value":"一级", "evidence":"private"}, {"value":"三级","source_file":"private"}]
    with patch.object(handover_profile,"AIOS_HANDOVER_ENABLED",False), patch.object(
            handover_profile,"create_chat_completion") as send:
        assert handover_profile._resolve_with_internal_ai(candidates,"system_level") is None
        send.assert_not_called()
    with patch.object(handover_profile,"AIOS_HANDOVER_ENABLED",True), patch.object(
            client,"_client_key","a"*64), patch.object(handover_profile,"create_chat_completion") as send:
        for field, data in [("signature_name", candidates), ("system_level",[{"value":"secret"}])]:
            assert handover_profile._resolve_with_internal_ai(data,field) is None
        send.assert_not_called()
        for index in (True,3,-1,None,1):
            send.return_value = completion({"index":index})
            chosen = handover_profile._resolve_with_internal_ai(candidates,"system_level")
            assert chosen is (candidates[1] if type(index) is int and index == 1 else None)
            assert send.call_args.kwargs["purpose"] == "handover_prefill"
            assert "private" not in str(send.call_args)


def test_scoring_reference_is_bound_to_its_own_document():
    body = "--- a.txt ---\nfirst\n\n--- b.txt ---\nsecond"
    assert ai_decision._has_reference("a.txt", "first", body)
    assert not ai_decision._has_reference("b.txt", "first", body)
    assert not ai_decision._has_reference("a", "first", body)
    assert not ai_decision._has_reference("a.txt", "---", body)
    assert not ai_decision._has_reference("a.txt", "-10", "--- a.txt ---\n10")
    assert ai_decision._has_reference("a.txt", "first", "--- a.txt ---\nfi\nrst")
    embedded = ai_decision.scoring_evidence([
        {"file_name": "a.txt", "content": "--- b.txt ---\r\nfirst"},
        {"file_name": "b.txt", "content": "second"},
    ])
    assert ai_decision._has_reference("a.txt", "first", embedded)
    assert not ai_decision._has_reference("b.txt", "first", embedded)
    assert "syntheticSecret" not in str(ai_decision._scrub_payload({"evidence":"password=syntheticSecret"}))
