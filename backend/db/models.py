"""
SQLAlchemy ORM models for audit history.
"""
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from services.system_service import normalize_system_name


class Base(DeclarativeBase):
    pass


def utc_now() -> datetime:
    return datetime.utcnow()


class System(Base):
    __tablename__ = "systems"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    system_key: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    system_name: Mapped[str] = mapped_column(String(255), nullable=False)
    system_alias: Mapped[str | None] = mapped_column(String(255), nullable=True)
    normalized_alias: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    domain: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    review_domain: Mapped[str | None] = mapped_column(String(8), nullable=True, index=True)
    review_domains_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_runs_by_domain_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latest_status: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    latest_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_review_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    runs: Mapped[list["ReviewRun"]] = relationship(
        back_populates="system",
        cascade="all, delete-orphan",
    )
    items: Mapped[list["ReviewItem"]] = relationship(
        back_populates="system",
        cascade="all, delete-orphan",
    )
    contacts: Mapped[list["SystemContact"]] = relationship(
        back_populates="system",
        cascade="all, delete-orphan",
    )
    notifications: Mapped[list["ReviewNotification"]] = relationship(
        back_populates="system",
        cascade="all, delete-orphan",
    )


@event.listens_for(System.system_alias, "set")
def _normalize_alias(target, value, _oldvalue, _initiator):
    target.normalized_alias = normalize_system_name(value) if value else None


