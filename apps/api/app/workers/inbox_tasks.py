"""
Celery task for the Inbox module's async reply-classification finalize step
(the `inbox` queue). Mirrors `app/workers/email_tasks.py`'s
`finalize_email_generation` exactly: `AIJobService.run_job` already
dispatched the classification job to the `ai` queue; this task polls it to
terminal and then hands off to `InboundEmailService.finalize_classification`
for the parse-and-apply-side-effects step.
"""

import asyncio
import time
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.ai.models import AIJob
from app.models.enums import AIJobStatusEnum
from app.repositories.ai_job_repository import AIJobRepository
from app.workers.celery_app import celery_app
from app.workers.session_utils import run_with_fresh_session

_TERMINAL_STATUSES = {AIJobStatusEnum.COMPLETED, AIJobStatusEnum.FAILED, AIJobStatusEnum.CANCELLED}


async def _wait_for_terminal(session: AsyncSession, job_id: uuid.UUID, organization_id: uuid.UUID) -> AIJob | None:
    settings = get_settings()
    timeout_seconds = settings.ai_job_timeout_seconds * (settings.ai_max_retries + 1) + 60
    jobs = AIJobRepository(session)
    deadline = time.monotonic() + timeout_seconds
    while True:
        job = await jobs.get_by_id(job_id, organization_id)
        if job is None or job.status in _TERMINAL_STATUSES:
            return job
        if time.monotonic() > deadline:
            return job
        await asyncio.sleep(2)


@celery_app.task(name="inbox.finalize_reply_classification", acks_late=True)
def finalize_reply_classification(job_id: str, organization_id: str, message_id: str) -> None:
    from app.services.communication.inbound_email_service import InboundEmailService

    async def _run(session: AsyncSession) -> None:
        org_uuid = uuid.UUID(organization_id)
        job = await _wait_for_terminal(session, uuid.UUID(job_id), org_uuid)
        if job is None:
            return
        await InboundEmailService(session).finalize_classification(job, uuid.UUID(message_id), org_uuid)

    asyncio.run(run_with_fresh_session(_run))


# ─── Inbound retrieval (IMAP polling) ────────────────────────────────────────
#
# This pair is what makes replies arrive without anyone having SalesPilot
# open: beat fires the fan-out on a fixed interval, and each mailbox is
# polled by its own task so one unreachable host cannot delay the rest.


@celery_app.task(name="inbox.poll_inbound_mailboxes", acks_late=True)
def poll_inbound_mailboxes() -> None:
    """Beat entry point — fans out one `poll_inbound_mailbox` per mailbox
    with inbound enabled, across every tenant."""
    from app.services.communication.inbound_polling_service import InboundPollingService

    async def _run(session: AsyncSession) -> None:
        mailbox_ids = await InboundPollingService(session).list_pollable_mailbox_ids()
        for mailbox_id in mailbox_ids:
            poll_inbound_mailbox.apply_async(args=[str(mailbox_id)], queue="inbox")

    asyncio.run(run_with_fresh_session(_run))


@celery_app.task(
    name="inbox.poll_inbound_mailbox",
    acks_late=True,
    # A mailbox poll is naturally idempotent (the UID cursor only advances
    # past ingested messages, and ingestion de-duplicates on Message-ID), so
    # redelivery after a worker crash is safe. `reject_on_worker_lost` makes
    # that redelivery actually happen instead of the tick being lost.
    reject_on_worker_lost=True,
)
def poll_inbound_mailbox(mailbox_id: str) -> None:
    from app.services.communication.inbound_polling_service import InboundPollingService

    async def _run(session: AsyncSession) -> None:
        await InboundPollingService(session).poll_mailbox(uuid.UUID(mailbox_id))

    asyncio.run(run_with_fresh_session(_run))


@celery_app.task(name="inbox.process_interested_reply", acks_late=True)
def process_interested_reply(organization_id: str, message_id: str) -> None:
    """Runs the interested-reply automation (calendar availability → AI
    meeting email → send) off the request path, so it neither blocks
    ingestion nor depends on anyone being logged in."""
    from app.services.communication.reply_automation_service import ReplyAutomationService

    async def _run(session: AsyncSession) -> None:
        await ReplyAutomationService(session).handle_interested_reply(
            uuid.UUID(organization_id), uuid.UUID(message_id)
        )

    asyncio.run(run_with_fresh_session(_run))
