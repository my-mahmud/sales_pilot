"""Org-level outreach sender identity settings (Settings -> Email Sender /
Sender Mailbox Management)."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_permission, require_plan_limit
from app.database.session import get_db
from app.exceptions.errors import NotFoundError
from app.models.identity.models import Organization, User
from app.schemas.common import ApiResponse
from app.schemas.email_sending import (
    CreateSenderMailboxRequest,
    EmailSenderConnectRequest,
    EmailSenderStatusResponse,
    MailboxDailyActivityResponse,
    SenderMailboxResponse,
    SendingDomainCheck,
    SendingDomainResponse,
    TestSmtpConnectionRequest,
    UpdateSenderMailboxRequest,
    UpdateSendingDomainRequest,
)
from app.schemas.email_serializers import serialize_sender_mailbox
from app.services.email.email_sender_settings_service import EmailSenderSettingsService
from app.services.email.sender_client import test_smtp_connection
from app.services.monitoring.domain_dns import DomainDnsService
from app.services.monitoring.mailbox_health import MailboxHealthService

router = APIRouter(prefix="/settings/email-sender", tags=["settings"])


@router.get("", response_model=ApiResponse[EmailSenderStatusResponse])
async def get_email_sender_settings(
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[EmailSenderStatusResponse]:
    status_data = await EmailSenderSettingsService(db).status(user.organization_id)
    return ApiResponse(data=EmailSenderStatusResponse(**status_data))


@router.post("", response_model=ApiResponse[EmailSenderStatusResponse])
async def connect_email_sender(
    payload: EmailSenderConnectRequest,
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[EmailSenderStatusResponse]:
    service = EmailSenderSettingsService(db)
    await service.connect(
        organization_id=user.organization_id, host=payload.host, port=payload.port,
        username=payload.username, password=payload.password, use_tls=payload.use_tls,
        daily_send_limit=payload.daily_send_limit, actor=user,
    )
    status_data = await service.status(user.organization_id)
    return ApiResponse(data=EmailSenderStatusResponse(**status_data), message="Sending mailbox connected.")


@router.delete("/{integration_id}", response_model=ApiResponse[None])
async def disconnect_email_sender(
    integration_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    await EmailSenderSettingsService(db).disconnect(
        organization_id=user.organization_id, integration_id=integration_id, actor=user
    )
    return ApiResponse(message="Sending mailbox disconnected.")


# ─── Sender Mailbox Management (multi-mailbox) ────────────────────────────────────
# Static-string paths declared before `/mailboxes/{mailbox_id}` so a literal
# segment like "test-connection" never gets swallowed by the `{mailbox_id}`
# path param — same convention as every other router in this codebase.


@router.post("/mailboxes/test-connection", response_model=ApiResponse[None])
async def test_sender_mailbox_connection(
    payload: TestSmtpConnectionRequest,
    user: User = Depends(require_permission("campaigns", "manage")),
) -> ApiResponse[None]:
    await test_smtp_connection(
        host=payload.host, port=payload.port, username=payload.username, password=payload.password,
        encryption_type=payload.encryption_type,
    )
    return ApiResponse(message="Connection succeeded.")


@router.get("/mailboxes/activity", response_model=ApiResponse[list[MailboxDailyActivityResponse]])
async def get_mailbox_daily_activity(
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[MailboxDailyActivityResponse]]:
    """Mailbox Daily Activity: today's send/queue/engagement counters and the
    remaining daily allowance for each connected mailbox."""
    activity = await EmailSenderSettingsService(db).daily_activity(user.organization_id)
    return ApiResponse(data=[MailboxDailyActivityResponse(**row) for row in activity])


# ─── Sending domains (M5 DNS checks) ──────────────────────────────────────────────


def _serialize_domain(row) -> SendingDomainResponse:
    return SendingDomainResponse(
        id=str(row.id), domain=row.domain, status=row.status, dkim_selectors=row.dkim_selectors,
        checks={name: SendingDomainCheck(**check) for name, check in (row.checks or {}).items()},
        last_checked_at=row.last_checked_at,
    )


@router.get("/domains", response_model=ApiResponse[list[SendingDomainResponse]])
async def list_sending_domains(
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SendingDomainResponse]]:
    """One row per domain the org's mailboxes send from, with the last
    SPF / DKIM / DMARC / MX result."""
    rows = await DomainDnsService(db).sync_domains(user.organization_id)
    return ApiResponse(data=[_serialize_domain(row) for row in rows])


@router.post("/domains/check", response_model=ApiResponse[list[SendingDomainResponse]])
async def check_all_sending_domains(
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SendingDomainResponse]]:
    rows = await DomainDnsService(db).check_organization(user.organization_id)
    return ApiResponse(data=[_serialize_domain(row) for row in rows], message="DNS checked.")


@router.patch("/domains/{domain_id}", response_model=ApiResponse[SendingDomainResponse])
async def update_sending_domain(
    domain_id: uuid.UUID,
    payload: UpdateSendingDomainRequest,
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SendingDomainResponse]:
    """Set the DKIM selector(s) to look for, then re-check right away."""
    service = DomainDnsService(db)
    row = await service.get(user.organization_id, domain_id)
    if row is None:
        raise NotFoundError("Sending domain not found.")
    selectors = [s.strip() for s in (payload.dkim_selectors or []) if s and s.strip()]
    row.dkim_selectors = selectors or None
    await db.commit()
    row = await service.check(row)
    return ApiResponse(data=_serialize_domain(row), message="DNS checked.")


@router.post("/domains/{domain_id}/check", response_model=ApiResponse[SendingDomainResponse])
async def check_sending_domain(
    domain_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SendingDomainResponse]:
    service = DomainDnsService(db)
    row = await service.get(user.organization_id, domain_id)
    if row is None:
        raise NotFoundError("Sending domain not found.")
    row = await service.check(row)
    return ApiResponse(data=_serialize_domain(row), message="DNS checked.")


@router.get("/mailboxes", response_model=ApiResponse[list[SenderMailboxResponse]])
async def list_sender_mailboxes(
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SenderMailboxResponse]]:
    mailboxes = await EmailSenderSettingsService(db).list_mailboxes(user.organization_id)
    return ApiResponse(data=[serialize_sender_mailbox(m) for m in mailboxes])


@router.post("/mailboxes", response_model=ApiResponse[SenderMailboxResponse], status_code=201)
async def create_sender_mailbox(
    payload: CreateSenderMailboxRequest,
    user: User = Depends(require_permission("campaigns", "manage")),
    _plan_limit: Organization = Depends(require_plan_limit("mailboxes")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SenderMailboxResponse]:
    mailbox = await EmailSenderSettingsService(db).create_mailbox(user.organization_id, payload=payload, actor=user)
    return ApiResponse(data=serialize_sender_mailbox(mailbox), message="Sender mailbox connected.")


@router.patch("/mailboxes/{mailbox_id}", response_model=ApiResponse[SenderMailboxResponse])
async def update_sender_mailbox(
    mailbox_id: uuid.UUID,
    payload: UpdateSenderMailboxRequest,
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SenderMailboxResponse]:
    service = EmailSenderSettingsService(db)
    mailbox = await service.require_mailbox(user.organization_id, mailbox_id)
    mailbox = await service.update_mailbox(mailbox, payload=payload, actor=user)
    return ApiResponse(data=serialize_sender_mailbox(mailbox), message="Sender mailbox updated.")


@router.delete("/mailboxes/{mailbox_id}", response_model=ApiResponse[None])
async def delete_sender_mailbox(
    mailbox_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    await EmailSenderSettingsService(db).delete_mailbox(user.organization_id, mailbox_id, actor=user)
    return ApiResponse(message="Sender mailbox deleted.")


@router.post("/mailboxes/{mailbox_id}/set-default", response_model=ApiResponse[SenderMailboxResponse])
async def set_default_sender_mailbox(
    mailbox_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SenderMailboxResponse]:
    mailbox = await EmailSenderSettingsService(db).set_default_mailbox(user.organization_id, mailbox_id, actor=user)
    return ApiResponse(data=serialize_sender_mailbox(mailbox), message="Default mailbox updated.")


# ─── Mailbox health (M5) ──────────────────────────────────────────────────────────


@router.post("/mailboxes/{mailbox_id}/health/resume", response_model=ApiResponse[SenderMailboxResponse])
async def resume_sender_mailbox_health(
    mailbox_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SenderMailboxResponse]:
    """Lift a health pause after fixing its cause. Counting restarts now."""
    settings_service = EmailSenderSettingsService(db)
    mailbox = await settings_service.require_mailbox(user.organization_id, mailbox_id)
    await MailboxHealthService(db).resume(mailbox, actor=user)
    mailbox = await settings_service.require_mailbox(user.organization_id, mailbox_id)
    return ApiResponse(data=serialize_sender_mailbox(mailbox), message="Mailbox resumed.")


@router.post("/mailboxes/{mailbox_id}/health/check", response_model=ApiResponse[SenderMailboxResponse])
async def check_sender_mailbox_health(
    mailbox_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SenderMailboxResponse]:
    """Re-score the mailbox now instead of waiting for the hourly sweep."""
    settings_service = EmailSenderSettingsService(db)
    mailbox = await settings_service.require_mailbox(user.organization_id, mailbox_id)
    await MailboxHealthService(db).evaluate(mailbox)
    mailbox = await settings_service.require_mailbox(user.organization_id, mailbox_id)
    return ApiResponse(data=serialize_sender_mailbox(mailbox))