class ReviewRun(Base):
    __tablename__ = "review_runs"
    __table_args__ = (
        Index("ix_review_runs_system_created_id", "system_id", "created_at", "id"),
        Index("ix_review_runs_system_domain_created", "system_id", "review_domain", "created_at", "id"),
        Index("ix_review_runs_system_domain_run", "system_id", "review_domain", "run_no", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    system_id: Mapped[int] = mapped_column(ForeignKey("systems.id"), nullable=False, index=True)
    run_no: Mapped[int] = mapped_column(Integer, nullable=False)
    domain_run_no: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    material_domain_action: Mapped[str | None] = mapped_column(String(24), nullable=True)
    source_review_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    source_base_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    domain_switch_applied: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    review_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_file_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    result_message: Mapped[str] = mapped_column(String(255), nullable=False)
    domain: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    review_domain: Mapped[str | None] = mapped_column(String(8), nullable=True, index=True)
    system_name: Mapped[str] = mapped_column(String(255), nullable=False)
    total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    passed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pass_rate: Mapped[float] = mapped_column(Float, default=0, nullable=False)
    average_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    min_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    coverage_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    summary_cache_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_item_names_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    merged_report_json: Mapped[str] = mapped_column(Text, nullable=False)
    raw_report_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False, index=True)

    system: Mapped["System"] = relationship(back_populates="runs")
    items: Mapped[list["ReviewItem"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )
    notifications: Mapped[list["ReviewNotification"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )
    workbook_extractions: Mapped[list["WorkbookExtraction"]] = relationship(
        foreign_keys="WorkbookExtraction.review_run_id",
        cascade="all, delete-orphan",
    )


class ReviewTask(Base):
    __tablename__ = "review_tasks"
    __table_args__ = (
        CheckConstraint(
            "task_type IN ('new_full', 'existing_full', 'recheck')",
            name="ck_review_tasks_task_type",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed')",
            name="ck_review_tasks_status",
        ),
        Index("ix_review_tasks_status_created_id", "status", "created_at", "id"),
        Index("ix_review_tasks_system_status", "system_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    system_id: Mapped[int | None] = mapped_column(ForeignKey("systems.id"), nullable=True)
    base_run_id: Mapped[int | None] = mapped_column(ForeignKey("review_runs.id"), nullable=True)
    requested_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    previous_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    requested_review_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    previous_review_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    material_domain_action: Mapped[str | None] = mapped_column(String(24), nullable=True)
    source_review_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    source_base_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    domain_switch_applied: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requested_system_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requested_normalized_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    review_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("review_runs.id"),
        nullable=True,
        unique=True,
    )
    source_file_name: Mapped[str] = mapped_column(String(512), nullable=False)
    source_file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    source_file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    phase: Mapped[str | None] = mapped_column(String(64), nullable=True)
    phase_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    current_file: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    completed_files: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_files: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completed_items: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_items: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_progress_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    request_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


UPLOAD_TRANSFER_STATUSES = ("created", "uploading", "validating")
ACTIVE_UPLOAD_STATUSES = (*UPLOAD_TRANSFER_STATUSES, "awaiting_confirmation")


class ReviewUpload(Base):
    __tablename__ = "review_uploads"
    __table_args__ = (
        CheckConstraint(
            "status IN ('created', 'uploading', 'validating', 'awaiting_confirmation', 'review_queued', 'failed', 'cancelled')",
            name="ck_review_uploads_status",
        ),
        CheckConstraint(
            "task_type IN ('new_full', 'existing_full', 'recheck')",
            name="ck_review_uploads_task_type",
        ),
        Index("ix_review_uploads_status_created", "status", "created_at"),
        Index("ix_review_uploads_system_status", "system_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_type: Mapped[str] = mapped_column(String(32), nullable=False)
    system_id: Mapped[int | None] = mapped_column(ForeignKey("systems.id"), nullable=True)
    base_run_id: Mapped[int | None] = mapped_column(ForeignKey("review_runs.id"), nullable=True)
    requested_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    previous_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    requested_review_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    previous_review_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    material_domain_action: Mapped[str | None] = mapped_column(String(24), nullable=True)
    source_review_domain: Mapped[str | None] = mapped_column(String(8), nullable=True)
    source_base_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    requested_system_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requested_normalized_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="created", index=True)
    file_name: Mapped[str] = mapped_column(String(512), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    received_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    actual_file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    temp_file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    source_file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    contacts_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    preflight_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_task_id: Mapped[int | None] = mapped_column(ForeignKey("review_tasks.id"), nullable=True, unique=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_progress_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReviewMilestoneSummary(Base):
    __tablename__ = "review_milestone_summaries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'generating', 'ready', 'failed')",
            name="ck_review_milestone_summaries_status",
        ),
        Index("ix_review_milestone_summaries_status_next_attempt", "status", "next_attempt_at", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    summary_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notification_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notification_dispatched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_report_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class WorkbookExtraction(Base):
    __tablename__ = "workbook_extractions"
    __table_args__ = (
        UniqueConstraint("review_run_id", "workbook_type", name="uq_workbook_extractions_run_type"),
        CheckConstraint("workbook_type IN ('interfaces', 'assets', 'devices', 'accounts')", name="ck_workbook_extractions_type"),
        Index("ix_workbook_extractions_system_type_run", "system_id", "workbook_type", "review_run_id"),
        Index("ix_workbook_extractions_summary_status", "summary_status", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    system_id: Mapped[int] = mapped_column(ForeignKey("systems.id", ondelete="CASCADE"), nullable=False, index=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    workbook_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    source_run_id: Mapped[int | None] = mapped_column(ForeignKey("review_runs.id", ondelete="SET NULL"), nullable=True)
    source_file: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    sheets_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    comparison_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    changes_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    summary_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    summary_inherited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary_source_run_id: Mapped[int | None] = mapped_column(ForeignKey("review_runs.id", ondelete="SET NULL"), nullable=True)
    summary_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_input_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_input_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary_input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    summary_prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary_attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    summary_lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    summary_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    summary_generated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class K8SWorkbookExtraction(Base):
    __tablename__ = "k8s_workbook_extractions"
    __table_args__ = (
        UniqueConstraint("review_run_id", name="uq_k8s_workbook_extractions_run"),
        Index("ix_k8s_workbook_extractions_system_run", "system_id", "review_run_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    system_id: Mapped[int] = mapped_column(ForeignKey("systems.id", ondelete="CASCADE"), nullable=False, index=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    source_run_id: Mapped[int | None] = mapped_column(ForeignKey("review_runs.id", ondelete="SET NULL"), nullable=True)
    source_file: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    sheets_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    comparison_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    changes_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class ReviewItem(Base):
    __tablename__ = "review_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), nullable=False, index=True)
    system_id: Mapped[int] = mapped_column(ForeignKey("systems.id"), nullable=False, index=True)
    item_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    pass_threshold: Mapped[int] = mapped_column(Integer, default=80, nullable=False)
    passed: Mapped[bool | None] = mapped_column(Boolean, default=False, nullable=True, index=True)
    score_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    missing_fields_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggestions_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    deductions_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    fields_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_item_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    run: Mapped["ReviewRun"] = relationship(back_populates="items")
    system: Mapped["System"] = relationship(back_populates="items")


class AddressBookContact(Base):
    __tablename__ = "address_book_contacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    # Retained for existing databases and legacy SQLite imports.
    role: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class SystemContact(Base):
    __tablename__ = "system_contacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    system_id: Mapped[int] = mapped_column(ForeignKey("systems.id"), nullable=False, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    # Retained for existing databases and legacy SQLite imports.
    role: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    system: Mapped["System"] = relationship(back_populates="contacts")
    notifications: Mapped[list["ReviewNotification"]] = relationship(
        back_populates="contact",
    )


class ReviewNotification(Base):
    __tablename__ = "review_notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    system_id: Mapped[int] = mapped_column(ForeignKey("systems.id"), nullable=False, index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), nullable=False, index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("system_contacts.id"), nullable=True, index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    system: Mapped["System"] = relationship(back_populates="notifications")
    run: Mapped["ReviewRun"] = relationship(back_populates="notifications")
    contact: Mapped["SystemContact"] = relationship(back_populates="notifications")


class AssetIndex(Base):
    __tablename__ = "asset_indexes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id", ondelete="CASCADE"), unique=True)
    system_id: Mapped[int] = mapped_column(ForeignKey("systems.id", ondelete="CASCADE"), index=True)
    review_domain: Mapped[str] = mapped_column(String(8))
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    assets_status: Mapped[str] = mapped_column(String(24), default="pending")
    documents_status: Mapped[str] = mapped_column(String(24), default="pending")
    coverage_json: Mapped[str] = mapped_column(Text, default="{}")
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_timeout_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class AssetFact(Base):
    __tablename__ = "asset_facts"
    __table_args__ = (Index("ix_asset_facts_index_kind", "index_id", "kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    index_id: Mapped[int] = mapped_column(ForeignKey("asset_indexes.id", ondelete="CASCADE"))
    source_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(1024))
    data_json: Mapped[str] = mapped_column(Text)
    source_json: Mapped[str] = mapped_column(Text)


class AssetKey(Base):
    __tablename__ = "asset_keys"
    __table_args__ = (Index("ix_asset_keys_type_value", "key_type", "value"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fact_id: Mapped[int] = mapped_column(ForeignKey("asset_facts.id", ondelete="CASCADE"), index=True)
    key_type: Mapped[str] = mapped_column(String(24))
    value: Mapped[str] = mapped_column(String(512))


class AssetDocumentBlock(Base):
    __tablename__ = "asset_document_blocks"
    __table_args__ = (Index("ix_asset_blocks_index_path", "index_id", "file_path"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    index_id: Mapped[int] = mapped_column(ForeignKey("asset_indexes.id", ondelete="CASCADE"))
    source_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id", ondelete="CASCADE"))
    file_path: Mapped[str] = mapped_column(String(1024))
    content: Mapped[str] = mapped_column(Text)
    location_json: Mapped[str] = mapped_column(Text)


class AssetDocumentTerm(Base):
    __tablename__ = "asset_document_terms"
    __table_args__ = (Index("ix_asset_terms_value_block", "value", "block_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    block_id: Mapped[int] = mapped_column(ForeignKey("asset_document_blocks.id", ondelete="CASCADE"), index=True)
    value: Mapped[str] = mapped_column(String(128))


class AssetConversation(Base):
    __tablename__ = "asset_conversations"
    __table_args__ = (Index("ix_asset_conversations_activity", "updated_at", "id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    token_hash: Mapped[str] = mapped_column(String(64))
    scope_json: Mapped[str] = mapped_column(Text, default="{}")
    context_json: Mapped[str] = mapped_column(Text, default="{}")
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class AssetQuestion(Base):
    __tablename__ = "asset_questions"
    __table_args__ = (
        UniqueConstraint("conversation_id", "client_request_id", name="uq_asset_question_request"),
        Index("ix_asset_questions_status_created", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("asset_conversations.id", ondelete="CASCADE"), index=True)
    client_request_id: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    request_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="queued")
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    execution_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
