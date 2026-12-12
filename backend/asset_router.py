"""Read-only asset search and index status."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.routing import APIRoute
from sqlalchemy.exc import OperationalError, TimeoutError as DatabaseTimeout

from config import ASSET_QA_ENABLED
from db.models import System
from services.asset_common import fail
from services.asset_index import index_states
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


router = APIRouter(tags=["资产检索"], route_class=AssetRoute)
SessionLocal = None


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
