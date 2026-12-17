"""
Background CSV import (PRD ACQ-09, ACQ-10).

`queue()` runs in the request: it validates the file and mapping, checks the
plan limit, stores the file and an `import_jobs` row, and returns at once.
`process()` runs in the worker and feeds the rows through the shared
ingestion pipeline (acquisition_service.py) in chunks.

Resuming: each chunk's lead/contact inserts, its `import_rows` and the job's
`processed_rows` commit together, so a worker that dies mid-import loses at
most the chunk in flight, and the next attempt starts at `processed_rows`.
A job is claimed with a heartbeat: another attempt may take it over only once
the heartbeat is older than STALE_AFTER. Celery redelivers an interrupted
task (acks_late) and `resume_stale_imports()` re-queues anything left behind.

The stored file is deleted when the import completes. A failed import keeps
it so `retry()` can continue from where it stopped.
"""

import csv
import io
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import AppError, ConflictError, ValidationError
from app.models.crm.acquisition import ImportFile, ImportJob, ImportRow
from app.models.enums import AuditActionEnum
from app.models.identity.models import User
from app.repositories.audit_log_repository import AuditLogRepository
from app.services.billing.entitlement_service import EntitlementService
from app.services.crm.acquisition_service import AcquisitionService
from app.services.crm.import_jobs import ImportJobRecorder, build_ingest_records
from app.services.lead_import_export_service import LeadImportExportService, _read_rows

CHUNK_SIZE = 500
MAX_CSV_BYTES = 25 * 1024 * 1024
MAX_CSV_ROWS = 100_000
STALE_AFTER = timedelta(minutes=2)
MAX_ATTEMPTS = 5


