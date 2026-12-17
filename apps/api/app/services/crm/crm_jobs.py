"""
Small CRM background jobs (CRM Phases 4-5): duplicate scans and adding a
segment's contacts to a list. Bulk endpoints create a `crm_jobs` row and
return its id with 202 (pass standard C, A5).

Each handler is idempotent (duplicate pairs and list memberships are
ON CONFLICT DO NOTHING), so a job delivered twice, or resumed after a worker
died, gives the same result. `resume_stale` (beat, every 60 s) re-queues
jobs whose heartbeat stopped; after MAX_ATTEMPTS a job is failed.

Telemetry: crm.jobs.finished{job_type,status} and crm.job.duration{job_type}.
"""

import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

from opentelemetry import metrics
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import NotFoundError
from app.models.crm.relationships import CrmJob
from app.models.identity.models import User
from app.schemas.crm import CrmJobResponse

_meter = metrics.get_meter("salespilot.crm")
CRM_JOBS_FINISHED = _meter.create_counter("crm.jobs.finished", unit="{job}", description="CRM jobs reaching a final state")
CRM_JOB_DURATION = _meter.create_histogram(
    "crm.job.duration", unit="s", description="CRM job run time",
    explicit_bucket_boundaries_advisory=[0.1, 0.5, 1, 2, 5, 10, 30, 60, 120, 300],
)

MAX_ATTEMPTS = 3
STALE_AFTER = timedelta(minutes=5)

Handler = Callable[[AsyncSession, CrmJob], Awaitable[dict]]
_HANDLERS: dict[str, Handler] = {}


def register(job_type: str) -> Callable[[Handler], Handler]:
    def decorator(fn: Handler) -> Handler:
        _HANDLERS[job_type] = fn
        return fn
    return decorator


def _now() -> datetime:
    return datetime.now(timezone.utc)


class CrmJobService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self, organization_id: uuid.UUID, job_type: str, *, params: dict, actor: User | None,
        idempotency_key: str | None = None, total: int = 0,
    ) -> CrmJob:
        if idempotency_key:
            existing = await self.db.scalar(select(CrmJob).where(
                CrmJob.organization_id == organization_id, CrmJob.idempotency_key == idempotency_key))
            if existing is not None:
                return existing
        job = CrmJob(
            organization_id=organization_id, job_type=job_type, params=params, total=total,
            requested_by=actor.id if actor else None, idempotency_key=idempotency_key,
            created_by=actor.id if actor else None,
        )
        self.db.add(job)
        try:
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            existing = await self.db.scalar(select(CrmJob).where(
                CrmJob.organization_id == organization_id, CrmJob.idempotency_key == idempotency_key))
            assert existing is not None
            return existing
        await self.dispatch(job)
        return await self.get(organization_id, job.id)

    async def dispatch(self, job: CrmJob) -> None:
        if get_settings().crm_jobs_execute_eagerly:
            await self.process(job.id)
            return
        from app.workers.crm_tasks import enqueue_crm_job

        enqueue_crm_job(job.id)

    async def get(self, organization_id: uuid.UUID, job_id: uuid.UUID) -> CrmJob:
        job = await self.db.scalar(
            select(CrmJob).where(CrmJob.id == job_id, CrmJob.organization_id == organization_id)
            .execution_options(populate_existing=True)
        )
        if job is None:
            raise NotFoundError("Job not found.")
        return job

    async def process(self, job_id: uuid.UUID) -> None:
        # Claim: only a queued job, or a processing one whose worker died.
        claimed = await self.db.execute(
            update(CrmJob)
            .where(
                CrmJob.id == job_id,
                (CrmJob.status == "queued")
                | ((CrmJob.status == "processing") & (CrmJob.heartbeat_at < _now() - STALE_AFTER)),
            )
            .values(status="processing", started_at=_now(), heartbeat_at=_now(), attempt_count=CrmJob.attempt_count + 1)
            .returning(CrmJob.id)
        )
        if claimed.scalar_one_or_none() is None:
            await self.db.rollback()
            return
        await self.db.commit()
        job = await self.db.get(CrmJob, job_id, populate_existing=True)
        assert job is not None
        started = time.monotonic()
        handler = _HANDLERS.get(job.job_type)
        try:
            if handler is None:
                raise RuntimeError(f"Unknown job type {job.job_type}")
            result = await handler(self.db, job)
            job = await self.db.get(CrmJob, job_id, populate_existing=True)
            assert job is not None
            job.status, job.result, job.completed_at, job.error_message = "completed", result, _now(), None
            await self.db.commit()
        except Exception as exc:  # noqa: BLE001 - recorded on the job
            await self.db.rollback()
            job = await self.db.get(CrmJob, job_id, populate_existing=True)
            assert job is not None
            retry = job.attempt_count < MAX_ATTEMPTS
            job.status = "queued" if retry else "failed"
            job.error_message = f"{type(exc).__name__}: {str(exc)[:500]}"
            if not retry:
                job.completed_at = _now()
            await self.db.commit()
            if retry and not get_settings().crm_jobs_execute_eagerly:
                from app.workers.crm_tasks import enqueue_crm_job

                enqueue_crm_job(job.id, countdown=30)
        finally:
            CRM_JOB_DURATION.record(time.monotonic() - started, {"job_type": job.job_type})
            if job.status in ("completed", "failed"):
                CRM_JOBS_FINISHED.add(1, {"job_type": job.job_type, "status": job.status, "attempts": job.attempt_count})

    async def heartbeat(self, job: CrmJob, processed: int | None = None) -> None:
        job.heartbeat_at = _now()
        if processed is not None:
            job.processed = processed
        await self.db.commit()

    async def resume_stale(self) -> list[uuid.UUID]:
        rows = list(await self.db.scalars(select(CrmJob.id).where(
            ((CrmJob.status == "processing") & (CrmJob.heartbeat_at < _now() - STALE_AFTER))
            | ((CrmJob.status == "queued") & (CrmJob.created_at < _now() - STALE_AFTER)),
        ).limit(100)))
        return rows


def serialize_job(job: CrmJob) -> CrmJobResponse:
    return CrmJobResponse(
        id=str(job.id), job_type=job.job_type, status=job.status, total=job.total, processed=job.processed,
        result=job.result, error_message=job.error_message, created_at=job.created_at,
        started_at=job.started_at, completed_at=job.completed_at,
    )


# ─── Handlers ─────────────────────────────────────────────────────────────


@register("duplicate_scan")
async def _duplicate_scan(db: AsyncSession, job: CrmJob) -> dict:
    from app.models.crm.models import Contact
    from app.services.crm.duplicate_service import DuplicateService

    service = DuplicateService(db)
    # The scan is one set-based query, so progress is all-or-nothing: total is
    # the number of contacts scanned, processed jumps to it when the scan ends.
    job.total = await db.scalar(select(func.count(Contact.id)).where(
        Contact.organization_id == job.organization_id, Contact.deleted_at.is_(None),
    )) or 0
    await CrmJobService(db).heartbeat(job, processed=0)
    found = await service.detect(job.organization_id)
    job.processed = job.total
    await db.commit()
    return {"pairs_found": found, "open": await service.open_count(job.organization_id), "contacts_scanned": job.total}
