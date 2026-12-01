import json
import time
from threading import BoundedSemaphore, Lock
from urllib.parse import urlsplit

from fastapi import APIRouter, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from services.runtime_settings.boundary import request_authority, settings_client
from services.runtime_settings.catalog import FIELDS, GROUPS, SettingsError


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


def _check_secret_transport(request, client, payload):
    changes = payload.get("changes")
    if not isinstance(changes, dict) or not any(
        key in FIELDS and FIELDS[key].secret and isinstance(change, dict) and change.get("action") == "set"
        for key, change in changes.items()
    ):
        return
    if urlsplit(request_authority(request)).scheme != "https" and client not in {"127.0.0.1", "::1"}:
        raise SettingsError("请通过内网 HTTPS 页面修改或测试凭证。", status=403)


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
        _check_secret_transport(request, client, payload)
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


def _run_probe(group, payload, client, runtime):
    with _probe_rate_lock:
        now = time.monotonic()
        for address, until in tuple(_probe_clients.items()):
            if until <= now:
                _probe_clients.pop(address, None)
        if client in _probe_clients or not _probe_slots.acquire(blocking=False):
            raise SettingsError("测试正在进行，请稍后重试。", status=429)
        _probe_clients[client] = now + 2
    try:
        values = runtime.probe_values(group, payload.get("mode", "saved"), payload.get("changes"))
        recipient = payload.get("recipient")
        if recipient is not None and (not isinstance(recipient, str) or len(recipient) > 320):
            raise SettingsError("测试收件地址无效。")
        if group == "document_tools":
            from services.runtime_settings.document_tools import document_tools_probe

            return document_tools_probe(values)
        if group == "deployment":
            from services.runtime_settings.deployment import _validate_database

            _validate_database(values["DATABASE_URL"])
            return {"status": "ok", "message": "数据库连接和结构验证通过。"}
        from services.runtime_settings.probes import probe

        return probe(group, values, recipient)
    finally:
        _probe_slots.release()


@router.post("/groups/{group}/test")
async def test_settings(group: str, request: Request):
    try:
        client = settings_client(request, write=True)
        payload = await _payload(request)
        _check_secret_transport(request, client, payload)
        result = await run_in_threadpool(_run_probe, group, payload, client, _runtime(request))
        return _response(result)
    except SettingsError as error:
        return _failure(error)
