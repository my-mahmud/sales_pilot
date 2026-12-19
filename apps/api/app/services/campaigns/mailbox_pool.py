"""
Campaign mailbox pool (M4 safe sending).

Which mailbox sends a campaign's next email:

1. **Sticky.** A lead that already has `assigned_mailbox_id` always uses it,
   so its follow-ups thread under the first email and its reply lands in the
   inbox that sent it. The assignment is never changed; if that mailbox is
   full today the lead waits for tomorrow, and if it is paused the lead is
   held. (Only a deleted mailbox, which nulls the column, frees the lead.)
2. **New lead.** Picked from the campaign's pool (`campaign_mailboxes`): the
   mailbox with spare capacity today that is furthest below its weighted
   share of the campaign's leads. That is deterministic, so two mailboxes of
   equal weight split leads evenly instead of by coin flip.
3. **No pool.** `Campaign.sender_mailbox_id` is the one-mailbox pool, which
   is how campaigns made before M4 keep working; with neither, nothing is
   pinned and the send engine uses the org default as before.

Capacity is `effective_daily_limit` (own limit, lowered by ramp-up) minus
what the mailbox sent today across every campaign and manual send. A full
mailbox defers the email to tomorrow; it is never a failure.

Pacing is a per-mailbox reservation, `config.next_send_at`, taken in one
compare-and-set UPDATE so two workers cannot both send from a mailbox
inside the gap. Each reservation pushes the next free slot a random
2-8 minutes ahead (`Settings.campaign_pacing_*`).
"""

import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import ValidationError
from app.models.campaigns.models import Campaign, CampaignLead, CampaignMailbox
from app.models.remaining_domains import Integration
from app.repositories.email_repository import EmailRepository
from app.repositories.integration_repository import IntegrationRepository
from app.services.email.mailbox_ramp_up import effective_daily_limit
from app.services.monitoring.mailbox_health import is_health_paused

_SMTP = "smtp"
MAX_WEIGHT = 10


@dataclass(frozen=True)
class PoolEntry:
    mailbox: Integration
    weight: int


@dataclass(frozen=True)
class MailboxChoice:
    """`mailbox` is None with outcome "no_pool" (use the org default),
    "full" (every candidate is at today's cap: defer to tomorrow),
    "paused" (the lead's own mailbox is switched off: hold the lead) or
    "health_paused" (the health check paused it: wait for a person to
    resume it, checking back hourly)."""

    mailbox: Integration | None
    outcome: str  # "sticky" | "assigned" | "no_pool" | "full" | "paused" | "health_paused"


