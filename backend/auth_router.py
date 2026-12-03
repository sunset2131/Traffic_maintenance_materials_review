import ipaddress
import json
import os
import re
from hmac import compare_digest
from threading import BoundedSemaphore, Lock
from time import monotonic
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from sqlalchemy.exc import SQLAlchemyError
from starlette._utils import get_route_path
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from services import authentication as auth
from services.runtime_settings.boundary import request_authority, request_client_address


router = APIRouter(prefix="/auth", tags=["登录认证"])
COOKIE = "review_session"
_AUTH_PATHS = {("POST", "/api/auth/login"), ("GET", "/api/auth/session"), ("POST", "/api/auth/logout")}
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_LEDGER_TABLES = r"/api/asset-ledger/systems/[^/]+/domains/[^/]+/tables"
_LEDGER_RECORDS = _LEDGER_TABLES + r"/[^/]+/records"
_SERVICE_ROUTES = {
    "GET": re.compile(rf"/api/asset-ledger/(?:table-catalog|history|sync-status/[^/]+/[^/]+)|{_LEDGER_TABLES}|{_LEDGER_RECORDS}"),
    "POST": re.compile(rf"{_LEDGER_RECORDS}(?:/[^/]+/inactivate)?"),
    "PATCH": re.compile(rf"{_LEDGER_RECORDS}/[^/]+"),
}
_password_slots = BoundedSemaphore(2)
_attempt_lock = Lock()
_attempts = {}


def _failure(error):
    headers = {"Cache-Control": "no-store"}
    if error.status == 429:
        headers["Retry-After"] = "60"
    return JSONResponse({"detail": {"code": error.code, "message": str(error)}}, status_code=error.status, headers=headers)


def _unavailable():
    return _failure(auth.AuthError(503, "AUTH_UNAVAILABLE", "登录服务暂不可用，请稍后重试。"))


def _loopback(address):
    try:
        parsed = ipaddress.ip_address(address)
        return (getattr(parsed, "ipv4_mapped", None) or parsed).is_loopback
    except ValueError:
        return False


def _request_context(request):
    authority = request_authority(request)
    try:
        url = urlsplit(authority)
        host = url.hostname or ""
        url.port
    except ValueError:
        return False, False, ""
    if url.username or url.password or url.path or url.query or url.fragment or not host:
        return False, False, ""
    local = _loopback(request_client_address(request)) and (host == "localhost" or _loopback(host))
    return local, url.scheme == "https", authority


def _allow_origin(request, authority):
    return request.headers.get("origin") == authority and bool(authority)


