"""
Scheduled lead sources — a Google Sheet fetched once a day at the source's own
local time, every row run through the shared ingestion pipeline.

Flow for one run (`sync`):
1. Fetch the sheet tab as CSV (`google_sheets.fetch_sheet_csv`).
2. Map columns (saved mapping, or auto-detect when the mapping is empty).
3. Ingest in chunks: duplicate emails skipped, new rows stored as leads with
   status `new` plus a linked contact (`AcquisitionService`).
4. Record the run as an `ImportJob` with per-row `ImportRow`s.

Re-reading the same sheet every day is safe: rows already imported are
skipped as duplicates, so only new rows become leads.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import AppError, NotFoundError, ValidationError
from app.models.crm.acquisition import ImportJob, ImportRow, LeadSource
from app.models.enums import AuditActionEnum
from app.models.identity.models import User
from app.repositories.audit_log_repository import AuditLogRepository
from app.services.billing.entitlement_service import EntitlementService
from app.services.crm.acquisition_service import AcquisitionService
from app.services.crm.google_sheets import SheetSourceError, fetch_sheet_csv, parse_sheet_url
from app.services.crm.import_jobs import ImportJobRecorder, build_ingest_records
from app.services.crm.schedule import is_valid_timezone, next_daily_run, parse_schedule_time
from app.services.lead_import_export_service import (
    IMPORTABLE_FIELDS,
    LeadImportExportService,
    _auto_detect_mapping,
    _read_rows,
)

# Status is always `new` for ingested leads and `source` is set by the
# pipeline, so neither can be mapped from a sheet column.
SHEET_FIELDS = [f for f in IMPORTABLE_FIELDS if f not in ("status", "source")]
INGEST_CHUNK_SIZE = 500
MAX_SHEET_ROWS = 50_000


class LeadSourceService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit_log = AuditLogRepository(db)

    # ─── Validation ─────────────────────────────────────────────────────────

    @staticmethod
    def validate_mapping(mapping: dict[str, str]) -> dict[str, str]:
        clean = {header: target for header, target in (mapping or {}).items() if target}
        unknown = sorted({t for t in clean.values() if t not in SHEET_FIELDS})
        if unknown:
            raise ValidationError(
                "Some columns are mapped to fields that can't be imported.",
                errors={"column_mapping": [f"Unknown field: {u}" for u in unknown]},
            )
        if clean and "email" not in clean.values():
            raise ValidationError(
                "Map one column to Email — every ingested lead needs an email.",
                errors={"column_mapping": ["Email column is required."]},
            )
        return clean

    @staticmethod
    def validate_schedule(schedule_time: str, tz_name: str) -> None:
        errors: dict[str, list[str]] = {}
        if parse_schedule_time(schedule_time) is None:
            errors["schedule_time"] = ["Use 24-hour HH:MM, e.g. 09:00."]
        if not is_valid_timezone(tz_name):
            errors["timezone"] = ["Unknown timezone."]
        if errors:
            raise ValidationError("Invalid schedule.", errors=errors)

    # ─── CRUD ───────────────────────────────────────────────────────────────

    async def list_sources(self, organization_id: uuid.UUID) -> list[LeadSource]:
        rows = await self.db.scalars(
            select(LeadSource)
            .where(LeadSource.organization_id == organization_id, LeadSource.deleted_at.is_(None))
            .order_by(LeadSource.created_at.desc())
        )
        return list(rows)

    async def get(self, organization_id: uuid.UUID, source_id: uuid.UUID) -> LeadSource:
        source = await self.db.scalar(
            select(LeadSource).where(
                LeadSource.id == source_id,
                LeadSource.organization_id == organization_id,
                LeadSource.deleted_at.is_(None),
            )
        )
        if source is None:
            raise NotFoundError("Lead source not found.")
        return source

    async def create(
        self, *, organization_id: uuid.UUID, actor: User, name: str, sheet_url: str,
        column_mapping: dict[str, str], schedule_time: str, timezone_name: str, is_active: bool,
    ) -> LeadSource:
        ref = parse_sheet_url(sheet_url)
        mapping = self.validate_mapping(column_mapping)
        self.validate_schedule(schedule_time, timezone_name)
        source = LeadSource(
            organization_id=organization_id,
            name=name.strip(),
            source_type="google_sheet",
            sheet_url=sheet_url.strip(),
            spreadsheet_id=ref.spreadsheet_id,
            sheet_gid=ref.gid,
            column_mapping=mapping,
            schedule_time=schedule_time,
            timezone=timezone_name,
            is_active=is_active,
            next_run_at=(
                next_daily_run(schedule_time, timezone_name, after=datetime.now(timezone.utc))
                if is_active else None
            ),
            created_by=actor.id,
            updated_by=actor.id,
        )
        self.db.add(source)
        await self.db.flush()
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.CREATE, resource_type="lead_source", resource_id=source.id,
        )
        await self.db.commit()
        await self.db.refresh(source)
        return source

    async def update(self, source: LeadSource, *, actor: User, changes: dict) -> LeadSource:
        if "sheet_url" in changes:
            ref = parse_sheet_url(changes["sheet_url"])
            source.sheet_url = changes["sheet_url"].strip()
            source.spreadsheet_id = ref.spreadsheet_id
            source.sheet_gid = ref.gid
        if "column_mapping" in changes:
            source.column_mapping = self.validate_mapping(changes["column_mapping"])
        if "name" in changes:
            source.name = changes["name"].strip()
        schedule_time = changes.get("schedule_time", source.schedule_time)
        tz_name = changes.get("timezone", source.timezone)
        self.validate_schedule(schedule_time, tz_name)
        source.schedule_time = schedule_time
        source.timezone = tz_name
        if "is_active" in changes:
            source.is_active = changes["is_active"]
            if source.is_active:
                source.consecutive_failures = 0
        source.next_run_at = (
            next_daily_run(source.schedule_time, source.timezone, after=datetime.now(timezone.utc))
            if source.is_active else None
        )
        source.updated_by = actor.id
        await self.audit_log.record(
            organization_id=source.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="lead_source", resource_id=source.id,
            changes={"fields": sorted(changes)},
        )
        await self.db.commit()
        await self.db.refresh(source)
        return source

    async def delete(self, source: LeadSource, *, actor: User) -> None:
        source.deleted_at = datetime.now(timezone.utc)
        source.is_active = False
        source.next_run_at = None
        await self.audit_log.record(
            organization_id=source.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.DELETE, resource_type="lead_source", resource_id=source.id,
        )
        await self.db.commit()

    # ─── Preview ────────────────────────────────────────────────────────────

    async def preview(self, sheet_url: str) -> dict:
        ref = parse_sheet_url(sheet_url)
        raw = await fetch_sheet_csv(ref)
        headers, rows = _read_rows(raw)
        return {
            "headers": headers,
            "sample_rows": rows[:10],
            "suggested_mapping": {
                h: f for h, f in _auto_detect_mapping(headers).items() if f in SHEET_FIELDS
            },
            "total_rows": len(rows),
            "available_fields": SHEET_FIELDS,
        }

    # ─── Runs ───────────────────────────────────────────────────────────────

    async def queue_run(self, source: LeadSource, *, trigger: str, actor_id: uuid.UUID | None) -> ImportJob:
        job = ImportJob(
            organization_id=source.organization_id,
            lead_source_id=source.id,
            job_type="google_sheet_sync",
            trigger=trigger,
            status="queued",
            created_by=actor_id,
        )
        self.db.add(job)
        await self.db.flush()
        return job

    async def sync(self, job_id: uuid.UUID) -> ImportJob | None:
        """Execute one queued sheet sync. Idempotent: a job that is no longer
        `queued` (already running or finished) is left alone."""
        job = await self.db.scalar(select(ImportJob).where(ImportJob.id == job_id).with_for_update())
        if job is None or job.status != "queued":
            return job
        source = await self.db.scalar(select(LeadSource).where(LeadSource.id == job.lead_source_id))
        job.status = "processing"
        job.started_at = datetime.now(timezone.utc)
        await self.db.commit()

        if source is None or source.deleted_at is not None:
            ImportJobRecorder.mark_failed(job, code="source_deleted", message="The lead source was deleted.")
            await self.db.commit()
            return job

        try:
            await self._run_sync(source, job)
        except AppError as exc:
            await self.db.rollback()
            job = await self.db.get(ImportJob, job_id)
            source = await self.db.get(LeadSource, source.id)
            code = (exc.meta or {}).get("code") or exc.error_code
            ImportJobRecorder.mark_failed(job, code=str(code), message=exc.message)
            self._record_source_result(source, job)
            await self.db.commit()
        return job

    async def _run_sync(self, source: LeadSource, job: ImportJob) -> None:
        raw = await fetch_sheet_csv(parse_sheet_url(source.sheet_url))
        headers, rows = _read_rows(raw)
        if len(rows) > MAX_SHEET_ROWS:
            raise SheetSourceError(
                f"The sheet has {len(rows)} rows; the limit is {MAX_SHEET_ROWS}.",
                meta={"code": "too_many_rows"},
            )
        mapping = source.column_mapping or {
            h: f for h, f in _auto_detect_mapping(headers).items() if f in SHEET_FIELDS
        }
        if "email" not in mapping.values():
            raise SheetSourceError(
                "No Email column found. Map a column to Email in the source settings.",
                meta={"code": "no_email_column"},
            )
        missing = sorted(h for h in mapping if h not in headers)
        if missing:
            raise SheetSourceError(
                f"Mapped column(s) no longer in the sheet: {', '.join(missing)}.",
                meta={"code": "mapping_out_of_date"},
            )

        records = build_ingest_records(rows, mapping, LeadImportExportService(self.db)._row_to_fields)
        job.total_rows = len(records)
        acquisition = AcquisitionService(self.db)
        recorder = ImportJobRecorder(self.db)
        entitlements = EntitlementService(self.db)

        for start in range(0, len(records), INGEST_CHUNK_SIZE):
            chunk = records[start:start + INGEST_CHUNK_SIZE]
            # Plan limit: count only rows that would actually create a lead.
            await acquisition.lock_organization(source.organization_id)
            candidates = await self._count_new_candidates(acquisition, source.organization_id, chunk)
            if candidates:
                await entitlements.check_limit(source.organization_id, "leads", amount=candidates)
            results = await acquisition.ingest(
                organization_id=source.organization_id,
                records=chunk,
                source="google_sheet",
                actor_id=None,
                activity_summary=f"Imported from Google Sheet '{source.name}'",
                import_job_id=job.id,
                source_ref=str(source.id),
            )
            await recorder.record_rows(job, chunk, results)
            await self.db.commit()  # each chunk is durable; a crash re-runs safely (duplicates skip)

        ImportJobRecorder.mark_completed(job)
        self._record_source_result(source, job)
        await self.db.commit()

    @staticmethod
    async def _count_new_candidates(acquisition: AcquisitionService, organization_id: uuid.UUID, chunk) -> int:
        emails: list[str] = []
        for record in chunk:
            if record.errors:
                continue
            email, error = acquisition.validate_email_field(record.fields.get("email"))
            if email and not error:
                emails.append(email)
        existing = await acquisition.existing_lead_ids_by_email(organization_id, emails)
        return len({e for e in emails if e not in existing})

    @staticmethod
    def _record_source_result(source: LeadSource | None, job: ImportJob) -> None:
        if source is None:
            return
        source.last_run_at = job.completed_at or datetime.now(timezone.utc)
        source.last_status = job.status
        source.last_error = job.error_message
        source.consecutive_failures = 0 if job.status == "completed" else source.consecutive_failures + 1

    # ─── History ────────────────────────────────────────────────────────────

    async def list_jobs(
        self, organization_id: uuid.UUID, *, source_id: uuid.UUID | None, page: int, page_size: int
    ) -> tuple[list[ImportJob], int]:
        conditions = [ImportJob.organization_id == organization_id]
        if source_id is not None:
            conditions.append(ImportJob.lead_source_id == source_id)
        total = await self.db.scalar(select(func.count(ImportJob.id)).where(*conditions)) or 0
        jobs = await self.db.scalars(
            select(ImportJob).where(*conditions).order_by(ImportJob.created_at.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )
        return list(jobs), total

    async def get_job(self, organization_id: uuid.UUID, job_id: uuid.UUID) -> ImportJob:
        job = await self.db.scalar(
            select(ImportJob).where(ImportJob.id == job_id, ImportJob.organization_id == organization_id)
        )
        if job is None:
            raise NotFoundError("Import not found.")
        return job

    async def list_rows(
        self, job: ImportJob, *, outcome: str | None, page: int, page_size: int
    ) -> tuple[list[ImportRow], int]:
        conditions = [ImportRow.import_job_id == job.id, ImportRow.organization_id == job.organization_id]
        if outcome:
            conditions.append(ImportRow.outcome == outcome)
        total = await self.db.scalar(select(func.count(ImportRow.id)).where(*conditions)) or 0
        rows = await self.db.scalars(
            select(ImportRow).where(*conditions).order_by(ImportRow.row_number)
            .offset((page - 1) * page_size).limit(page_size)
        )
        return list(rows), total
