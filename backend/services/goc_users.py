"""Provision a verified identity in the caller's session issuance transaction."""
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from db.auth_models import goc_sessions, goc_users as users


class IdentityConflict(Exception):
    pass


def provision(db, *, username, user_id, display_name, now):
    inserted = db.scalar(
        insert(users).values(
            username=username, goc_user_id=user_id, display_name=display_name,
            created_at=now, updated_at=now, last_login_at=now,
        ).on_conflict_do_nothing(index_elements=[users.c.username]).returning(users.c.id)
    )
    if inserted is not None:
        return inserted

    # A second statement sees the winner after a concurrent INSERT at READ COMMITTED.
    current = db.execute(select(users).where(users.c.username == username).with_for_update()).mappings().one()
    if current["goc_user_id"] is not None and current["goc_user_id"] != user_id:
        raise IdentityConflict
    local_id = current["id"]
    if current["goc_user_id"] is None and user_id is not None:
        db.execute(delete(goc_sessions).where(goc_sessions.c.local_user_id == local_id))
    db.execute(update(users).where(users.c.id == local_id).values(
        display_name=display_name, goc_user_id=user_id,
        updated_at=func.greatest(users.c.updated_at, now),
        last_login_at=func.greatest(users.c.last_login_at, now),
    ))
    return local_id