class MailboxPoolService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.integrations = IntegrationRepository(db)
        self.emails = EmailRepository(db)

    # ─── Pool read / write ──────────────────────────────────────────────────────

    async def pool_rows(self, campaign_id: uuid.UUID) -> list[tuple[CampaignMailbox, Integration]]:
        rows = await self.db.execute(
            select(CampaignMailbox, Integration)
            .join(Integration, Integration.id == CampaignMailbox.mailbox_id)
            .where(
                CampaignMailbox.campaign_id == campaign_id,
                CampaignMailbox.deleted_at.is_(None),
                Integration.deleted_at.is_(None),
                Integration.integration_type == _SMTP,
            )
            .order_by(CampaignMailbox.created_at, CampaignMailbox.id)
        )
        return [(row, mailbox) for row, mailbox in rows.all()]

    async def pool(self, campaign: Campaign) -> list[PoolEntry]:
        """The campaign's sending mailboxes, active or not. Falls back to
        `sender_mailbox_id` as a one-mailbox pool."""
        entries = [PoolEntry(mailbox, max(row.weight, 1)) for row, mailbox in await self.pool_rows(campaign.id)]
        if entries:
            return entries
        if campaign.sender_mailbox_id is not None:
            mailbox = await self.integrations.get_by_id(campaign.sender_mailbox_id, campaign.organization_id)
            if mailbox is not None and mailbox.integration_type == _SMTP:
                return [PoolEntry(mailbox, 1)]
        return []

    async def replace_pool(
        self, campaign: Campaign, entries: list[tuple[uuid.UUID, int]], *, actor_id: uuid.UUID | None
    ) -> None:
        """Replace the pool. Leads already pinned to a mailbox that is
        removed here stay pinned to it: stickiness beats the pool."""
        seen: set[uuid.UUID] = set()
        for mailbox_id, weight in entries:
            if mailbox_id in seen:
                raise ValidationError("A mailbox can be in the pool only once.", errors={"mailboxes": ["Duplicate mailbox."]})
            seen.add(mailbox_id)
            if not 1 <= weight <= MAX_WEIGHT:
                raise ValidationError(
                    f"Weight must be between 1 and {MAX_WEIGHT}.", errors={"mailboxes": ["Invalid weight."]}
                )
            mailbox = await self.integrations.get_by_id(mailbox_id, campaign.organization_id)
            if mailbox is None or mailbox.integration_type != _SMTP:
                raise ValidationError("Sender mailbox not found.", errors={"mailboxes": [f"Unknown mailbox {mailbox_id}."]})

        await self.db.execute(delete(CampaignMailbox).where(CampaignMailbox.campaign_id == campaign.id))
        for mailbox_id, weight in entries:
            self.db.add(
                CampaignMailbox(
                    organization_id=campaign.organization_id, campaign_id=campaign.id, mailbox_id=mailbox_id,
                    weight=weight, created_by=actor_id, updated_by=actor_id,
                )
            )
        await self.db.flush()

    # ─── Capacity ───────────────────────────────────────────────────────────────

    async def sent_today(self, mailbox: Integration) -> int:
        return await self.emails.count_sent_today_for_mailbox(mailbox.organization_id, mailbox.id)

    async def remaining_today(self, mailbox: Integration) -> int:
        return max(effective_daily_limit(mailbox) - await self.sent_today(mailbox), 0)

    async def assigned_counts(self, campaign_id: uuid.UUID) -> dict[uuid.UUID, int]:
        rows = await self.db.execute(
            select(CampaignLead.assigned_mailbox_id, func.count(CampaignLead.id))
            .where(CampaignLead.campaign_id == campaign_id, CampaignLead.assigned_mailbox_id.is_not(None))
            .group_by(CampaignLead.assigned_mailbox_id)
        )
        return dict(rows.all())

    # ─── Choice ─────────────────────────────────────────────────────────────────

    async def choose(self, campaign: Campaign, campaign_lead: CampaignLead) -> MailboxChoice:
        if campaign_lead.assigned_mailbox_id is not None:
            mailbox = await self.integrations.get_by_id(campaign_lead.assigned_mailbox_id, campaign.organization_id)
            if mailbox is not None:
                if not mailbox.is_active:
                    return MailboxChoice(None, "paused")
                if is_health_paused(mailbox):
                    return MailboxChoice(None, "health_paused")
                if await self.remaining_today(mailbox) <= 0:
                    return MailboxChoice(None, "full")
                return MailboxChoice(mailbox, "sticky")
            # The mailbox was deleted outright: the only case a lead moves.

        pool = await self.pool(campaign)
        candidates = [e for e in pool if e.mailbox.is_active and not is_health_paused(e.mailbox)]
        if not candidates:
            if any(e.mailbox.is_active and is_health_paused(e.mailbox) for e in pool):
                return MailboxChoice(None, "health_paused")
            return MailboxChoice(None, "no_pool")

        assigned = await self.assigned_counts(campaign.id)
        best: tuple[float, int, PoolEntry] | None = None
        for index, entry in enumerate(candidates):
            if await self.remaining_today(entry.mailbox) <= 0:
                continue
            load = assigned.get(entry.mailbox.id, 0) / entry.weight
            if best is None or (load, index) < (best[0], best[1]):
                best = (load, index, entry)
        if best is None:
            return MailboxChoice(None, "full")
        return MailboxChoice(best[2].mailbox, "assigned")

    # ─── Pacing ─────────────────────────────────────────────────────────────────

    async def reserve_send_slot(self, mailbox_id: uuid.UUID) -> datetime | None:
        """Take this mailbox's next send slot. Returns None when the slot was
        taken (send now), else when the mailbox is free again.

        One UPDATE with the condition in its WHERE clause is the
        compare-and-set: of two workers racing for the same mailbox, exactly
        one matches the row. `||` merges the key into `config` without
        rewriting the rest of it."""
        settings = get_settings()
        low = max(settings.campaign_pacing_min_seconds, 0)
        high = max(settings.campaign_pacing_max_seconds, low)
        if high == 0:
            return None
        now = datetime.now(timezone.utc)
        next_free = now + timedelta(seconds=random.randint(low, high))
        taken = await self.db.scalar(
            text(
                """
                UPDATE integrations
                SET config = COALESCE(config, '{}'::jsonb) || jsonb_build_object('next_send_at', CAST(:next_free AS text))
                WHERE id = :mailbox_id
                  AND (config ->> 'next_send_at' IS NULL OR CAST(config ->> 'next_send_at' AS timestamptz) <= :now)
                RETURNING id
                """
            ),
            {"mailbox_id": mailbox_id, "next_free": next_free.isoformat(), "now": now},
        )
        if taken is not None:
            return None
        current = await self.db.scalar(
            text("SELECT CAST(config ->> 'next_send_at' AS timestamptz) FROM integrations WHERE id = :mailbox_id"),
            {"mailbox_id": mailbox_id},
        )
        return current or now
