from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from db.session import SessionLocal, read_sessions
from services.address_book_service import (
    AddressBookError, contact_resource, delete_contact, get_contact, list_contacts, save_contact,
)

router = APIRouter(prefix="/address-book/contacts", tags=["负责人"])

CONTACT_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": {
                    "type": "object", "additionalProperties": False, "required": ["email"],
                    "properties": {
                        "name": {"type": "string", "maxLength": 255, "default": ""},
                        "email": {"type": "string", "maxLength": 255},
                        "role": {"type": "string", "maxLength": 255, "default": ""},
                        "phone": {"type": "string", "maxLength": 64, "default": ""},
                        "enabled": {"type": "boolean", "default": True},
                    },
                },
                "example": {"name": "张三", "email": "ops@example.com", "role": "运维负责人", "phone": "", "enabled": True},
            },
        },
    },
}

CONTACT_ERRORS = {
    400: {"description": "CONTACT_INVALID：请求体或字段不合法"},
    404: {"description": "CONTACT_NOT_FOUND：负责人不存在"},
    409: {"description": "CONTACT_EMAIL_EXISTS：邮箱重复"},
}


def _execute(operation, *args, read_only=False, **kwargs):
    session_factory = read_sessions(SessionLocal) if read_only else SessionLocal
    with session_factory() as db:
        try:
            return operation(db, *args, **kwargs)
        except AddressBookError as error:
            raise HTTPException(error.status_code, detail={"code": error.code, "message": str(error)}) from None


async def _payload(request):
    try:
        return await request.json()
    except ValueError:
        raise HTTPException(400, detail={"code": "CONTACT_INVALID", "message": "请求体必须为有效 JSON。"}) from None


@router.get("", summary="搜索可复用负责人列表")
async def read_contacts(
    q: str | None = Query(None, max_length=100), enabled: bool | None = None,
    offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
):
    return await run_in_threadpool(_execute, list_contacts, q=q, enabled=enabled, offset=offset, limit=limit, read_only=True)


@router.get("/{contact_id}", summary="获取可复用负责人", responses={404: CONTACT_ERRORS[404]})
async def read_contact(contact_id: int):
    return await run_in_threadpool(_execute, lambda db: contact_resource(get_contact(db, contact_id)), read_only=True)


@router.post("", status_code=201, summary="保存可复用负责人", openapi_extra=CONTACT_BODY,
             responses={400: CONTACT_ERRORS[400], 409: CONTACT_ERRORS[409]})
async def create_contact(request: Request):
    return await run_in_threadpool(_execute, save_contact, await _payload(request))


@router.put("/{contact_id}", summary="完整替换可复用负责人", openapi_extra=CONTACT_BODY, responses=CONTACT_ERRORS)
async def replace_contact(contact_id: int, request: Request):
    return await run_in_threadpool(_execute, save_contact, await _payload(request), contact_id=contact_id)


@router.delete("/{contact_id}", status_code=204, summary="删除可复用负责人", responses={404: CONTACT_ERRORS[404]})
async def remove_contact(contact_id: int):
    await run_in_threadpool(_execute, delete_contact, contact_id)
    return Response(status_code=204)
