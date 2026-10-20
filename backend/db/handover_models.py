"""ORM models for confirmation handover email profiles, drafts, and delivery audit."""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, utc_now


class SystemInformationProfile(Base):
    __tablename__ = "system_information_profiles"
    __table_args__ = (
        Index("uq_profile_run_generation", "review_run_id", "generation_no", unique=True),
        Index("ix_profile_run_status", "review_run_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    generation_no: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source_report_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(32), nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    profile_schema_version: Mapped[str] = mapped_column(String(16), nullable=False, default="v1")
    profile_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HandoverEmailDraft(Base):
    __tablename__ = "handover_email_drafts"
    __table_args__ = (
        Index(
            "uq_handover_active_draft_per_run",
            "review_run_id",
            unique=True,
            sqlite_where=text("status = 'active'"),
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "uq_handover_current_draft_per_run",
            "review_run_id",
            unique=True,
            sqlite_where=text("is_current = 1"),
            postgresql_where=text("is_current = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), nullable=False, index=True)
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("system_information_profiles.id"), nullable=True)
    profile_generation_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    template_version: Mapped[str] = mapped_column(String(32), nullable=False)
    template_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    is_current: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    html_body: Mapped[str] = mapped_column(Text, nullable=False)
    text_body: Mapped[str] = mapped_column(Text, nullable=False)
    creation_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    prefill_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="template_only")
    source_draft_id: Mapped[int | None] = mapped_column(ForeignKey("handover_email_drafts.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HandoverEmailRecipient(Base):
    __tablename__ = "handover_email_recipients"
    __table_args__ = (Index("uq_handover_draft_email", "draft_id", "normalized_email", unique=True),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("handover_email_drafts.id"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    normalized_email: Mapped[str] = mapped_column(String(320), nullable=False)
    recipient_type: Mapped[str] = mapped_column(String(8), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class HandoverContentObject(Base):
    __tablename__ = "handover_content_objects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class HandoverEmailAttachment(Base):
    __tablename__ = "handover_email_attachments"
    __table_args__ = (Index("uq_handover_attachment_name", "draft_id", "filename_key", unique=True),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("handover_email_drafts.id"), nullable=False, index=True)
    content_object_id: Mapped[int] = mapped_column(ForeignKey("handover_content_objects.id"), nullable=False)
    display_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    filename_key: Mapped[str] = mapped_column(String(512), nullable=False)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    scan_status: Mapped[str] = mapped_column(String(16), nullable=False)
    scan_rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class HandoverEmailInlineImage(Base):
    __tablename__ = "handover_email_inline_images"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("handover_email_drafts.id"), nullable=False, index=True)
    content_object_id: Mapped[int] = mapped_column(ForeignKey("handover_content_objects.id"), nullable=False)
    original_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_host: Mapped[str] = mapped_column(String(255), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resource_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class HandoverRecipientImportPreview(Base):
    __tablename__ = "handover_recipient_import_previews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("handover_email_drafts.id"), nullable=False, index=True)
    expected_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    xlsx_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    recipients_json: Mapped[str] = mapped_column(Text, nullable=False)
    diff_json: Mapped[str] = mapped_column(Text, nullable=False)
    errors_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HandoverEmailDelivery(Base):
    __tablename__ = "handover_email_deliveries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("handover_email_drafts.id"), nullable=False, index=True)
    root_delivery_id: Mapped[int | None] = mapped_column(ForeignKey("handover_email_deliveries.id"), nullable=True)
    parent_delivery_id: Mapped[int | None] = mapped_column(ForeignKey("handover_email_deliveries.id"), nullable=True)
    delivery_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    draft_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    operator_json: Mapped[str] = mapped_column(Text, nullable=False)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    confirmation_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HandoverEmailDeliveryRecipient(Base):
    __tablename__ = "handover_email_delivery_recipients"
    __table_args__ = (Index("uq_handover_delivery_email", "delivery_id", "normalized_email", unique=True),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey("handover_email_deliveries.id"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    normalized_email: Mapped[str] = mapped_column(String(320), nullable=False)
    recipient_type: Mapped[str] = mapped_column(String(8), nullable=False)
    is_envelope_recipient: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    result: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    smtp_response_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class HandoverEmailDeliveryEvent(Base):
    __tablename__ = "handover_email_delivery_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey("handover_email_deliveries.id"), nullable=False, index=True)
    related_delivery_id: Mapped[int | None] = mapped_column(ForeignKey("handover_email_deliveries.id"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    before_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    after_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    operator_json: Mapped[str] = mapped_column(Text, nullable=False)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_reference: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
