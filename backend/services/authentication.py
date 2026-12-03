from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import scrypt, sha256
from hmac import compare_digest
import re
from secrets import token_bytes, token_urlsafe

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from db.auth_models import accounts, sessions


ADMIN = "admin"
INITIAL_PASSWORD = "admin"
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
RESTRICTED_TTL = 10 * 60
SESSION_TTL = 8 * 60 * 60
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
_DUMMY_HASH = "scrypt$" + "00" * 16 + "$" + "00" * 32


class AuthError(ValueError):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def login_required():
    return AuthError(401, "AUTH_REQUIRED", "请重新登录。")


def invalid_credentials():
    return AuthError(401, "AUTH_INVALID_CREDENTIALS", "账号或密码错误。")


def validate_new_password(password, confirmation):
    if password != confirmation:
        raise AuthError(422, "AUTH_PASSWORD_MISMATCH", "两次输入的新密码不一致。")
    if (not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH
            or any(0xD800 <= ord(char) <= 0xDFFF for char in password)):
        raise AuthError(422, "AUTH_PASSWORD_LENGTH", f"新密码须包含 {MIN_PASSWORD_LENGTH} 至 {MAX_PASSWORD_LENGTH} 个字符。")
    if not (re.search(r"[A-Z]", password) and re.search(r"[a-z]", password)):
        raise AuthError(422, "AUTH_PASSWORD_CASE", "新密码须包含至少一个大写和一个小写英文字母。")


def _derive(password, salt):
    return scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2, dklen=32)


def hash_password(password):
    salt = token_bytes(16)
    return f"scrypt${salt.hex()}${_derive(password, salt).hex()}"


def _matches(password, stored):
    if len(password) > MAX_PASSWORD_LENGTH or any(0xD800 <= ord(char) <= 0xDFFF for char in password):
        return False
    algorithm, salt, digest = stored.split("$", 2)
    return algorithm == "scrypt" and compare_digest(_derive(password, bytes.fromhex(salt)), bytes.fromhex(digest))


def _digest(token):
    return sha256(token.encode("ascii")).hexdigest() if token and _TOKEN_PATTERN.fullmatch(token) else None


@dataclass(frozen=True)
class Session:
    digest: str
    limited: bool

    @property
    def state(self):
        return "password_change_required" if self.limited else "authenticated"


def _issue(db, limited):
    token = token_urlsafe(32)
    now = datetime.now(UTC)
    ttl = RESTRICTED_TTL if limited else SESSION_TTL
    digest = _digest(token)
    db.execute(delete(sessions).where(sessions.c.expires_at <= now))
    db.execute(insert(sessions).values(digest=digest, username=ADMIN, expires_at=now + timedelta(seconds=ttl)))
    return Session(digest, limited), token, ttl


def _account(db):
    return db.execute(select(accounts).where(accounts.c.username == ADMIN).with_for_update()).mappings().one_or_none()


def _read_session(db, digest):
    if not digest:
        return None
    limited = db.execute(
        select(accounts.c.must_change_password).join(sessions).where(
            sessions.c.digest == digest, sessions.c.expires_at > datetime.now(UTC),
        )
    ).scalar_one_or_none()
    return Session(digest, limited) if limited is not None else None


def read_session(session_factory, token):
    digest = _digest(token)
    if not digest:
        return None
    with session_factory() as db:
        return _read_session(db, digest)


def initialize_admin(session_factory):
    statement = pg_insert(accounts).values(
        username=ADMIN, password_hash=hash_password(INITIAL_PASSWORD), must_change_password=True,
    ).on_conflict_do_nothing(index_elements=[accounts.c.username]).returning(accounts.c.username)
    with session_factory.begin() as db:
        return db.scalar(statement) is not None


def _replace_password(db, password, *, temporary):
    db.execute(update(accounts).where(accounts.c.username == ADMIN).values(
        password_hash=hash_password(password), must_change_password=temporary,
    ))
    db.execute(delete(sessions).where(sessions.c.username == ADMIN))


def reset_admin(session_factory, password, confirmation):
    validate_new_password(password, confirmation)
    with session_factory.begin() as db:
        account = _account(db)
        if account is None:
            raise AuthError(409, "AUTH_NOT_INITIALIZED", "请先初始化管理员。")
        if _matches(password, account["password_hash"]):
            raise AuthError(422, "AUTH_PASSWORD_REUSED", "临时密码须与当前密码不同。")
        _replace_password(db, password, temporary=True)


def login(session_factory, username, password, *, local, previous):
    with session_factory.begin() as db:
        account = _account(db)
        matches = _matches(password, account["password_hash"] if account and username == ADMIN else _DUMMY_HASH)
        if not account or username != ADMIN or not matches:
            raise invalid_credentials()
        limited = account["must_change_password"]
        if limited and not local:
            raise AuthError(403, "AUTH_BOOTSTRAP_LOCAL_ONLY", "请在服务器本机登录并修改初始或临时密码。")
        if previous is not None:
            db.execute(delete(sessions).where(sessions.c.digest == previous.digest))
        return _issue(db, limited)


def change_password(session_factory, session, current, password, confirmation, *, local):
    validate_new_password(password, confirmation)
    with session_factory.begin() as db:
        account = _account(db)
        verified = _read_session(db, session.digest)
        if verified is None:
            raise login_required()
        if verified.limited and not local:
            raise AuthError(403, "AUTH_BOOTSTRAP_LOCAL_ONLY", "请在服务器本机完成首次改密。")
        if not verified.limited and (current is None or not _matches(current, account["password_hash"])):
            raise AuthError(422, "AUTH_CURRENT_PASSWORD_INVALID", "当前密码错误。")
        if _matches(password, account["password_hash"]):
            raise AuthError(422, "AUTH_PASSWORD_REUSED", "新密码须与当前密码不同。")
        _replace_password(db, password, temporary=False)
        if verified.limited:
            return _issue(db, False)
    return None


def logout(session_factory, session):
    if session is not None:
        with session_factory.begin() as db:
            db.execute(delete(sessions).where(sessions.c.digest == session.digest))
