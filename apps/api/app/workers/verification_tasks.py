"""
Celery tasks for email verification (services/verification/service.py), on the
`verification` queue so slow SMTP/provider calls never hold up imports or sends.

* `verification.run_single` — runs one queued single-email run.
* `verification.process_job` — runs or resumes one bulk job.
* `verification.resume_stale` — beat, every 60 s: re-queues runs and jobs whose
  worker died (stale heartbeat) or whose task message was lost.

All three are safe to deliver twice: work is claimed with a heartbeat and each
pipeline step commits on its own, so a redelivery resumes instead of repeating
paid provider calls.
"""

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.verification.service import VerificationService
from app.workers.celery_app import celery_app
from app.workers.session_utils import run_with_fresh_session

# A 10,000-email job through four providers can run for hours; the soft limit
# would otherwise kill it. Steps commit as they go, so a hard kill only resumes.
_LONG = {"acks_late": True, "time_limit": 6 * 3600, "soft_time_limit": 6 * 3600 - 60}


def enqueue_run(run_id: uuid.UUID) -> None:
    run_single_verification.apply_async(args=[str(run_id)])


def enqueue_job(job_id: uuid.UUID) -> None:
    process_verification_job.apply_async(args=[str(job_id)])


@celery_app.task(name="verification.run_single", acks_late=True, time_limit=900, soft_time_limit=840)
def run_single_verification(run_id: str) -> None:
    async def _run(session: AsyncSession) -> None:
        await VerificationService(session).execute_run(uuid.UUID(run_id))

    asyncio.run(run_with_fresh_session(_run))


@celery_app.task(name="verification.process_job", **_LONG)
def process_verification_job(job_id: str) -> None:
    async def _run(session: AsyncSession) -> None:
        await VerificationService(session).process_job(uuid.UUID(job_id))

    asyncio.run(run_with_fresh_session(_run))


@celery_app.task(name="verification.resume_stale", acks_late=True)
def resume_stale_verifications() -> None:
    found: dict[str, list[uuid.UUID]] = {}

    async def _run(session: AsyncSession) -> None:
        found["runs"], found["jobs"] = await VerificationService(session).resumable()

    asyncio.run(run_with_fresh_session(_run))
    for run_id in found.get("runs", []):
        enqueue_run(run_id)
    for job_id in found.get("jobs", []):
        enqueue_job(job_id)
