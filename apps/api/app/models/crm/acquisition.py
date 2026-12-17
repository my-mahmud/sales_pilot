"""
CRM acquisition — lead sources, import jobs and row-level outcomes.

Every way a record enters the system (single entry, CSV upload, scheduled
Google Sheet sync) goes through `app.services.crm.acquisition_service`.
Batch ingestions (CSV, sheet sync) are recorded as an `ImportJob` with one
`ImportRow` per source row, so users can see exactly which rows were created,
skipped as duplicates, or rejected and why (PRD ACQ-08, ACQ-10).

`LeadSource` is a saved, scheduled source: today a Google Sheet shared as
"anyone with the link can view", fetched once a day at the source's own local
time (`schedule_time` + `timezone`). `next_run_at` is precomputed in UTC so
the beat dispatcher only needs one indexed range query.
"""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, BaseModel


class LeadSource(BaseModel):
    __tablename__ = "lead_sources"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="google_sheet", server_default="google_sheet", comment="google_sheet"
    )
    sheet_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    spreadsheet_id: Mapped[str] = mapped_column(String(128), nullable=False)
    sheet_gid: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    column_mapping: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"),
        comment="sheet header -> lead field; empty means auto-detect each run"
    )
    schedule_time: Mapped[str] = mapped_column(
        String(5), nullable=False, default="09:00", server_default="09:00", comment="HH:MM, local to `timezone`"
    )
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC", server_default="UTC")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    next_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    __table_args__ = (
        Index(
            "ix_lead_sources_due", "next_run_at",
            postgresql_where=text("is_active AND deleted_at IS NULL"),
        ),
    )


class ImportJob(BaseModel):
    __tablename__ = "import_jobs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    lead_source_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("lead_sources.id", ondelete="SET NULL"),
        nullable=True, index=True
    )
    job_type: Mapped[str] = mapped_column(
        String(30), nullable=False, comment="csv_import, google_sheet_sync"
    )
    trigger: Mapped[str] = mapped_column(
        String(20), nullable=False, default="manual", server_default="manual", comment="manual, schedule, run_now"
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued", server_default="queued",
        comment="queued, processing, completed, failed"
    )
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Background CSV imports (ACQ-09): rows [0, processed_rows) are done and
    # their outcomes committed, so a restarted worker resumes from here.
    processed_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="Set by the worker after each chunk; a stale value means the worker died",
    )
    file_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    column_mapping: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    __table_args__ = (
        Index("ix_import_jobs_org_created", "organization_id", "created_at"),
        Index(
            "uq_import_jobs_org_idempotency", "organization_id", "idempotency_key",
            unique=True, postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )


class ImportFile(Base):
    """The uploaded CSV of a background import, kept until the import
    completes so a retry or a resumed worker can read it again. Stored in the
    database because the worker containers don't share the API's upload volume."""

    __tablename__ = "import_files"

    import_job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("import_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ImportRow(BaseModel):
    __tablename__ = "import_rows"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    import_job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("import_jobs.id", ondelete="CASCADE"),
        nullable=False
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="created, skipped_duplicate, failed"
    )
    reasons: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    lead_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="SET NULL"), nullable=True
    )
    contact_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )
    raw: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        # Unique: a resumed import can never record the same row twice.
        Index("ix_import_rows_job_row", "import_job_id", "row_number", unique=True),
        Index("ix_import_rows_job_outcome", "import_job_id", "outcome"),
    )
