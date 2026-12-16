"""
Celery tasks for scheduled lead sources (Google Sheet daily sync).

* `lead_sources.dispatch_due` — beat, every 60 s. Claims sources whose
  `next_run_at` has passed (FOR UPDATE SKIP LOCKED, so two beat/worker
  processes never claim the same source), queues an ImportJob for each,
  advances `next_run_at` to the next daily slot, then hands each job to
  `lead_sources.sync`.
* `lead_sources.sync` — runs one queued job. Idempotent: a redelivered task
  finds the job no longer `queued` and does nothing.

Both run on the default `celery` queue, which every worker already consumes.
"""

import asyncio
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crm.acquisition import LeadSource
from app.services.crm.lead_source_service import LeadSourceService
from app.services.crm.schedule import next_daily_run
from app.workers.celery_app import celery_app
from app.workers.session_utils import run_with_fresh_session

DISPATCH_BATCH_SIZE = 50


async def claim_due_sources(session: AsyncSession, *, now: datetime) -> list[uuid.UUID]:
    sources = list(await session.scalars(
        select(LeadSource)
        .where(
            LeadSource.is_active.is_(True),
            LeadSource.deleted_at.is_(None),
            LeadSource.next_run_at.is_not(None),
            LeadSource.next_run_at <= now,
        )
        .order_by(LeadSource.next_run_at)
        .limit(DISPATCH_BATCH_SIZE)
        .with_for_update(skip_locked=True)
    ))
    service = LeadSourceService(session)
    job_ids: list[uuid.UUID] = []
    for source in sources:
        job = await service.queue_run(source, trigger="schedule", actor_id=None)
        source.next_run_at = next_daily_run(source.schedule_time, source.timezone, after=now)
        job_ids.append(job.id)
    await session.commit()
    return job_ids


def enqueue_sync(job_id: uuid.UUID) -> None:
    sync_lead_source.apply_async(args=[str(job_id)])


@celery_app.task(name="lead_sources.dispatch_due", acks_late=True)
def dispatch_due_lead_sources() -> None:
    job_ids: list[uuid.UUID] = []

    async def _run(session: AsyncSession) -> None:
        job_ids.extend(await claim_due_sources(session, now=datetime.now(timezone.utc)))

    asyncio.run(run_with_fresh_session(_run))
    for job_id in job_ids:
        enqueue_sync(job_id)


@celery_app.task(name="lead_sources.sync", acks_late=True)
def sync_lead_source(job_id: str) -> None:
    async def _run(session: AsyncSession) -> None:
        await LeadSourceService(session).sync(uuid.UUID(job_id))

    asyncio.run(run_with_fresh_session(_run))
