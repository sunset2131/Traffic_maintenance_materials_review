import asyncio
import json
import time
from contextlib import contextmanager
from threading import BoundedSemaphore, Lock

from fastapi import APIRouter, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from services.runtime_settings.boundary import settings_client
from services.runtime_settings.catalog import GROUPS, SettingsError


router = APIRouter(prefix="/settings", tags=["运行设置"])
_probe_slots = BoundedSemaphore(4)
_probe_rate_lock = Lock()
_probe_clients = {}


def _response(payload, status=200):
    return JSONResponse(payload, status_code=status, headers={"Cache-Control": "no-store"})


def _failure(error):
    return _response({"detail": {
        "code": {403: "settings_forbidden", 409: "settings_conflict", 429: "settings_busy"}.get(
            error.status, "settings_error"
        ),
        "message": str(error),
        "fields": error.fields,
    }}, error.status)


def _runtime(request):
    state = getattr(request.app.state, "runtime_settings", None)
    if state is None:
        raise SettingsError("运行设置服务暂不可用。", status=503)
    return state


async def _payload(request):
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > 65536:
            raise SettingsError("设置请求超出大小限制。", status=413)
        content.extend(chunk)
    try:
        data = json.loads(content)
    except (ValueError, UnicodeError):
        raise SettingsError("无效的设置请求。") from None
    if not isinstance(data, dict):
        raise SettingsError("设置请求须为 JSON 对象。")
    return data


@router.get("")
def get_settings(request: Request):
    try:
        settings_client(request)
        return _response(_runtime(request).view())
    except SettingsError as error:
        return _failure(error)


@router.patch("/groups/{group}")
async def save_settings(group: str, request: Request):
    try:
        client = settings_client(request, write=True)
        payload = await _payload(request)
        result = await run_in_threadpool(_runtime(request).save, group, payload, client)
        return _response(result)
    except SettingsError as error:
        return _failure(error)


@router.post("/reload-env")
def reload_settings(request: Request):
    try:
        client = settings_client(request, write=True)
        runtime = _runtime(request)
        runtime.refresh(force=True, client=client)
        return _response(runtime.view())
    except SettingsError as error:
        return _failure(error)


@router.get("/history")
def settings_history(request: Request, group: str = "", limit: int = Query(30, ge=1, le=100),
                     offset: int = Query(0, ge=0, le=1000000)):
    try:
        settings_client(request)
        if group and group not in GROUPS:
            raise SettingsError("设置分组不存在。", status=404)
        return _response(jsonable_encoder(_runtime(request).history(group, limit, offset)))
    except SettingsError as error:
        return _failure(error)


@contextmanager
def _probe_slot(client):
    with _probe_rate_lock:
        now = time.monotonic()
        for address, until in tuple(_probe_clients.items()):
            if until <= now:
                _probe_clients.pop(address, None)
        if client in _probe_clients or not _probe_slots.acquire(blocking=False):
            raise SettingsError("测试正在进行，请稍后重试。", status=429)
        _probe_clients[client] = now + 2
    try:
        yield
    finally:
        _probe_slots.release()


async def _run_document_probe(group, payload, client, runtime, request):
    from services.document_service_client import probe_document_service_async

    async def wait_for_disconnect():
        while (await request.receive())["type"] != "http.disconnect":
            pass

    with _probe_slot(client):
        if group != "document_tools" or payload["probe"] != "document_service":
            raise SettingsError("设置测试类型无效。")
        values = await run_in_threadpool(runtime.document_probe_values, payload)
        probe = asyncio.create_task(probe_document_service_async(values))
        disconnect = asyncio.create_task(wait_for_disconnect())
        try:
            done, _ = await asyncio.wait((probe, disconnect), return_when=asyncio.FIRST_COMPLETED)
            if probe in done:
                return _response(probe.result())
            return Response(status_code=204)
        finally:
            probe.cancel()
            disconnect.cancel()
            await asyncio.gather(probe, disconnect, return_exceptions=True)


def _run_probe(group, payload, client, runtime):
    with _probe_slot(client):
        if group == "review_ai" and payload != {"mode": "saved"}:
            raise SettingsError("仅支持固定的 AIOS 试调。")
        values = runtime.probe_values(group, payload.get("mode", "saved"), payload.get("changes"))
        recipient = payload.get("recipient")
        if recipient is not None and (not isinstance(recipient, str) or len(recipient) > 320):
            raise SettingsError("测试收件地址无效。")
        if group == "deployment":
            from services.runtime_settings.deployment import _validate_database

            _validate_database(values["DATABASE_URL"])
            return {"status": "ok", "message": "数据库连接和结构验证通过。"}
        from services.runtime_settings.probes import probe

        return probe(group, values, recipient)


@router.post("/groups/{group}/test")
async def test_settings(group: str, request: Request):
    try:
        client = settings_client(request, write=True)
        payload = await _payload(request)
        runtime = _runtime(request)
        if group == "document_tools" and "probe" not in payload:
            raise SettingsError("请选择文档解析服务连接测试。")
        if "probe" in payload:
            return await _run_document_probe(group, payload, client, runtime, request)
        result = await run_in_threadpool(_run_probe, group, payload, client, runtime)
        return _response(result)
    except SettingsError as error:
        return _failure(error)
