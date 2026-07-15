"""FastAPI contract for confirmation handover email."""
from __future__ import annotations

import json

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from db.handover_models import HandoverContentObject, HandoverEmailAttachment, HandoverEmailInlineImage
from db.models import ReviewRun
from db.session import SessionLocal
from services.handover_boundary import enforce_write_boundary
from services.handover_delivery import (
    get_delivery,
    list_deliveries,
    list_system_deliveries,
    resend_revised,
    resolve_pending,
    retry_unchanged,
    send_formal,
    send_test,
)
from services.handover_draft import (
    abandon_draft,
    add_attachment,
    apply_recipient_import,
    build_import_template,
    copy_draft,
    create_or_get_draft,
    get_draft,
    import_inline_image,
    preview_recipient_import,
    regenerate_draft,
    remove_attachment,
    replace_recipients,
    save_draft,
)
from services.handover_errors import HandoverError, not_found
from services.handover_profile import generate_profile, get_latest_profile
from services.handover_storage import verify_content
from services.handover_template import list_templates
from services.handover_observability import metrics_resource
from services.pdf_report import build_review_pdf


router = APIRouter()


@router.get("/review-runs/{run_id}/system-information-profile")
def read_profile(run_id: int):
    with SessionLocal() as db:
        return get_latest_profile(db, run_id)


@router.post("/review-runs/{run_id}/system-information-profile/generate")
def create_profile(run_id: int, payload: dict, request: Request):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        resource, generating = generate_profile(db, run_id, payload.get("retry_failed_or_partial") is True)
    return JSONResponse(resource, status_code=202 if generating else 200)


@router.get("/handover-email/templates")
def read_templates():
    return list_templates()


@router.get("/handover-email/metrics")
def read_handover_metrics():
    with SessionLocal() as db:
        return metrics_resource(db)


@router.post("/review-runs/{run_id}/handover-email/drafts")
def create_draft(run_id: int, payload: dict, request: Request):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        resource, created = create_or_get_draft(db, run_id, payload.get("creation_mode", "ai"), payload.get("template_version", "v1"))
    return JSONResponse(resource, status_code=201 if created else 200)


@router.get("/handover-email-drafts/{draft_id}")
def read_draft(draft_id: int):
    with SessionLocal() as db:
        return get_draft(db, draft_id)


@router.put("/handover-email-drafts/{draft_id}")
def update_draft(draft_id: int, payload: dict, request: Request):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        return save_draft(db, draft_id, payload.get("expected_revision"), payload.get("subject"), payload.get("html_body"))


@router.post("/handover-email-drafts/{draft_id}/regenerate")
def regenerate(draft_id: int, payload: dict, request: Request):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        return regenerate_draft(db, draft_id, payload.get("expected_revision"), payload.get("confirmed"), payload.get("template_version", "v1"), payload.get("profile_id"))


@router.post("/handover-email-drafts/{draft_id}/copy")
def copy(draft_id: int, payload: dict, request: Request):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        return copy_draft(db, draft_id, payload.get("expected_revision"), payload.get("confirmed"), payload.get("confirm_supersede_active") is True)


@router.post("/handover-email-drafts/{draft_id}/abandon")
def abandon(draft_id: int, payload: dict, request: Request):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        return abandon_draft(db, draft_id, payload.get("expected_revision"), payload.get("confirmed"))


@router.put("/handover-email-drafts/{draft_id}/recipients")
def update_recipients(draft_id: int, payload: dict, request: Request):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        return replace_recipients(db, draft_id, payload.get("expected_revision"), payload.get("recipients"))


