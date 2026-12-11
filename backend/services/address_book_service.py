"""Independent shared contacts copied into system-owner forms."""
from datetime import UTC

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from db.models import AddressBookContact
from services.contact_service import EMAIL_PATTERN


class AddressBookError(ValueError):
    def __init__(self, status_code, code, message):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def normalize_contact(payload):
    if not isinstance(payload, dict):
        raise AddressBookError(400, "CONTACT_INVALID", "联系人必须为 JSON 对象。")
    limits = {"name": 255, "email": 255, "phone": 64}
    # Allow older clients to send the retired field without saving it.
    if set(payload) - (set(limits) | {"enabled", "role"}):
        raise AddressBookError(400, "CONTACT_INVALID", "联系人包含不支持的字段。")
    values = {}
    for name, limit in limits.items():
        value = payload.get(name, "")
        if not isinstance(value, str) or len(value.strip()) > limit:
            raise AddressBookError(400, "CONTACT_INVALID", f"{name} 必须是长度不超过 {limit} 的字符串。")
        values[name] = value.strip()
    values["email"] = values["email"].lower()
    if not values["email"] or not EMAIL_PATTERN.fullmatch(values["email"]):
        raise AddressBookError(400, "CONTACT_INVALID", "请输入有效的联系人邮箱。")
    enabled = payload.get("enabled", True)
    if not isinstance(enabled, bool):
        raise AddressBookError(400, "CONTACT_INVALID", "enabled 必须为布尔值。")
    values["enabled"] = enabled
    return values


def contact_resource(row):
    return {
        "id": row.id, "name": row.name or "", "email": row.email,
        "phone": row.phone or "", "enabled": row.enabled,
        "created_at": _iso(row.created_at), "updated_at": _iso(row.updated_at),
    }


def _iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")


def get_contact(db, contact_id):
    row = db.get(AddressBookContact, contact_id)
    if row is None:
        raise AddressBookError(404, "CONTACT_NOT_FOUND", "联系人不存在。")
    return row


def list_contacts(db, *, q=None, enabled=None, offset=0, limit=50):
    query = select(AddressBookContact)
    if enabled is not None:
        query = query.where(AddressBookContact.enabled.is_(enabled))
    if q and q.strip():
        query = query.where(or_(*[
            column.icontains(q.strip(), autoescape=True)
            for column in (AddressBookContact.name, AddressBookContact.email, AddressBookContact.phone)
        ]))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(AddressBookContact.id.desc()).offset(offset).limit(limit)).all()
    return {"items": [contact_resource(row) for row in rows], "total": total, "offset": offset, "limit": limit}


def save_contact(db, payload, contact_id=None):
    values = normalize_contact(payload)
    row = AddressBookContact() if contact_id is None else get_contact(db, contact_id)
    for name, value in values.items():
        setattr(row, name, value)
    try:
        db.add(row)
        db.commit()
        db.refresh(row)
        return contact_resource(row)
    except IntegrityError:
        db.rollback()
        raise AddressBookError(409, "CONTACT_EMAIL_EXISTS", "该邮箱已存在于负责人列表。") from None
    except Exception:
        db.rollback()
        raise


def delete_contact(db, contact_id):
    row = get_contact(db, contact_id)
    try:
        db.delete(row)
        db.commit()
    except Exception:
        db.rollback()
        raise
