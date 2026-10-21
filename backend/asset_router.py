"""Read-only assets and asynchronous grounded questions; no frontend coupling."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Query, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError, TimeoutError as DatabaseTimeout
from sqlalchemy.orm import load_only

from config import ASSET_QA_ENABLED
from db.models import AssetConversation, AssetQuestion, System
from services.asset_common import decode, fail
from services.asset_index import index_states
from services.asset_qa_service import ACTIVE, authenticate, authorize_question, begin_asset_write, checked_result, conversation_resource, create_conversation, delete_conversation, question_resource, submit_question
from services.asset_search import search_assets

class AssetRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def bounded_storage(request):
            try:
                return await handler(request)
            except (OperationalError, DatabaseTimeout) as exc:
                raise HTTPException(503, detail={"code": "ASSET_STORAGE_BUSY", "message": "资产查询存储暂时繁忙或不可用，请稍后重试。"}, headers={"Retry-After": "3"}) from exc

        return bounded_storage


router = APIRouter(tags=["资产检索与有据问答"], route_class=AssetRoute)
SessionLocal = None


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    system_id: int | None = Field(None, ge=1)
    review_domain: Literal["all", "B", "M", "S", "S-OS"] = "all"
    run_ids: list[int] | None = Field(None, min_length=1, max_length=4)

    @model_validator(mode="after")
    def valid_history(self):
        if self.run_ids and (not self.system_id or any(value <= 0 for value in self.run_ids)):
            raise ValueError("历史查询必须指定系统及有效轮次 ID。")
        return self


class QuestionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_request_id: str = Field(min_length=1, max_length=128)
    question: str = Field("", max_length=2000)
    scope: Scope | None = None
    reply_to_question_id: str | None = Field(None, max_length=64)
    candidate_id: str | None = Field(None, max_length=128)

    @model_validator(mode="after")
    def valid_confirmation(self):
        if bool(self.reply_to_question_id) != bool(self.candidate_id):
            raise ValueError("确认候选时必须同时提供原问题 ID 和候选 ID。")
        return self


def factory():
    if not ASSET_QA_ENABLED:
        fail("ASSET_QA_DISABLED", "资产检索功能未启用。", 503)
    if SessionLocal is None:
        fail("ASSET_QA_NOT_READY", "资产检索服务尚未就绪。", 503)
    if SessionLocal.kw["bind"].dialect.name != "postgresql":
        fail("ASSET_QA_POSTGRESQL_REQUIRED", "资产检索功能需要 PostgreSQL。", 503)
    return SessionLocal


@router.get("/asset-search")
def asset_search(query: str = Query("", max_length=255), system_id: int | None = Query(None, ge=1), review_domain: Literal["all", "B", "M", "S", "S-OS"] = "all", run_id: int | None = Query(None, ge=1), kind: Literal["host", "middleware", "database", "disk", "interface", "container", "asset", "owner", "user", "system"] | None = None, offset: int = Query(0, ge=0, le=100000), limit: int = Query(50, ge=1, le=200)):
    with factory()() as db:
        return search_assets(db, query, {"system_id": system_id, "review_domain": review_domain, "run_ids": [run_id] if run_id else None}, kind, offset, limit)


@router.get("/systems/{system_id}/asset-index")
def asset_index_state(system_id: int):
    with factory()() as db:
        if db.get(System, system_id) is None:
            fail("SYSTEM_NOT_FOUND", "系统不存在。", 404)
        return {"system_id": system_id, "indexes": index_states(db, system_id)}


@router.post("/asset-qa/conversations", status_code=201)
def new_conversation(body: Scope):
    with factory()() as db:
        return create_conversation(db, body.model_dump(exclude_none=True))


@router.get("/asset-qa/conversations")
def shared_conversations(offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
    with factory()() as db:
        rows = list(db.scalars(select(AssetConversation).options(load_only(AssetConversation.id, AssetConversation.title, AssetConversation.created_at, AssetConversation.updated_at)).order_by(AssetConversation.updated_at.desc(), AssetConversation.id.desc()).offset(offset).limit(limit)))
        identifiers = [row.id for row in rows]
        counts = dict(db.execute(select(AssetQuestion.conversation_id, func.count()).where(AssetQuestion.conversation_id.in_(identifiers)).group_by(AssetQuestion.conversation_id)).all())
        active = dict(db.execute(select(AssetQuestion.conversation_id, AssetQuestion.id).where(AssetQuestion.conversation_id.in_(identifiers), AssetQuestion.status.in_(ACTIVE))).all())
        total = db.scalar(select(func.count()).select_from(AssetConversation)) or 0
        return {"items": [{**conversation_resource(row), "question_count": counts.get(row.id, 0), "active_question_id": active.get(row.id)} for row in rows], "total": total, "offset": offset, "limit": limit}


@router.delete("/asset-qa/conversations/{conversation_id}", status_code=204)
def remove_conversation(conversation_id: str):
    with factory()() as db:
        delete_conversation(db, conversation_id)
    return Response(status_code=204)


@router.post("/asset-qa/conversations/{conversation_id}/questions", status_code=202)
def new_question(conversation_id: str, body: QuestionInput, token: str = Header("", alias="X-Asset-Conversation-Token")):
    with factory()() as db:
        return submit_question(db, conversation_id, token, body.model_dump(exclude_none=True))


@router.get("/asset-qa/questions/{question_id}")
def get_question(question_id: str, token: str = Header("", alias="X-Asset-Conversation-Token")):
    with factory()() as db:
        question = authorize_question(db, question_id, token)
        result = checked_result(db, question)
        result = dict(result)
        result["tables"] = [{**table, "rows": table.get("rows", [])[:50], "has_more": len(table.get("rows", [])) > 50} for table in result.get("tables", [])]
        result["ambiguities"] = result.get("ambiguities", [])[:20]
        return question_resource(question, result or None)


@router.delete("/asset-qa/questions/{question_id}")
def cancel_question(question_id: str, token: str = Header("", alias="X-Asset-Conversation-Token")):
    with factory()() as db:
        begin_asset_write(db)
        question = authorize_question(db, question_id, token)
        if question.status in ACTIVE:
            question.status, question.execution_token, question.finished_at = "cancelled", None, datetime.utcnow()
            conversation = db.get(AssetConversation, question.conversation_id)
            conversation.updated_at = question.finished_at
            db.commit()
        return question_resource(question)


@router.get("/asset-qa/conversations/{conversation_id}")
def conversation_history(conversation_id: str, token: str = Header("", alias="X-Asset-Conversation-Token"), offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), metadata_only: bool = False):
    with factory()() as db:
        conversation = authenticate(db, conversation_id, token)
        query = select(AssetQuestion).where(AssetQuestion.conversation_id == conversation_id).order_by(AssetQuestion.created_at.desc(), AssetQuestion.id).offset(offset).limit(limit)
        if metadata_only:
            query = query.options(load_only(AssetQuestion.id, AssetQuestion.conversation_id, AssetQuestion.request_json, AssetQuestion.status, AssetQuestion.error_code, AssetQuestion.created_at, AssetQuestion.started_at, AssetQuestion.finished_at))
        rows = db.scalars(query)
        total = db.scalar(select(func.count()).select_from(AssetQuestion).where(AssetQuestion.conversation_id == conversation_id)) or 0
        return {**conversation_resource(conversation), "scope": decode(conversation.scope_json, {}), "questions": [question_resource(row, include_progress=not metadata_only) for row in rows], "total": total, "offset": offset, "limit": limit}


@router.get("/asset-qa/questions/{question_id}/tables/{table_id}/rows")
def table_rows(question_id: str, table_id: str, token: str = Header("", alias="X-Asset-Conversation-Token"), offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    with factory()() as db:
        result = checked_result(db, authorize_question(db, question_id, token))
        table = next((item for item in result.get("tables", []) if item["id"] == table_id), None)
        if table is None:
            fail("ASSET_TABLE_NOT_FOUND", "结果表格不存在。", 404)
        return {**table, "rows": table["rows"][offset:offset + limit], "offset": offset, "limit": limit}


@router.get("/asset-qa/questions/{question_id}/candidates")
def question_candidates(question_id: str, token: str = Header("", alias="X-Asset-Conversation-Token"), offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
    with factory()() as db:
        result = checked_result(db, authorize_question(db, question_id, token))
        items = result.get("ambiguities", [])
        return {"items": items[offset:offset + limit], "total": len(items), "offset": offset, "limit": limit}


@router.get("/asset-qa/questions/{question_id}/sources/{source_id}")
def question_source(question_id: str, source_id: str, token: str = Header("", alias="X-Asset-Conversation-Token")):
    with factory()() as db:
        result = checked_result(db, authorize_question(db, question_id, token))
        source = next((item for item in result.get("sources", []) if item["id"] == source_id), None)
        if source is None:
            fail("ASSET_SOURCE_NOT_FOUND", "引用不存在。", 404)
        return {**source, "source_state": result.get("source_state", "unknown")}
