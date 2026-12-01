import base64
import binascii
import os

import sqlalchemy as sa
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.dialects.postgresql import insert

from db.runtime_settings_models import changes, groups

from .catalog import SettingsError


def encrypt_value(name, value, key):
    nonce = os.urandom(12)
    cipher = _cipher(key)
    encrypted = cipher.encrypt(nonce, value.encode(), name.encode())
    return "v1:" + base64.urlsafe_b64encode(nonce + encrypted).decode()


def decrypt_value(name, value, key):
    try:
        version, encoded = value.split(":", 1)
        if version != "v1":
            raise ValueError
        raw = base64.urlsafe_b64decode(encoded)
        return _cipher(key).decrypt(raw[:12], raw[12:], name.encode()).decode()
    except SettingsError:
        raise
    except (ValueError, InvalidTag, binascii.Error, UnicodeError):
        raise SettingsError("无法解密设置凭证，请核对服务器配置的加密密钥。", status=503) from None


def _cipher(key):
    try:
        raw = base64.b64decode(key, altchars=b"-_", validate=True)
        if len(raw) == 32:
            return AESGCM(raw)
    except (ValueError, binascii.Error):
        pass
    raise SettingsError("服务器尚未配置有效的设置加密密钥。", status=503)


def check_key(key):
    _cipher(key)


def load_groups(db):
    return {row["key"]: dict(row) for row in db.execute(sa.select(groups)).mappings()}


def lock_group(db, key):
    db.execute(insert(groups).values(key=key, version=0, values_json={}, secrets_json={}).on_conflict_do_nothing())
    return dict(db.execute(sa.select(groups).where(groups.c.key == key).with_for_update()).mappings().one())


def update_group(db, key, version, plain, secrets):
    db.execute(groups.update().where(groups.c.key == key).values(
        version=version, values_json=plain, secrets_json=secrets,
    ))


def add_event(db, group, keys, source, client, action):
    db.execute(changes.insert().values(
        group_key=group, keys_json=sorted(keys), source=source, client=client, action=action,
    ))


def history(db, group, limit, offset):
    query = sa.select(changes)
    count = sa.select(sa.func.count()).select_from(changes)
    if group:
        filter_ = changes.c.group_key == group
        query = query.where(filter_)
        count = count.where(filter_)
    rows = db.execute(query.order_by(changes.c.id.desc()).limit(limit).offset(offset)).mappings()
    return {
        "items": [{
            "id": row["id"], "group": row["group_key"], "keys": row["keys_json"], "source": row["source"],
            "client": row["client"], "action": row["action"], "created_at": row["created_at"],
        } for row in rows],
        "total": db.scalar(count),
    }
