"""
Celery tasks for enrichment and ICP scoring (CRM Phase 3), on the
`enrichment` queue so research waits and AI scoring never hold up other work.

* `enrichment.process_job` — runs or resumes one enrichment/scoring job.
* `enrichment.resume_stale` — beat, every 60 s: re-queues jobs whose worker died.
* `icp.rescore_records` — debounced rescore after a data change.
* `icp.score_new_records` — beat, every 60 s: scores new records against the
  default ICP (org setting `auto_score_new`).

All are safe to deliver twice: jobs are claimed with a heartbeat and each
record commits on its own; AI answers are cached by input.
"""

import asyncio
import uuid

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services.enrichment.service import EnrichmentService
from app.workers.celery_app import celery_app
from app.workers.session_utils import run_with_fresh_session

_LONG = {"acks_late": True, "time_limit": 6 * 3600, "soft_time_limit": 6 * 3600 - 60}
_DEBOUNCE_KEY = "icp:rescore:{org}:{type}:{id}"


def enqueue_job(job_id: uuid.UUID) -> None:
    process_enrichment_job.apply_async(args=[str(job_id)])


async def enqueue_debounced_rescore(organization_id: uuid.UUID, record_type: str, ids: list[uuid.UUID]) -> None:
    """One rescore per record per debounce window: the first change in the
    window schedules it; later changes in the window are picked up by it."""
    delay = get_settings().icp_rescore_debounce_seconds
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        fresh: list[str] = []
        for record_id in ids:
            key = _DEBOUNCE_KEY.format(org=organization_id, type=record_type, id=record_id)
            if await redis.set(key, "1", ex=delay, nx=True):
                fresh.append(str(record_id))
    finally:
        await redis.aclose()
    for start in range(0, len(fresh), 200):
        rescore_records_task.apply_async(
            args=[str(organization_id), record_type, fresh[start:start + 200]], countdown=delay,
        )


@celery_app.task(name="enrichment.process_job", **_LONG)
def process_enrichment_job(job_id: str) -> None:
    async def _run(session: AsyncSession) -> None:
        await EnrichmentService(session).process(uuid.UUID(job_id))

    asyncio.run(run_with_fresh_session(_run))


@celery_app.task(name="enrichment.resume_stale", acks_late=True)
def resume_stale_enrichment() -> None:
    found: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def _run(session: AsyncSession) -> None:
        found.extend(await EnrichmentService(session).resumable())

    asyncio.run(run_with_fresh_session(_run))
    for job_id, _org in found:
        enqueue_job(job_id)


@celery_app.task(name="icp.rescore_records", acks_late=True, time_limit=1800, soft_time_limit=1740)
def rescore_records_task(organization_id: str, record_type: str, record_ids: list[str]) -> None:
    from app.services.icp.triggers import rescore_records

    async def _run(session: AsyncSession) -> None:
        await rescore_records(session, uuid.UUID(organization_id), record_type, [uuid.UUID(i) for i in record_ids])

    asyncio.run(run_with_fresh_session(_run))


@celery_app.task(name="icp.score_new_records", acks_late=True, time_limit=1800, soft_time_limit=1740)
def score_new_records_task() -> None:
    from app.services.icp.triggers import organizations_with_profiles, score_new_records

    async def _run(session: AsyncSession) -> None:
        for organization_id in await organizations_with_profiles(session):
            await score_new_records(session, organization_id)

    asyncio.run(run_with_fresh_session(_run))
