"""
Service helpers for system contacts.
"""
import re
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from db.models import ReviewNotification, System, SystemContact


EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class ContactValidationError(ValueError):
    """Raised when contact payload validation fails."""


def validate_contacts_payload(contacts: list[dict]) -> list[dict]:
    """Validate and normalize a contact payload without touching the database."""
    return _normalize_contacts(contacts)


def list_system_contacts(db: Session, system_id: int) -> list[dict] | None:
    """Return all contacts for a system, or None when the system does not exist."""
    if db.get(System, system_id) is None:
        return None

    contacts = db.execute(
        select(SystemContact)
        .where(SystemContact.system_id == system_id)
        .order_by(SystemContact.id.asc())
    ).scalars().all()
    return [contact_to_dict(contact) for contact in contacts]


def replace_system_contacts(
    db: Session,
    system_id: int,
    contacts: list[dict],
) -> list[dict] | None:
    """
    Replace all contacts for a system after validating the complete payload.

    Validation rules:
    - email is required
    - email must look like a valid email address
    - duplicate emails under the same system are rejected case-insensitively
    - enabled defaults to True
    """
    try:
        created = stage_replace_system_contacts(db, system_id, contacts)
        if created is None:
            return None
        db.commit()
        for contact in created:
            db.refresh(contact)
        return [contact_to_dict(contact) for contact in created]
    except Exception:
        db.rollback()
        raise


def stage_replace_system_contacts(
    db: Session,
    system_id: int,
    contacts: list[dict],
) -> list[SystemContact] | None:
    """Stage a complete contact replacement without committing."""
    if db.get(System, system_id) is None:
        return None

    normalized_contacts = validate_contacts_payload(contacts)
    existing_contacts = db.execute(
        select(SystemContact).where(SystemContact.system_id == system_id)
    ).scalars().all()
    existing_contact_ids = [contact.id for contact in existing_contacts]
    if existing_contact_ids:
        db.execute(
            update(ReviewNotification)
            .where(ReviewNotification.contact_id.in_(existing_contact_ids))
            .values(contact_id=None)
        )
    for contact in existing_contacts:
        db.delete(contact)
    db.flush()

    created = []
    for item in normalized_contacts:
        contact = SystemContact(system_id=system_id, **item)
        db.add(contact)
        created.append(contact)
    db.flush()
    return created


def get_enabled_contacts(db: Session, system_id: int) -> list[SystemContact]:
    """Return enabled contacts with valid non-empty emails for notification use."""
    return db.execute(
        select(SystemContact)
        .where(SystemContact.system_id == system_id)
        .where(SystemContact.enabled.is_(True))
        .order_by(SystemContact.id.asc())
    ).scalars().all()


def contact_to_dict(contact: SystemContact) -> dict:
    return {
        "id": contact.id,
        "name": contact.name or "",
        "email": contact.email,
        "role": contact.role or "",
        "phone": contact.phone or "",
        "enabled": contact.enabled,
    }


def _normalize_contacts(contacts: list[dict]) -> list[dict]:
    if not isinstance(contacts, list):
        raise ContactValidationError("负责人列表格式不正确")
    if not contacts:
        raise ContactValidationError("至少需要一个负责人")

    normalized = []
    seen_emails = set()
    for index, raw_contact in enumerate(contacts, start=1):
        if not isinstance(raw_contact, dict):
            raise ContactValidationError(f"第 {index} 个负责人格式不正确")

        email = _normalize_email(raw_contact.get("email"))
        if not email:
            raise ContactValidationError(f"第 {index} 个负责人邮箱不能为空")
        if not EMAIL_PATTERN.match(email):
            raise ContactValidationError(f"第 {index} 个负责人邮箱格式不正确")

        email_key = email.lower()
        if email_key in seen_emails:
            raise ContactValidationError(f"负责人邮箱重复：{email}")
        seen_emails.add(email_key)

        normalized.append({
            "name": _normalize_optional_text(raw_contact.get("name")),
            "email": email,
            "role": _normalize_optional_text(raw_contact.get("role")),
            "phone": _normalize_optional_text(raw_contact.get("phone")),
            "enabled": _normalize_enabled(raw_contact.get("enabled")),
        })

    return normalized


def _normalize_email(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().lower()


def _normalize_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_enabled(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "1", "yes", "y", "on"}:
            return True
        if text in {"false", "0", "no", "n", "off"}:
            return False
    return value is True