@router.get("/handover-email/recipient-import-template.xlsx")
def recipient_template():
    return Response(build_import_template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": 'attachment; filename="handover-recipients.xlsx"'})


@router.post("/handover-email-drafts/{draft_id}/recipients/import-preview")
async def recipient_import_preview(draft_id: int, request: Request, file: UploadFile = File(...), expected_revision: int = Form(...)):
    enforce_write_boundary(request)
    content = await file.read()
    with SessionLocal() as db:
        return preview_recipient_import(db, draft_id, expected_revision, content)


@router.post("/handover-email-drafts/{draft_id}/recipients/import-apply")
def recipient_import_apply(draft_id: int, payload: dict, request: Request):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        return apply_recipient_import(db, draft_id, payload.get("expected_revision"), payload.get("preview_token"))


@router.post("/handover-email-drafts/{draft_id}/attachments/upload")
async def upload_attachment(draft_id: int, request: Request, file: UploadFile = File(...), expected_revision: int = Form(...)):
    enforce_write_boundary(request)
    content = await file.read()
    with SessionLocal() as db:
        return add_attachment(db, draft_id, expected_revision, file.filename or "attachment", content)


@router.post("/handover-email-drafts/{draft_id}/attachments/review-pdf")
def attach_review_pdf(draft_id: int, payload: dict, request: Request):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        draft = get_draft(db, draft_id)
        run = db.get(ReviewRun, draft["review_run_id"])
        if run is None:
            raise not_found("REVIEW_RUN_NOT_FOUND", "审核记录不存在。")
        pdf = build_review_pdf(run, json.loads(run.merged_report_json))
        return add_attachment(db, draft_id, payload.get("expected_revision"), f"review-run-{run.id}-report.pdf", pdf, "review_pdf", "application/pdf")


@router.delete("/handover-email-drafts/{draft_id}/attachments/{attachment_id}")
def delete_attachment(draft_id: int, attachment_id: int, request: Request, expected_revision: int = Query(...)):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        return remove_attachment(db, draft_id, attachment_id, expected_revision)


@router.get("/handover-email-drafts/{draft_id}/attachments/{attachment_id}/preview")
@router.get("/handover-email-drafts/{draft_id}/attachments/{attachment_id}/download")
def attachment_content(draft_id: int, attachment_id: int):
    with SessionLocal() as db:
        row = db.get(HandoverEmailAttachment, attachment_id)
        if row is None or row.draft_id != draft_id:
            raise not_found("ATTACHMENT_NOT_FOUND", "附件不存在。")
        content = db.get(HandoverContentObject, row.content_object_id)
        data = verify_content(content).read_bytes()
        return Response(data, media_type=content.mime_type, headers={"Content-Disposition": f'inline; filename="attachment-{row.id}"', "X-Content-Type-Options": "nosniff"})


@router.post("/handover-email-drafts/{draft_id}/inline-images/import")
def create_inline_image(draft_id: int, payload: dict, request: Request):
    enforce_write_boundary(request)
    with SessionLocal() as db:
        return import_inline_image(db, draft_id, payload.get("expected_revision"), payload.get("url"))


@router.get("/handover-email-drafts/{draft_id}/inline-images/{image_id}")
def inline_image(draft_id: int, image_id: int):
    with SessionLocal() as db:
        row = db.get(HandoverEmailInlineImage, image_id)
        if row is None or row.draft_id != draft_id:
            raise not_found("INLINE_IMAGE_NOT_FOUND", "内嵌图片不存在。")
        content = db.get(HandoverContentObject, row.content_object_id)
        data = verify_content(content).read_bytes()
        return Response(data, media_type=content.mime_type, headers={"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})


@router.post("/handover-email-drafts/{draft_id}/deliveries/test")
def test_delivery(draft_id: int, payload: dict, request: Request):
    client_ip = enforce_write_boundary(request, delivery_command=True)
    with SessionLocal() as db:
        return send_test(db, draft_id, payload, client_ip, request.headers.get("user-agent"))


@router.post("/handover-email-drafts/{draft_id}/deliveries/formal")
def formal_delivery(draft_id: int, payload: dict, request: Request):
    client_ip = enforce_write_boundary(request, delivery_command=True)
    with SessionLocal() as db:
        return send_formal(db, draft_id, payload, client_ip, request.headers.get("user-agent"))


@router.post("/handover-email-deliveries/{delivery_id}/retry")
def retry_delivery(delivery_id: int, payload: dict, request: Request):
    client_ip = enforce_write_boundary(request, delivery_command=True)
    with SessionLocal() as db:
        return retry_unchanged(db, delivery_id, payload, client_ip, request.headers.get("user-agent"))


@router.post("/handover-email-deliveries/{delivery_id}/resend-revised")
def revised_delivery(delivery_id: int, payload: dict, request: Request):
    client_ip = enforce_write_boundary(request, delivery_command=True)
    with SessionLocal() as db:
        return resend_revised(db, delivery_id, payload, client_ip, request.headers.get("user-agent"))


@router.post("/handover-email-deliveries/{delivery_id}/resolve-pending")
def reconcile_delivery(delivery_id: int, payload: dict, request: Request):
    client_ip = enforce_write_boundary(request, delivery_command=True)
    with SessionLocal() as db:
        return resolve_pending(db, delivery_id, payload, client_ip, request.headers.get("user-agent"))


@router.get("/handover-email-drafts/{draft_id}/deliveries")
def delivery_history(draft_id: int):
    with SessionLocal() as db:
        return list_deliveries(db, draft_id)


@router.get("/systems/{system_id}/handover-email-deliveries")
def system_delivery_history(
    system_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    delivery_type: str | None = Query(None, alias="type"),
    status: str | None = Query(None),
):
    with SessionLocal() as db:
        return list_system_deliveries(db, system_id, page, page_size, delivery_type, status)


@router.get("/handover-email-deliveries/{delivery_id}")
def delivery_detail(delivery_id: int):
    with SessionLocal() as db:
        return get_delivery(db, delivery_id)
