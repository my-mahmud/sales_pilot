"""
Sending-health monitoring tasks (M5), on the `metrics` queue.

- `metrics.evaluate_mailbox_health` (hourly): re-score every sending
  mailbox from its last 7 days; pause or warn, and alert on a change.
  (A hard bounce also re-scores its mailbox at once; this sweep catches
  slow drift: Spam replies, send errors, dead IMAP.)
- `metrics.check_inbound_polling` (every 5 min): alert when a mailbox's
  IMAP polling has been failing for over 15 minutes.
- `metrics.check_sending_domains` (every 6 h): SPF / DKIM / DMARC / MX for
  every domain an organization sends from.

Each mailbox / organization is handled in its own try block: one broken
row must not stop the sweep for everyone else.
"""

import asyncio

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.workers.celery_app import celery_app
from app.workers.session_utils import run_with_fresh_session

logger = structlog.get_logger(__name__)


@celery_app.task(name="metrics.evaluate_mailbox_health", acks_late=True)
def evaluate_mailbox_health() -> None:
    from app.services.monitoring.mailbox_health import MailboxHealthService

    async def _run(session: AsyncSession) -> None:
        service = MailboxHealthService(session)
        for mailbox in await service.all_mailboxes():
            try:
                await service.evaluate(mailbox)
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                logger.error("mailbox_health_failed", mailbox_id=str(mailbox.id), error=str(exc))

    asyncio.run(run_with_fresh_session(_run))


@celery_app.task(name="metrics.check_inbound_polling", acks_late=True)
def check_inbound_polling() -> None:
    from app.services.monitoring.mailbox_health import MailboxHealthService

    async def _run(session: AsyncSession) -> None:
        service = MailboxHealthService(session)
        for mailbox in await service.all_mailboxes():
            try:
                await service.check_inbound_polling(mailbox)
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                logger.error("inbound_polling_check_failed", mailbox_id=str(mailbox.id), error=str(exc))

    asyncio.run(run_with_fresh_session(_run))


@celery_app.task(name="metrics.check_sending_domains", acks_late=True)
def check_sending_domains() -> None:
    from app.services.monitoring.domain_dns import DomainDnsService

    async def _run(session: AsyncSession) -> None:
        service = DomainDnsService(session)
        for organization_id in await service.organizations_with_mailboxes():
            try:
                await service.check_organization(organization_id)
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                logger.error("domain_dns_check_failed", organization_id=str(organization_id), error=str(exc))

    asyncio.run(run_with_fresh_session(_run))
