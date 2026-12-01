"""Shared conversations and atomic, bounded question transitions."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select

from config import ASSET_QA_AI_CONCURRENCY, ASSET_QA_ANSWER_TIMEOUT_SECONDS, ASSET_QA_MAX_QUEUED, ASSET_QA_QUEUE_TIMEOUT_SECONDS, setting, settings_scope
from db.models import AssetConversation, AssetFact, AssetIndex, AssetQuestion, ReviewRun, System
from services.asset_common import decode, encode, fail, scrub
from services.asset_search import select_scope

ACTIVE = ("queued", "retrieving", "generating")
RUNNING = ("retrieving", "generating")
LOCK_KEY = 713041920


def begin_asset_write(db):
    from sqlalchemy import text
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": LOCK_KEY})
    else:
        db.execute(text("BEGIN IMMEDIATE"))


def authenticate(db, conversation_id, token):
    conversation = db.get(AssetConversation, conversation_id)
    if conversation is None:
        fail("ASSET_CONVERSATION_NOT_FOUND", "共享对话不存在或已被删除。", 404)
    return conversation


def create_conversation(db, scope):
    select_scope(db, scope)
    conversation = AssetConversation(id=uuid4().hex, title="新对话", token_hash="", scope_json=encode(scope), expires_at=datetime(9999, 1, 1))
    db.add(conversation)
    db.commit()
    return {**conversation_resource(conversation), "access_token": None, "expires_at": None, "scope": scope}


def conversation_resource(conversation):
    return {"conversation_id": conversation.id, "title": conversation.title or "新对话", "created_at": conversation.created_at.isoformat() + "Z", "updated_at": conversation.updated_at.isoformat() + "Z"}


def delete_conversation(db, conversation_id):
    begin_asset_write(db)
    conversation = db.get(AssetConversation, conversation_id)
    if conversation is None:
        db.commit()
        return
    active = db.scalar(select(AssetQuestion.id).where(AssetQuestion.conversation_id == conversation_id, AssetQuestion.status.in_(ACTIVE)).limit(1))
    if active:
        from fastapi import HTTPException
        raise HTTPException(409, detail={"code": "ASSET_CONVERSATION_BUSY", "message": "对话仍有问题正在处理，请先停止后再删除。", "question_id": active})
    db.delete(conversation)
    db.commit()


@settings_scope()
def submit_question(db, conversation_id, token, payload):
    begin_asset_write(db)
    conversation = authenticate(db, conversation_id, token)
    canonical = encode(payload)
    request_hash = hashlib.sha256(canonical.encode()).hexdigest()
    existing = db.scalar(select(AssetQuestion).where(AssetQuestion.conversation_id == conversation_id, AssetQuestion.client_request_id == payload["client_request_id"]))
    if existing:
        if existing.request_hash != request_hash:
            fail("ASSET_REQUEST_ID_REUSED", "同一请求 ID 不能用于不同的问题。", 409)
        return question_resource(existing)
    expire_queue(db)
    active_id = db.scalar(select(AssetQuestion.id).where(AssetQuestion.conversation_id == conversation_id, AssetQuestion.status.in_(ACTIVE)).limit(1))
    if active_id:
        from fastapi import HTTPException
        raise HTTPException(409, detail={"code": "ASSET_CONVERSATION_BUSY", "message": "当前会话已有问题正在处理，请等待或取消。", "question_id": active_id})
    if (db.scalar(select(func.count()).select_from(AssetQuestion).where(AssetQuestion.status == "queued")) or 0) >= setting("ASSET_QA_MAX_QUEUED", ASSET_QA_MAX_QUEUED):
        from fastapi import HTTPException
        raise HTTPException(429, detail={"code": "ASSET_QA_QUEUE_FULL", "message": "问答队列已满，请稍后重试。"}, headers={"Retry-After": "3"})
    request = {"scope": decode(conversation.scope_json, {}), "question": scrub(payload.get("question", ""))}
    if payload.get("scope") is not None:
        request["scope"] = payload["scope"]
    select_scope(db, request["scope"])
    context = decode(conversation.context_json, {})
    if payload.get("reply_to_question_id"):
        previous = db.get(AssetQuestion, payload["reply_to_question_id"])
        if previous is None or previous.conversation_id != conversation_id or previous.status != "needs_clarification":
            fail("ASSET_CLARIFICATION_INVALID", "不能确认该问题的候选对象。", 409)
        previous_result = decode(previous.result_json, {})
        candidate = next((item for item in previous_result.get("ambiguities", []) if item["id"] == payload.get("candidate_id")), None)
        if candidate is None:
            fail("ASSET_CANDIDATE_INVALID", "候选对象不属于该问题。", 409)
        try:
            require_current_result(db, previous)
        except Exception as exc:
            if getattr(exc, "status_code", None) != 410:
                raise
            fail("ASSET_CANDIDATE_EXPIRED", "材料已经更新，请重新查询候选对象。", 409)
        request = decode(previous.request_json, {})
        if candidate.get("fact_id"):
            fact = db.get(AssetFact, int(candidate["fact_id"]))
            indexes = select_scope(db, request.get("scope", {}))
            if fact is None or fact.index_id not in {index.id for index in indexes} or fact.index_id != candidate.get("index_id"):
                fail("ASSET_CANDIDATE_EXPIRED", "材料已经更新，请重新查询候选对象。", 409)
            request["fact_id"] = candidate["fact_id"]
        elif db.get(System, candidate.get("system_id")) is None:
            fail("ASSET_CANDIDATE_EXPIRED", "候选系统已删除。", 409)
        request["scope"]["system_id"] = candidate["system_id"]
        if candidate.get("review_domain"):
            request["scope"]["review_domain"] = candidate["review_domain"]
    elif not request["question"].strip():
        fail("ASSET_QUESTION_EMPTY", "请输入需要查询的问题。")
    if "scope" in payload and payload["scope"] is not None:
        context = {}
        conversation.scope_json = encode(request["scope"])
    request["context"] = context
    question = AssetQuestion(id=uuid4().hex, conversation_id=conversation_id, client_request_id=payload["client_request_id"], request_hash=request_hash, request_json=encode(request))
    if not db.scalar(select(AssetQuestion.id).where(AssetQuestion.conversation_id == conversation_id).limit(1)):
        conversation.title = request["question"].strip()[:40] or "新对话"
    db.add(question)
    conversation.updated_at = datetime.utcnow()
    db.commit()
    return question_resource(question)


def authorize_question(db, question_id, token):
    question = db.get(AssetQuestion, question_id)
    if question is None:
        fail("ASSET_QUESTION_NOT_FOUND", "问题不存在或已被删除。", 404)
    authenticate(db, question.conversation_id, token)
    return question


def require_current_result(db, question):
    result = decode(question.result_json, {})
    sources = result.get("sources", [])
    run_ids = {identifier for source in sources for identifier in (source.get("source_run_id"), source.get("review_run_id")) if identifier}
    existing = set(db.scalars(select(ReviewRun.id).where(ReviewRun.id.in_(run_ids))))
    index_ids = {entry.get("index_id") for entry in result.get("scope", {}).get("source_runs", [])} - {None}
    available_indexes = set(db.scalars(select(AssetIndex.id).where(AssetIndex.id.in_(index_ids))))
    if existing != run_ids or index_ids != available_indexes:
        fail("ASSET_SOURCE_EXPIRED", "回答引用的材料已删除或重建，请重新查询。", 410)
    fact_ids = {int(source["fact_id"]) for source in sources if str(source.get("fact_id", "")).isdigit()}
    versions = dict(db.execute(select(AssetFact.id, AssetIndex.version).join(AssetIndex, AssetIndex.id == AssetFact.index_id).where(AssetFact.id.in_(fact_ids))).all())
    for source in sources:
        if source.get("index_version") is not None and str(source.get("fact_id", "")).isdigit() and versions.get(int(source["fact_id"])) != source["index_version"]:
            fail("ASSET_SOURCE_EXPIRED", "台账索引已重建，请重新查询。", 410)
    if fact_ids != set(versions):
        fail("ASSET_SOURCE_EXPIRED", "台账来源已删除或重建，请重新查询。", 410)
    candidate_indexes = {entry.get("index_id") for entry in result.get("ambiguities", []) if entry.get("index_id")}
    if candidate_indexes != set(db.scalars(select(AssetIndex.id).where(AssetIndex.id.in_(candidate_indexes)))):
        fail("ASSET_SOURCE_EXPIRED", "候选材料已删除，请重新查询。", 410)
    systems = {entry.get("system_id") for entry in sources + result.get("ambiguities", []) if entry.get("system_id")}
    if systems != set(db.scalars(select(System.id).where(System.id.in_(systems)))):
        fail("ASSET_SOURCE_EXPIRED", "来源系统已删除，请重新查询。", 410)
    block_ids = {int(source["block_id"]) for source in sources if str(source.get("block_id", "")).isdigit()}
    if block_ids:
        from db.models import AssetDocumentBlock
        if block_ids != set(db.scalars(select(AssetDocumentBlock.id).where(AssetDocumentBlock.id.in_(block_ids)))):
            fail("ASSET_SOURCE_EXPIRED", "文档来源已删除或重建，请重新查询。", 410)
    if index_ids and not result.get("scope", {}).get("run_ids"):
        from services.asset_index import visible_indexes
        scope = result.get("scope", {})
        current = {index.id for index in visible_indexes(db, scope.get("system_id"), scope.get("review_domain"))}
        if index_ids != current:
            result.setdefault("warnings", []).append({"code": "NEWER_MATERIAL_AVAILABLE", "message": "已有更新材料；本回答保留生成时的固定来源，请重新查询最新信息。"})
    return result


def checked_result(db, question):
    from fastapi import HTTPException
    result = decode(question.result_json, {})
    if not result:
        return result
    try:
        result = require_current_result(db, question)
        sources = result.get("sources", [])
        unknown = not sources or any(source.get("fact_id") and source.get("index_version") is None for source in sources)
        newer = any(warning.get("code") == "NEWER_MATERIAL_AVAILABLE" for warning in result.get("warnings", []))
        result["source_state"] = "changed" if newer else "unknown" if unknown else "available"
    except HTTPException as exc:
        if exc.status_code != 410:
            raise
        sources = result.get("sources", [])
        runs = {value for source in sources for value in (source.get("source_run_id"), source.get("review_run_id")) if value}
        systems = {source["system_id"] for source in sources if source.get("system_id")}
        deleted = runs != set(db.scalars(select(ReviewRun.id).where(ReviewRun.id.in_(runs)))) or systems != set(db.scalars(select(System.id).where(System.id.in_(systems))))
        result["source_state"] = "deleted" if deleted else "changed"
    if result["source_state"] != "available":
        messages = {"changed": "来源材料或索引已有变化；以下保留当时的回答快照，请重新提问获取最新信息。", "deleted": "来源系统或材料已删除；以下仅为保留的历史回答快照。", "unknown": "旧回答缺少完整来源版本，无法确认其与当前材料一致。"}
        result.setdefault("warnings", []).append({"code": "HISTORICAL_SOURCE_" + result["source_state"].upper(), "message": messages[result["source_state"]]})
    return result


def question_resource(question, result=None, include_progress=True):
    from services.asset_progress import progress_resource
    return {"question_id": question.id, "conversation_id": question.conversation_id, "question": decode(question.request_json, {}).get("question", ""), "status": question.status, "error_code": question.error_code, "result": result, "progress": progress_resource(question) if include_progress else None, "created_at": question.created_at.isoformat() + "Z", "started_at": question.started_at.isoformat() + "Z" if question.started_at else None, "finished_at": question.finished_at.isoformat() + "Z" if question.finished_at else None, "poll_after_ms": 1000 if question.status in ACTIVE else None}


def expire_queue(db):
    now = datetime.utcnow()
    timeout = setting("ASSET_QA_QUEUE_TIMEOUT_SECONDS", ASSET_QA_QUEUE_TIMEOUT_SECONDS)
    for question in db.scalars(select(AssetQuestion).where(AssetQuestion.status == "queued", AssetQuestion.created_at < now - timedelta(seconds=timeout))):
        question.status, question.error_code, question.finished_at = "failed", "ASSET_QA_QUEUE_TIMEOUT", now


def question_concurrency():
    return setting("ASSET_QA_AI_CONCURRENCY", ASSET_QA_AI_CONCURRENCY)


@settings_scope()
def claim_question(factory):
    with factory() as db:
        begin_asset_write(db)
        expire_queue(db)
        running = db.scalar(select(func.count()).select_from(AssetQuestion).where(AssetQuestion.status.in_(RUNNING))) or 0
        if running >= question_concurrency():
            db.commit()
            return None
        question = db.scalar(select(AssetQuestion).where(AssetQuestion.status == "queued").order_by(AssetQuestion.created_at, AssetQuestion.id).limit(1))
        if question is None:
            db.commit()
            return None
        question.status = "retrieving"
        question.execution_token = uuid4().hex
        question.started_at = question.heartbeat_at = datetime.utcnow()
        db.commit()
        return question.id, question.execution_token, decode(question.request_json, {})


def finish_question(factory, question_id, execution_token, result, context, status, error_code=None):
    with factory() as db:
        begin_asset_write(db)
        question = db.get(AssetQuestion, question_id)
        if question is None or question.execution_token != execution_token or question.status not in RUNNING:
            return
        conversation = db.get(AssetConversation, question.conversation_id)
        if conversation is None:
            question.status, question.error_code = "failed", "ASSET_CONVERSATION_NOT_FOUND"
        else:
            source_run_ids = {identifier for source in result.get("sources", []) for identifier in (source.get("source_run_id"), source.get("review_run_id")) if identifier}
            if source_run_ids != set(db.scalars(select(ReviewRun.id).where(ReviewRun.id.in_(source_run_ids)))):
                result, context, status, error_code = {"answer": "来源材料已删除，请重新查询。", "tables": [], "sources": []}, {}, "failed", "ASSET_SOURCE_EXPIRED"
            question.status, question.error_code = status, error_code
            events = decode(question.result_json, {}).get("processing_events", [])
            question.result_json = encode(scrub({**result, "processing_events": events}))
            conversation.context_json = encode(scrub(context))
            conversation.updated_at = datetime.utcnow()
        question.finished_at = datetime.utcnow()
        question.execution_token = None
        db.commit()


def recover_questions(factory):
    with factory() as db:
        begin_asset_write(db)
        for question in db.scalars(select(AssetQuestion).where(AssetQuestion.status.in_(RUNNING))):
            question.status, question.error_code, question.finished_at = "failed", "ASSET_QA_INTERRUPTED", datetime.utcnow()
            question.execution_token = None
        expire_queue(db)
        db.commit()


def cleanup_history(factory):
    return None


@settings_scope()
def maintain_questions(factory, *, expired_tokens=None):
    with factory() as db:
        begin_asset_write(db)
        expire_queue(db)
        if expired_tokens is None:
            timeout = setting("ASSET_QA_ANSWER_TIMEOUT_SECONDS", ASSET_QA_ANSWER_TIMEOUT_SECONDS)
            expired = AssetQuestion.started_at < datetime.utcnow() - timedelta(seconds=timeout)
        else:
            expired = AssetQuestion.execution_token.in_(expired_tokens)
        if expired_tokens is None or expired_tokens:
            for question in db.scalars(select(AssetQuestion).where(AssetQuestion.status.in_(RUNNING), expired)):
                question.status, question.error_code = "failed", "ASSET_QA_TIMEOUT"
                question.execution_token, question.finished_at = None, datetime.utcnow()
        db.commit()
