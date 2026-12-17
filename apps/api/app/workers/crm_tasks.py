"""
Celery tasks for CRM jobs (CRM Phases 4-5), on the `crm` queue.

* `crm.process_job` — runs one crm_jobs row (duplicate scan, add segment to list).
* `crm.resume_stale` — beat, every 60 s: re-queues jobs whose worker died or
  whose task was lost.

Safe to deliver twice: the job is claimed atomically and handlers are idempotent.
"""

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.crm.crm_jobs import CrmJobService
from app.workers.celery_app import celery_app
from app.workers.session_utils import run_with_fresh_session


def enqueue_crm_job(job_id: uuid.UUID, countdown: int = 0) -> None:
    process_crm_job.apply_async(args=[str(job_id)], countdown=countdown)


@celery_app.task(name="crm.process_job", acks_late=True, time_limit=3600, soft_time_limit=3540)
def process_crm_job(job_id: str) -> None:
    async def _run(session: AsyncSession) -> None:
        # Phase 5 handlers register on import.
        import app.services.segments.lists  # noqa: F401

        await CrmJobService(session).process(uuid.UUID(job_id))

    asyncio.run(run_with_fresh_session(_run))


@celery_app.task(name="crm.resume_stale")
def resume_stale_crm_jobs() -> None:
    async def _run(session: AsyncSession) -> None:
        for job_id in await CrmJobService(session).resume_stale():
            enqueue_crm_job(job_id)

    asyncio.run(run_with_fresh_session(_run))
