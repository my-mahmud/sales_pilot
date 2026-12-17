"""
Import job bookkeeping shared by CSV upload and Google Sheet sync.

`build_ingest_records` turns parsed sheet/CSV rows into `IngestRecord`s using
the same column-mapping rules as the existing lead import. `ImportJobRecorder`
creates the `ImportJob` row and writes one `ImportRow` per source row with its
outcome, so the UI can show created / duplicate / failed rows with reasons.
"""

import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import ValidationError
from app.models.crm.acquisition import ImportJob, ImportRow
from app.services.crm.acquisition_service import IngestRecord, IngestResult

RowMapper = Callable[[dict[str, str], dict[str, str]], dict[str, Any]]

# A row mapper may return non-fatal notes under this key (e.g. an optional value
# it had to drop). They're moved onto `IngestRecord.warnings`, never saved as a field.
IMPORT_WARNINGS_KEY = "_warnings"


def build_ingest_records(
    rows: list[dict[str, str]], mapping: dict[str, str], row_to_fields: RowMapper, *, first_row_number: int = 2
) -> list[IngestRecord]:
    """Row numbers match what the user sees in the sheet (header is row 1)."""
    records: list[IngestRecord] = []
    for row_number, row in enumerate(rows, start=first_row_number):
        try:
            fields = row_to_fields(row, mapping)
        except ValidationError as exc:
            errors = exc.errors.get("row", [exc.message]) if exc.errors else [exc.message]
            records.append(IngestRecord(row_number=row_number, fields={}, raw=row, errors=errors))
            continue
        warnings = fields.pop(IMPORT_WARNINGS_KEY, [])
        records.append(IngestRecord(row_number=row_number, fields=fields, raw=row, warnings=warnings))
    return records


class ImportJobRecorder:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def start(
        self,
        *,
        organization_id: uuid.UUID,
        job_type: str,
        trigger: str,
        actor_id: uuid.UUID | None,
        total_rows: int = 0,
        lead_source_id: uuid.UUID | None = None,
    ) -> ImportJob:
        job = ImportJob(
            organization_id=organization_id,
            lead_source_id=lead_source_id,
            job_type=job_type,
            trigger=trigger,
            status="processing",
            total_rows=total_rows,
            started_at=datetime.now(timezone.utc),
            created_by=actor_id,
        )
        self.db.add(job)
        await self.db.flush()
        return job

    async def record_rows(
        self, job: ImportJob, records: list[IngestRecord], results: list[IngestResult]
    ) -> None:
        raw_by_row = {record.row_number: record.raw for record in records}
        if not results:
            return
        await self.db.execute(
            insert(ImportRow),
            [
                {
                    "id": uuid.uuid4(),
                    "organization_id": job.organization_id,
                    "import_job_id": job.id,
                    "row_number": result.row_number,
                    "outcome": result.outcome,
                    "reasons": result.reasons or None,
                    "email": result.email,
                    "lead_id": result.lead_id,
                    "contact_id": result.contact_id,
                    "raw": raw_by_row.get(result.row_number),
                }
                for result in results
            ],
        )
        job.created_count += sum(1 for r in results if r.outcome == "created")
        job.skipped_count += sum(1 for r in results if r.outcome == "skipped_duplicate")
        job.failed_count += sum(1 for r in results if r.outcome == "failed")

    async def finish(
        self, job: ImportJob, records: list[IngestRecord], results: list[IngestResult]
    ) -> None:
        await self.record_rows(job, records, results)
        self.mark_completed(job)
        await self.db.flush()

    @staticmethod
    def mark_completed(job: ImportJob) -> None:
        job.status = "completed"
        job.completed_at = datetime.now(timezone.utc)

    @staticmethod
    def mark_failed(job: ImportJob, *, code: str, message: str) -> None:
        job.status = "failed"
        job.error_code = code
        job.error_message = message
        job.completed_at = datetime.now(timezone.utc)
