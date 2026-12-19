import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.communication.models import Email


class EmailRepository:
    """Per-Lead outgoing Email rows (Communication domain). The Email
    Generation module only ever creates DRAFT rows on approval —
    transitioning a draft through SCHEDULED/SENDING/SENT/FAILED is the Email
    Sending module's job."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, email_id: uuid.UUID, organization_id: uuid.UUID) -> Email | None:
        return await self.db.scalar(
            select(Email)
            .options(selectinload(Email.events))
            .execution_options(populate_existing=True)
            .where(Email.id == email_id, Email.organization_id == organization_id)
        )

    async def get_by_tracking_pixel_id(self, tracking_pixel_id: str) -> Email | None:
        """No `organization_id` scoping — this is resolved from a public,
        unauthenticated pixel/click request; the tracking_pixel_id itself
        (an unguessable token, generated at send time) IS the tenant
        resolution, exactly like the unsubscribe token's `sub` claim."""
        return await self.db.scalar(select(Email).where(Email.tracking_pixel_id == tracking_pixel_id))

    async def get_by_external_message_id(self, external_message_id: str) -> Email | None:
        """Resolves a webhook payload's message reference back to the Email
        row — also unscoped by organization for the same reason as
        `get_by_tracking_pixel_id` (the caller is the sending provider, not
        an authenticated user)."""
        return await self.db.scalar(select(Email).where(Email.external_message_id == external_message_id))

    async def find_correspondence(self, prospect_email: str, org_recipient_email: str) -> Email | None:
        """Resolves BOTH the organization and the Lead for an inbound reply
        in one query: the most recent Email we sent FROM the address the
        reply arrived TO, and TO the address the reply arrived FROM. This
        is more reliable than a domain-routing table (which this schema
        doesn't have) — it's exactly how a real reply-in-thread works."""
        return await self.db.scalar(
            select(Email)
            .where(
                func.lower(Email.to_email) == prospect_email.lower(),
                func.lower(Email.from_email) == org_recipient_email.lower(),
            )
            .order_by(Email.created_at.desc())
            .limit(1)
        )

    async def get_latest_for_conversation(self, conversation_id: uuid.UUID) -> Email | None:
        """Threading fallback for the Inbox module: when an inbound reply's
        In-Reply-To header doesn't resolve, the most recent outgoing Email
        in the same conversation is the best available match."""
        return await self.db.scalar(
            select(Email)
            .where(Email.conversation_id == conversation_id)
            .order_by(Email.created_at.desc())
            .limit(1)
        )

    async def list_thread_message_ids(
        self, conversation_id: uuid.UUID, *, exclude_email_id: uuid.UUID | None = None
    ) -> list[str]:
        """Every provider `Message-ID` already dispatched in this thread,
        oldest first — the raw material for an outgoing send's `References`
        header (see `EmailSendingService._resolve_thread_headers`).

        Rows without an `external_message_id` are excluded because they never
        reached a provider (still a draft, or the send failed), so no mail
        client anywhere has ever seen that id and referencing it would break
        the chain rather than extend it."""
        query = (
            select(Email.external_message_id)
            .where(Email.conversation_id == conversation_id, Email.external_message_id.is_not(None))
            .order_by(Email.created_at.asc())
        )
        if exclude_email_id is not None:
            query = query.where(Email.id != exclude_email_id)
        return list(await self.db.scalars(query))

    async def find_by_thread_reference(self, message_ids: list[str]) -> Email | None:
        """Resolves an inbound reply's `In-Reply-To`/`References` header values
        back to the Email they answer — the most reliable attribution signal
        available, since these ids were minted by this system at send time.

        Unscoped by organization for the same reason as
        `get_by_external_message_id`: the caller is the inbound mail pipeline
        deciding *which* tenant a reply belongs to, so it cannot filter by an
        organization it has not yet determined. The match itself is the proof
        of tenancy — the id is a server-generated secret-length token, not
        anything the sender could forge into another tenant's thread."""
        if not message_ids:
            return None
        return await self.db.scalar(
            select(Email)
            .where(Email.external_message_id.in_(message_ids))
            .order_by(Email.created_at.desc())
            .limit(1)
        )

    async def get_for_update(self, email_id: uuid.UUID, organization_id: uuid.UUID) -> Email | None:
        """Row-locked read for the send path — guards against two concurrent
        requests (or a request racing the scheduler) double-sending the same
        DRAFT/SCHEDULED row."""
        return await self.db.scalar(
            select(Email)
            .where(Email.id == email_id, Email.organization_id == organization_id)
            .with_for_update()
        )

    async def create(self, *, organization_id: uuid.UUID, lead_id: uuid.UUID, **fields: Any) -> Email:
        email = Email(organization_id=organization_id, lead_id=lead_id, **fields)
        self.db.add(email)
        await self.db.flush()
        return email

    async def update(self, email: Email, changes: dict[str, Any], *, updated_by: uuid.UUID | None = None) -> Email:
        for field, value in changes.items():
            setattr(email, field, value)
        email.updated_by = updated_by
        await self.db.flush()
        return email

    async def list_for_lead(
        self, lead_id: uuid.UUID, organization_id: uuid.UUID, *, status: str | None = None
    ) -> list[Email]:
        conditions = [Email.lead_id == lead_id, Email.organization_id == organization_id]
        if status:
            conditions.append(Email.current_status == status)
        result = await self.db.scalars(
            select(Email).where(*conditions).order_by(Email.created_at.desc())
        )
        return list(result)

    # ─── Sending: suppression / limits / scheduling ────────────────────────────

    async def get_prior_hard_bounce(self, organization_id: uuid.UUID, to_email: str) -> Email | None:
        """Suppression check: any prior hard-bounced send to this address in
        this organization. `EmailEvent`/webhook processing (Email Tracking
        module) is what actually sets `current_status=BOUNCED` — this only
        reads it."""
        return await self.db.scalar(
            select(Email)
            .where(
                Email.organization_id == organization_id,
                func.lower(Email.to_email) == to_email.lower(),
                Email.current_status == "bounced",
            )
            .order_by(Email.created_at.desc())
            .limit(1)
        )

    async def count_sent_today(self, organization_id: uuid.UUID) -> int:
        """Daily send limit accounting — counts by `sent_at`, not
        `current_status`, so a SENT email that later progresses to
        DELIVERED/OPENED/CLICKED still counts toward the day it was
        actually dispatched."""
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.db.scalar(
            select(func.count(Email.id)).where(
                Email.organization_id == organization_id,
                Email.sent_at.isnot(None),
                Email.sent_at >= today_start,
            )
        ) or 0

    async def get_latest_for_lead_in_campaign(self, lead_id: uuid.UUID, campaign_id: uuid.UUID) -> Email | None:
        """The engagement-state read for the Campaigns module's conditional-
        skip logic (`{"skip_if": "opened"}`) — the most recent Email this
        lead received *within this campaign* (not any prior manual send),
        checked against `email_status_resolver.has_reached`."""
        from app.models.campaigns.models import CampaignLead

        return await self.db.scalar(
            select(Email)
            .join(CampaignLead, CampaignLead.id == Email.campaign_lead_id)
            .where(CampaignLead.campaign_id == campaign_id, Email.lead_id == lead_id)
            .order_by(Email.created_at.desc())
            .limit(1)
        )

    async def count_sent_today_for_campaign(self, campaign_id: uuid.UUID) -> int:
        """Campaign.daily_send_limit accounting — additive to (not a
        replacement for) the org-level `count_sent_today` check; both apply,
        whichever is stricter effectively wins at send time."""
        from app.models.campaigns.models import CampaignLead

        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.db.scalar(
            select(func.count(Email.id))
            .join(CampaignLead, CampaignLead.id == Email.campaign_lead_id)
            .where(
                CampaignLead.campaign_id == campaign_id,
                Email.sent_at.isnot(None),
                Email.sent_at >= today_start,
            )
        ) or 0

    # ─── Mailbox Daily Activity ────────────────────────────────────────────────
    #
    # Every send stamps the mailbox it actually went through into
    # `personalization_data.sender_mailbox_id` (see `EmailSendingService.
    # _attempt_send`), including sends that fell back to the org default. That
    # single stamp is what makes per-mailbox accounting possible without a
    # dedicated FK column — and it is why these reads filter on the JSONB key
    # rather than trying to re-derive "which mailbox would this have used".

    @staticmethod
    def _mailbox_filter(mailbox_id: uuid.UUID):
        return Email.personalization_data["sender_mailbox_id"].astext == str(mailbox_id)

    async def count_sent_today_for_mailbox(self, organization_id: uuid.UUID, mailbox_id: uuid.UUID) -> int:
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.db.scalar(
            select(func.count(Email.id)).where(
                Email.organization_id == organization_id,
                self._mailbox_filter(mailbox_id),
                Email.sent_at.isnot(None),
                Email.sent_at >= today_start,
            )
        ) or 0

    async def mailbox_activity_today(
        self, organization_id: uuid.UUID, mailbox_id: uuid.UUID
    ) -> dict[str, Any]:
        """One day's counters for a single mailbox.

        "Today" is deliberately split by field: dispatch counters (sent,
        replied, bounced) are keyed off `sent_at` so they describe what this
        mailbox *did* today, while queue counters (scheduled, processing,
        pending, failed) are point-in-time snapshots of the current backlog —
        a draft queued three days ago is still pending right now, and pinning
        it to today's date would report it as zero."""
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        mailbox = self._mailbox_filter(mailbox_id)
        org = Email.organization_id == organization_id

        async def _count_today(*conditions) -> int:
            return await self.db.scalar(
                select(func.count(Email.id)).where(org, mailbox, *conditions)
            ) or 0

        sent_today = await _count_today(Email.sent_at.isnot(None), Email.sent_at >= today_start)
        # `replied` has no Email status of its own — a reply is recorded on the
        # Lead/Conversation. The email-side signal the outbox already uses is
        # the lead reaching REPLIED, so count today's sends whose lead replied.
        from app.models.crm.models import Lead
        from app.services.lead_status_resolver import REPLIED_OR_LATER

        replied_today = await self.db.scalar(
            select(func.count(Email.id))
            .join(Lead, Lead.id == Email.lead_id)
            .where(
                org, mailbox,
                Email.sent_at.isnot(None), Email.sent_at >= today_start,
                Lead.status.in_(REPLIED_OR_LATER),
            )
        ) or 0
        bounced_today = await _count_today(
            Email.current_status == "bounced", Email.sent_at.isnot(None), Email.sent_at >= today_start
        )
        last_activity_at = await self.db.scalar(
            select(func.max(func.coalesce(Email.sent_at, Email.updated_at))).where(org, mailbox)
        )

        return {
            "sent_today": sent_today,
            "scheduled": await _count_today(Email.current_status == "scheduled"),
            "processing": await _count_today(Email.current_status == "sending"),
            "failed": await _count_today(Email.current_status == "failed"),
            "pending": await _count_today(Email.current_status == "draft"),
            "replied": replied_today,
            "bounced": bounced_today,
            "last_activity_at": last_activity_at,
        }

    async def list_due_scheduled(self, *, limit: int = 100) -> list[Email]:
        """The Celery beat scheduler's query, across all organizations —
        `FOR UPDATE SKIP LOCKED` so multiple workers can process the batch
        concurrently without double-sending the same row (see
        `models/ARCHITECTURE.md` §3, same pattern the docs already reserve
        for the CampaignLead scheduler)."""
        now = datetime.now(timezone.utc)
        result = await self.db.scalars(
            select(Email)
            .where(Email.current_status == "scheduled", Email.scheduled_at <= now)
            .order_by(Email.scheduled_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list(result)

    # ─── Outbox ─────────────────────────────────────────────────────────────────

    async def list_outbox(
        self,
        organization_id: uuid.UUID,
        *,
        status: list[str] | None = None,
        search: str | None = None,
        mailbox_id: uuid.UUID | None = None,
        campaign_id: uuid.UUID | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[Email], int]:
        conditions = [Email.organization_id == organization_id]
        if status:
            conditions.append(Email.current_status.in_(status))
        if mailbox_id is not None:
            conditions.append(self._mailbox_filter(mailbox_id))
        if campaign_id is not None:
            from app.models.campaigns.models import CampaignLead

            conditions.append(
                Email.campaign_lead_id.in_(select(CampaignLead.id).where(CampaignLead.campaign_id == campaign_id))
            )
        if search:
            like = f"%{search.strip().lower()}%"
            conditions.append(
                or_(func.lower(Email.subject).like(like), func.lower(Email.to_email).like(like))
            )

        total = await self.db.scalar(select(func.count(Email.id)).where(and_(*conditions))) or 0
        result = await self.db.scalars(
            select(Email)
            .options(selectinload(Email.lead))
            .where(and_(*conditions))
            .order_by(Email.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result), total