class AuthenticationMiddleware:
    def __init__(self, app, session_factory):
        self.app = app
        self.session_factory = session_factory

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = get_route_path(scope), scope["method"]
        if (path != "/api" and not path.startswith("/api/")) or (path == "/api/health" and method == "GET"):
            return await self.app(scope, receive, send)
        request = Request(scope)
        try:
            self._check_transport(request)
            if request.headers.get("authorization"):
                self._check_service(request, path)
            else:
                token = request.cookies.get(COOKIE)
                session = await run_in_threadpool(auth.read_session, self.session_factory, token) if token else None
                if (method, path) not in _AUTH_PATHS:
                    if session is None:
                        raise auth.login_required()
                    if session.limited and (method, path) != ("POST", "/api/auth/password"):
                        raise auth.AuthError(403, "AUTH_PASSWORD_CHANGE_REQUIRED", "请先修改初始或临时密码。")
                request.state.auth_session = session
        except auth.AuthError as error:
            return await _failure(error)(scope, receive, send)
        except SQLAlchemyError:
            return await _unavailable()(scope, receive, send)

        async def no_cache(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        return await self.app(scope, receive, no_cache)

    def _check_transport(self, request):
        local, secure, authority = _request_context(request)
        service = bool(request.headers.get("authorization"))
        if not secure and (not local or service):
            raise auth.AuthError(403, "AUTH_HTTPS_REQUIRED", "请使用 HTTPS 访问平台或从服务器本机登录。")
        needs_origin = request.method not in _SAFE_METHODS and (not service or "origin" in request.headers)
        if not authority or (needs_origin and not _allow_origin(request, authority)):
            raise auth.AuthError(403, "AUTH_ORIGIN_FORBIDDEN", "请从平台当前地址发起请求。")

    def _check_service(self, request, path):
        scheme, _, token = request.headers["authorization"].partition(" ")
        configured = os.environ.get("AUTH_ASSET_LEDGER_TOKEN", "")
        if scheme.lower() != "bearer" or len(configured) < 32 or not compare_digest(token.encode(), configured.encode()):
            raise auth.login_required()
        pattern = _SERVICE_ROUTES.get(request.method)
        if pattern is None or not pattern.fullmatch(path):
            raise auth.AuthError(403, "AUTH_SERVICE_SCOPE", "台账凭证无权访问该接口。")


def _state(session=None):
    if session is None:
        return {"state": "anonymous"}
    return {"state": session.state, "username": auth.ADMIN}


def _result(request, issued=None, *, clear=False):
    response = JSONResponse(_state(issued[0] if issued else None), headers={"Cache-Control": "no-store"})
    _, secure, _ = _request_context(request)
    if issued:
        response.set_cookie(COOKIE, issued[1], max_age=issued[2], httponly=True, secure=secure, samesite="strict")
    elif clear:
        response.delete_cookie(COOKIE, httponly=True, secure=secure, samesite="strict")
    return response


async def _payload(request, required, optional=()):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise auth.AuthError(415, "AUTH_INVALID_INPUT", "请求须使用 JSON。")
    content = bytearray()
    async for piece in request.stream():
        if len(content) + len(piece) > 8192:
            raise auth.AuthError(413, "AUTH_INVALID_INPUT", "请求内容过长。")
        content.extend(piece)
    try:
        values = json.loads(content)
    except (ValueError, UnicodeError, RecursionError):
        values = None
    if not isinstance(values, dict) or any(not isinstance(values.get(field), str) for field in required):
        raise auth.AuthError(422, "AUTH_INVALID_INPUT", "请填写所需字段。")
    for field in (*required, *optional):
        if field in values and (not isinstance(values[field], str) or len(values[field]) > auth.MAX_PASSWORD_LENGTH):
            raise auth.AuthError(422, "AUTH_INVALID_INPUT", "请检查输入长度。")
    return values


def _limit_attempt(address):
    now = monotonic()
    with _attempt_lock:
        for key, (started, _) in tuple(_attempts.items()):
            if now - started >= 60:
                del _attempts[key]
        started, count = _attempts.get(address, (now, 0))
        if count >= 10 or (address not in _attempts and len(_attempts) >= 1024):
            raise auth.AuthError(429, "AUTH_RATE_LIMITED", "请求过于频繁，请 1 分钟后再试。")
        _attempts[address] = (started, count + 1)


async def _password_work(function, *args, **kwargs):
    if not _password_slots.acquire(blocking=False):
        raise auth.AuthError(429, "AUTH_RATE_LIMITED", "请求过于频繁，请稍后再试。")
    try:
        return await run_in_threadpool(function, *args, **kwargs)
    finally:
        _password_slots.release()


@router.post("/login")
async def login(request: Request):
    try:
        _limit_attempt(request_client_address(request))
        values = await _payload(request, ("username", "password"))
        local, _, _ = _request_context(request)
        issued = await _password_work(
            auth.login, request.app.state.auth_session_factory, values["username"], values["password"],
            local=local, previous=request.state.auth_session,
        )
        return _result(request, issued)
    except auth.AuthError as error:
        return _failure(error)
    except SQLAlchemyError:
        return _unavailable()


@router.get("/session")
def session_status(request: Request):
    return JSONResponse(_state(request.state.auth_session), headers={"Cache-Control": "no-store"})


@router.post("/password")
async def password(request: Request):
    try:
        _limit_attempt(request_client_address(request))
        values = await _payload(request, ("new_password", "confirm_password"), ("current_password",))
        local, _, _ = _request_context(request)
        issued = await _password_work(
            auth.change_password, request.app.state.auth_session_factory, request.state.auth_session,
            values.get("current_password"), values["new_password"], values["confirm_password"], local=local,
        )
        return _result(request, issued, clear=True)
    except auth.AuthError as error:
        return _failure(error)
    except SQLAlchemyError:
        return _unavailable()


@router.post("/logout")
def logout(request: Request):
    try:
        auth.logout(request.app.state.auth_session_factory, request.state.auth_session)
    except SQLAlchemyError:
        return _unavailable()
    return _result(request, clear=True)