class CsvImportService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ─── Request side ───────────────────────────────────────────────────────

    async def queue(
        self,
        *,
        organization_id: uuid.UUID,
        file_name: str | None,
        raw: bytes,
        mapping: dict[str, str],
        actor: User,
    ) -> ImportJob:
        if len(raw) > MAX_CSV_BYTES:
            raise ValidationError(
                f"The file is larger than {MAX_CSV_BYTES // (1024 * 1024)} MB. Split it and import each part.",
                errors={"file": ["File too large."]},
            )
        headers, rows = _read_rows(raw)
        if len(rows) > MAX_CSV_ROWS:
            raise ValidationError(
                f"The file has {len(rows)} rows; the limit is {MAX_CSV_ROWS}.",
                errors={"file": ["Too many rows."]},
            )
        mapping = {header: target for header, target in (mapping or {}).items() if target}
        if "email" not in mapping.values():
            raise ValidationError(
                "Map one column to Email. Every lead needs an email.",
                errors={"mapping": ["No email column mapped."]},
            )
        missing = sorted(header for header in mapping if header not in headers)
        if missing:
            raise ValidationError(
                f"Mapped column(s) not in the file: {', '.join(missing)}.",
                errors={"mapping": ["Unknown column."]},
            )

        records = build_ingest_records(rows, mapping, LeadImportExportService(self.db)._row_to_fields)
        candidates = await AcquisitionService(self.db).count_new_lead_candidates(organization_id, records)
        if candidates:
            await EntitlementService(self.db).check_limit(organization_id, "leads", amount=candidates)

        job = ImportJob(
            organization_id=organization_id,
            job_type="csv_import",
            trigger="manual",
            status="queued",
            total_rows=len(rows),
            file_name=(file_name or "upload.csv")[:255],
            column_mapping=mapping,
            created_by=actor.id,
        )
        self.db.add(job)
        await self.db.flush()
        self.db.add(ImportFile(import_job_id=job.id, content=raw))
        await AuditLogRepository(self.db).record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.IMPORT, resource_type="lead", resource_id=None,
            changes={"queued_rows": len(rows), "import_job_id": str(job.id), "file_name": job.file_name},
        )
        await self.db.commit()
        await self.db.refresh(job)
        return job

    async def retry(self, job: ImportJob) -> ImportJob:
        if job.job_type != "csv_import":
            raise ConflictError("Only CSV imports can be retried here. Use Run now for a sheet source.")
        if job.status != "failed":
            raise ConflictError("Only a failed import can be retried.")
        if await self.db.get(ImportFile, job.id) is None:
            raise ConflictError("The uploaded file is no longer stored. Upload it again.")
        job.status = "queued"
        job.error_code = None
        job.error_message = None
        job.completed_at = None
        job.attempt_count = 0
        await self.db.commit()
        await self.db.refresh(job)
        return job

    async def problem_rows_csv(self, job: ImportJob) -> str:
        """Failed and duplicate rows as a CSV: the reason, then the original columns."""
        rows = list(
            await self.db.scalars(
                select(ImportRow)
                .where(ImportRow.import_job_id == job.id, ImportRow.outcome != "created")
                .order_by(ImportRow.row_number)
            )
        )
        source_columns: list[str] = []
        for row in rows:
            for column in (row.raw or {}):
                if column not in source_columns:
                    source_columns.append(column)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["row_number", "outcome", "reason", *source_columns])
        for row in rows:
            raw = row.raw or {}
            writer.writerow(
                [row.row_number, row.outcome, " ".join(row.reasons or []), *[raw.get(c, "") for c in source_columns]]
            )
        return buffer.getvalue()

    # ─── Worker side ────────────────────────────────────────────────────────

    async def process(self, job_id: uuid.UUID) -> ImportJob | None:
        """Run (or resume) one CSV import. Safe to call more than once: a job
        that is finished, or held by a live worker, is left alone."""
        now = datetime.now(timezone.utc)
        claimed = await self.db.scalar(
            update(ImportJob)
            .where(
                ImportJob.id == job_id,
                ImportJob.job_type == "csv_import",
                or_(
                    ImportJob.status == "queued",
                    and_(
                        ImportJob.status == "processing",
                        or_(ImportJob.heartbeat_at.is_(None), ImportJob.heartbeat_at < now - STALE_AFTER),
                    ),
                ),
            )
            .values(
                status="processing",
                attempt_count=ImportJob.attempt_count + 1,
                heartbeat_at=now,
                started_at=func.coalesce(ImportJob.started_at, now),
            )
            .returning(ImportJob.id)
        )
        await self.db.commit()
        job = await self.db.get(ImportJob, job_id)
        if claimed is None or job is None:
            return job

        try:
            if job.attempt_count > MAX_ATTEMPTS:
                raise _ImportStopped("too_many_attempts", "The import stopped several times. Retry it to continue.")
            await self._run(job)
        except (AppError, _ImportStopped) as exc:
            await self.db.rollback()
            job = await self.db.get(ImportJob, job_id)
            code = exc.code if isinstance(exc, _ImportStopped) else str((exc.meta or {}).get("code") or exc.error_code)
            ImportJobRecorder.mark_failed(job, code=code, message=exc.message)
            await self.db.commit()
        return job

    async def _run(self, job: ImportJob) -> None:
        stored = await self.db.get(ImportFile, job.id)
        if stored is None:
            raise _ImportStopped("file_missing", "The uploaded file is no longer stored. Upload it again.")
        _headers, rows = _read_rows(stored.content)
        records = build_ingest_records(rows, job.column_mapping or {}, LeadImportExportService(self.db)._row_to_fields)
        actor = await self.db.get(User, job.created_by) if job.created_by else None
        summary = f"Imported via CSV by {actor.full_name}" if actor else "Imported via CSV"

        acquisition = AcquisitionService(self.db)
        recorder = ImportJobRecorder(self.db)
        entitlements = EntitlementService(self.db)
        for start in range(job.processed_rows, len(records), CHUNK_SIZE):
            chunk = records[start:start + CHUNK_SIZE]
            await acquisition.lock_organization(job.organization_id)
            # The limit was checked when queued; check again, since other
            # imports may have used the allowance since then.
            candidates = await acquisition.count_new_lead_candidates(job.organization_id, chunk)
            if candidates:
                await entitlements.check_limit(job.organization_id, "leads", amount=candidates)
            results = await acquisition.ingest(
                organization_id=job.organization_id,
                records=chunk,
                source="csv_import",
                actor_id=job.created_by,
                activity_summary=summary,
                import_job_id=job.id,
            )
            await recorder.record_rows(job, chunk, results)
            job.processed_rows = start + len(chunk)
            job.heartbeat_at = datetime.now(timezone.utc)
            await self.db.commit()  # the chunk and the progress marker land together

        ImportJobRecorder.mark_completed(job)
        job.processed_rows = len(records)
        await self.db.execute(delete(ImportFile).where(ImportFile.import_job_id == job.id))
        await self.db.commit()

    async def resumable_job_ids(self, *, now: datetime | None = None) -> list[uuid.UUID]:
        """CSV imports whose worker vanished: processing with a stale
        heartbeat, or still queued well after they were created."""
        cutoff = (now or datetime.now(timezone.utc)) - STALE_AFTER
        return list(
            await self.db.scalars(
                select(ImportJob.id).where(
                    ImportJob.job_type == "csv_import",
                    or_(
                        and_(ImportJob.status == "processing", ImportJob.heartbeat_at < cutoff),
                        and_(ImportJob.status == "queued", ImportJob.created_at < cutoff),
                    ),
                )
            )
        )


class _ImportStopped(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
