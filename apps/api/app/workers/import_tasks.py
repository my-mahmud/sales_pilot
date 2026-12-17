"""
Celery tasks for background CSV imports (services/crm/csv_import_service.py).

* `imports.process_csv` — runs or resumes one import. Safe to deliver twice:
  the job is claimed with a heartbeat, so a second delivery while the first is
  alive does nothing, and a delivery after a crash resumes at `processed_rows`.
* `imports.resume_stale` — beat, every 60 s. Re-queues imports whose worker
  vanished (stale heartbeat) or whose task message was lost.

Both run on the default `celery` queue, which every worker already consumes.
"""

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.crm.csv_import_service import CsvImportService
from app.workers.celery_app import celery_app
from app.workers.session_utils import run_with_fresh_session


def enqueue_import(job_id: uuid.UUID) -> None:
    process_csv_import.apply_async(args=[str(job_id)])


@celery_app.task(name="imports.process_csv", acks_late=True)
def process_csv_import(job_id: str) -> None:
    async def _run(session: AsyncSession) -> None:
        await CsvImportService(session).process(uuid.UUID(job_id))

    asyncio.run(run_with_fresh_session(_run))


@celery_app.task(name="imports.resume_stale", acks_late=True)
def resume_stale_imports() -> None:
    job_ids: list[uuid.UUID] = []

    async def _run(session: AsyncSession) -> None:
        job_ids.extend(await CsvImportService(session).resumable_job_ids())

    asyncio.run(run_with_fresh_session(_run))
    for job_id in job_ids:
        enqueue_import(job_id)
