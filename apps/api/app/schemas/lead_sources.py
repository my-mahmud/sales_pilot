from datetime import datetime

from pydantic import BaseModel, Field

from app.models.crm.acquisition import ImportJob, ImportRow, LeadSource


class LeadSourceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    sheet_url: str = Field(min_length=1, max_length=1024)
    column_mapping: dict[str, str] = Field(default_factory=dict)
    schedule_time: str = Field(default="09:00", description="HH:MM, 24-hour, local to `timezone`")
    timezone: str = Field(default="UTC", max_length=64)
    is_active: bool = True


class LeadSourceUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    sheet_url: str | None = Field(default=None, min_length=1, max_length=1024)
    column_mapping: dict[str, str] | None = None
    schedule_time: str | None = None
    timezone: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None


class SheetPreviewRequest(BaseModel):
    sheet_url: str = Field(min_length=1, max_length=1024)


class SheetPreviewResponse(BaseModel):
    headers: list[str]
    sample_rows: list[dict[str, str]]
    suggested_mapping: dict[str, str]
    total_rows: int
    available_fields: list[str]


class LeadSourceResponse(BaseModel):
    id: str
    name: str
    source_type: str
    sheet_url: str
    column_mapping: dict[str, str]
    schedule_time: str
    timezone: str
    is_active: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_status: str | None
    last_error: str | None
    consecutive_failures: int
    created_at: datetime


class ImportJobResponse(BaseModel):
    id: str
    lead_source_id: str | None
    job_type: str
    trigger: str
    status: str
    total_rows: int
    processed_rows: int
    created_count: int
    skipped_count: int
    failed_count: int
    file_name: str | None
    started_at: datetime | None
    completed_at: datetime | None
    error_code: str | None
    error_message: str | None
    created_at: datetime


class ImportRowResponse(BaseModel):
    row_number: int
    outcome: str
    reasons: list[str]
    email: str | None
    lead_id: str | None
    raw: dict | None


def serialize_lead_source(source: LeadSource) -> LeadSourceResponse:
    return LeadSourceResponse(
        id=str(source.id),
        name=source.name,
        source_type=source.source_type,
        sheet_url=source.sheet_url,
        column_mapping=source.column_mapping or {},
        schedule_time=source.schedule_time,
        timezone=source.timezone,
        is_active=source.is_active,
        next_run_at=source.next_run_at,
        last_run_at=source.last_run_at,
        last_status=source.last_status,
        last_error=source.last_error,
        consecutive_failures=source.consecutive_failures,
        created_at=source.created_at,
    )


def serialize_import_job(job: ImportJob) -> ImportJobResponse:
    return ImportJobResponse(
        id=str(job.id),
        lead_source_id=str(job.lead_source_id) if job.lead_source_id else None,
        job_type=job.job_type,
        trigger=job.trigger,
        status=job.status,
        total_rows=job.total_rows,
        processed_rows=job.processed_rows,
        created_count=job.created_count,
        skipped_count=job.skipped_count,
        failed_count=job.failed_count,
        file_name=job.file_name,
        started_at=job.started_at,
        completed_at=job.completed_at,
        error_code=job.error_code,
        error_message=job.error_message,
        created_at=job.created_at,
    )


def serialize_import_row(row: ImportRow) -> ImportRowResponse:
    return ImportRowResponse(
        row_number=row.row_number,
        outcome=row.outcome,
        reasons=row.reasons or [],
        email=row.email,
        lead_id=str(row.lead_id) if row.lead_id else None,
        raw=row.raw,
    )
