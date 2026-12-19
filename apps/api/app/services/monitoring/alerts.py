"""
Monitoring alerts (M5): one in-app notification plus, for the alerts that
need someone to act, an email to the organization owner.

Callers decide *when* to alert (they track state transitions, so a mailbox
that stays paused alerts once); this only delivers. Email goes through the
transactional sender (`app.services.email_service`), never through an
outreach mailbox: an alert that a mailbox is broken must not depend on it.
Delivery failures are logged and swallowed, like every transactional email.
"""

import html
import uuid

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import NotFoundError
from app.models.enums import NotificationTypeEnum
from app.repositories.notification_repository import NotificationRepository
from app.services import email_service
from app.services.system_actor import resolve_org_owner

logger = structlog.get_logger(__name__)


class AlertService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.notifications = NotificationRepository(db)

    async def raise_alert(
        self,
        organization_id: uuid.UUID,
        *,
        notification_type: NotificationTypeEnum,
        title: str,
        body: str,
        action_path: str,
        entity_type: str | None = None,
        entity_id: uuid.UUID | None = None,
        recipient_id: uuid.UUID | None = None,
        send_email: bool = True,
    ) -> None:
        """`recipient_id` defaults to the org owner; the email always goes to
        the owner (plan §5.4)."""
        try:
            owner = await resolve_org_owner(self.db, organization_id)
        except NotFoundError:
            owner = None
        user_id = recipient_id or (owner.id if owner else None)
        if user_id is None:
            logger.warning("alert_without_recipient", organization_id=str(organization_id), title=title)
            return

        await self.notifications.create(
            organization_id=organization_id, user_id=user_id,
            notification_type=notification_type.value, title=title[:255], body=body,
            entity_type=entity_type, entity_id=entity_id, action_url=action_path,
        )
        await self.db.commit()
        logger.info("monitoring_alert", organization_id=str(organization_id), type=notification_type.value, title=title)

        if send_email and owner is not None and owner.email:
            url = f"{get_settings().frontend_url.rstrip('/')}{action_path}"
            await email_service.send_email(
                to=owner.email,
                subject=f"SalesPilot alert: {title}",
                html_body=email_service._wrapper(
                    preheader=body[:120], title=html.escape(title),
                    body_html=f"<p>{html.escape(body)}</p>", button_label="Open SalesPilot", button_url=url,
                ),
                text_body=f"{title}\n\n{body}\n\n{url}",
            )
