"""
Campaign-level monitoring (M5): the hard-bounce guard and the funnel broken
down by mailbox and by step.

**Bounce guard.** Once a campaign has had at least
`mailbox_pause_bounces_24h` hard bounces and they are more than
`campaign_pause_bounce_rate` of its sends, the campaign is paused and the
owner is told where the bounced leads came from (`Lead.source`): a bad
list is the usual cause, and the fix is upstream of the campaign. Resuming
is a normal Resume click.

`on_hard_bounce` is the single hook every hard bounce goes through (DSN
found by IMAP or provider webhook, via `EmailTrackingService._handle_bounce`).
It re-scores the sending mailbox at once (that is what makes "three bounces
pause the mailbox" immediate instead of waiting for the hourly sweep) and
then runs the campaign guard.
"""

import uuid
from datetime import datetime, timezone

import structlog
from sqlalchemy import case, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.campaigns.models import Campaign, CampaignLead, SequenceStep
from app.models.communication.models import Email, EmailEvent, Message
from app.models.crm.models import Lead
from app.models.enums import (
    AuditActionEnum, CampaignStatusEnum, EmailEventTypeEnum, NotificationTypeEnum, ReplyClassificationEnum,
)
from app.models.remaining_domains import Integration
from app.repositories.audit_log_repository import AuditLogRepository
from app.services.monitoring.alerts import AlertService

logger = structlog.get_logger(__name__)

_OPENED = ("opened", "clicked", "replied")
_INTERESTED = (ReplyClassificationEnum.INTERESTED.value, ReplyClassificationEnum.MEETING_REQUESTED.value)
_AUTO_PAUSE_KEY = "auto_paused"
_BASELINE_KEY = "bounce_baseline"


class CampaignHealthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.alerts = AlertService(db)
        self.audit_log = AuditLogRepository(db)

    # ─── Hard-bounce hook ───────────────────────────────────────────────────────

    async def on_hard_bounce(self, email: Email) -> None:
        from app.services.monitoring.mailbox_health import MailboxHealthService

        mailbox_id = (email.personalization_data or {}).get("sender_mailbox_id")
        if mailbox_id:
            try:
                await MailboxHealthService(self.db).evaluate_by_id(uuid.UUID(mailbox_id))
            except Exception as exc:  # noqa: BLE001 — monitoring must never break bounce ingestion
                logger.error("mailbox_health_on_bounce_failed", mailbox_id=mailbox_id, error=str(exc))
        if email.campaign_lead_id:
            campaign = await self.db.scalar(
                select(Campaign).join(CampaignLead, CampaignLead.campaign_id == Campaign.id)
                .where(CampaignLead.id == email.campaign_lead_id)
            )
            if campaign is not None:
                await self.check_bounce_rate(campaign)

    # ─── Bounce guard ───────────────────────────────────────────────────────────

    async def bounce_counts(self, campaign_id: uuid.UUID) -> tuple[int, int]:
        """(sent, hard-bounced) emails of this campaign, all time."""
        campaign_emails = (
            select(Email.id)
            .join(CampaignLead, CampaignLead.id == Email.campaign_lead_id)
            .where(CampaignLead.campaign_id == campaign_id, Email.sent_at.is_not(None))
        )
        sent = await self.db.scalar(select(func.count()).select_from(campaign_emails.subquery())) or 0
        bounced = await self.db.scalar(
            select(func.count(func.distinct(EmailEvent.email_id))).where(
                EmailEvent.email_id.in_(campaign_emails),
                EmailEvent.event_type == EmailEventTypeEnum.BOUNCED.value,
                func.coalesce(EmailEvent.metadata_["bounce_type"].astext, "hard") == "hard",
            )
        ) or 0
        return sent, bounced

    async def check_bounce_rate(self, campaign: Campaign) -> bool:
        """Pause the campaign when its hard bounces pass the limit. Returns
        True when it paused it."""
        if campaign.status != CampaignStatusEnum.ACTIVE.value:
            return False
        settings = get_settings()
        sent, bounced = await self.bounce_counts(campaign.id)
        # Counted from the last resume: the bounces that caused a pause must
        # not re-pause the campaign the moment it is resumed.
        baseline = (campaign.settings or {}).get(_BASELINE_KEY) or {}
        sent -= int(baseline.get("sent", 0))
        bounced -= int(baseline.get("bounced", 0))
        if sent <= 0 or bounced < settings.mailbox_pause_bounces_24h or bounced / sent <= settings.campaign_pause_bounce_rate:
            return False

        # One literal_column, so SELECT and GROUP BY are the same expression
        # (two bound "unknown" parameters would not be, to Postgres).
        source = func.coalesce(Lead.source, literal_column("'unknown'"))
        sources = await self.db.execute(
            select(source, func.count(func.distinct(Lead.id)))
            .join(Email, Email.lead_id == Lead.id)
            .join(EmailEvent, EmailEvent.email_id == Email.id)
            .join(CampaignLead, CampaignLead.id == Email.campaign_lead_id)
            .where(
                CampaignLead.campaign_id == campaign.id,
                EmailEvent.event_type == EmailEventTypeEnum.BOUNCED.value,
            )
            .group_by(source)
            .order_by(func.count(func.distinct(Lead.id)).desc())
        )
        source_text = ", ".join(f"{source} ({count})" for source, count in sources.all()) or "unknown"
        rate = bounced / sent
        reason = f"{bounced} hard bounces from {sent} sends ({rate:.1%})"
        campaign.status = CampaignStatusEnum.PAUSED.value
        campaign.settings = {
            **(campaign.settings or {}),
            _AUTO_PAUSE_KEY: {"reason": reason, "at": datetime.now(timezone.utc).isoformat(), "lead_sources": source_text},
        }
        await self.audit_log.record(
            organization_id=campaign.organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.UPDATE, resource_type="campaign", resource_id=campaign.id,
            changes={"event": "campaign_auto_paused_bounces", "reason": reason, "lead_sources": source_text},
        )
        await self.db.commit()
        await self.alerts.raise_alert(
            campaign.organization_id, notification_type=NotificationTypeEnum.BOUNCE_SPIKE,
            title=f"Campaign paused: {campaign.name}",
            body=f"'{campaign.name}' was paused after {reason}. The bounced leads came from: {source_text}. "
            "Clean or re-verify that list before resuming.",
            action_path=f"/campaigns/{campaign.id}", entity_type="campaign", entity_id=campaign.id,
            recipient_id=campaign.owner_id,
        )
        return True

    # ─── Funnel by mailbox / by step ───────────────────────────────────────────

    async def funnel_by_mailbox(self, campaign: Campaign) -> list[dict]:
        """One row per mailbox the campaign's leads are pinned to (plus
        "not sent yet"): enrolled -> sent -> opened -> replied -> interested
        -> meeting booked, and bounced / unsubscribed."""
        lead_rows = await self.db.execute(
            select(
                CampaignLead.assigned_mailbox_id,
                func.count(CampaignLead.id),
                func.sum(case((CampaignLead.status.in_(("replied", "meeting_booked")), 1), else_=0)),
                func.sum(case((CampaignLead.status == "meeting_booked", 1), else_=0)),
                func.sum(case((CampaignLead.status == "opted_out", 1), else_=0)),
            )
            .where(CampaignLead.campaign_id == campaign.id)
            .group_by(CampaignLead.assigned_mailbox_id)
        )
        mailbox_key = Email.personalization_data["sender_mailbox_id"].astext
        email_rows = await self.db.execute(
            select(
                mailbox_key,
                func.count(Email.id),
                func.sum(case((Email.current_status.in_(_OPENED), 1), else_=0)),
                # From the emails, not the lead status: a hard bounce
                # suppresses the lead and moves it on.
                func.sum(case((Email.current_status == "bounced", 1), else_=0)),
            )
            .join(CampaignLead, CampaignLead.id == Email.campaign_lead_id)
            .where(CampaignLead.campaign_id == campaign.id, Email.sent_at.is_not(None))
            .group_by(mailbox_key)
        )
        interested_rows = await self.db.execute(
            select(CampaignLead.assigned_mailbox_id, func.count(func.distinct(Message.lead_id)))
            .join(Message, Message.lead_id == CampaignLead.lead_id)
            .join(Email, Email.id == Message.in_reply_to_email_id)
            .where(
                CampaignLead.campaign_id == campaign.id, Email.campaign_lead_id == CampaignLead.id,
                Message.reply_classification.in_(_INTERESTED),
            )
            .group_by(CampaignLead.assigned_mailbox_id)
        )
        sent_by_mailbox = {
            key: (sent, int(opened or 0), int(bounced or 0)) for key, sent, opened, bounced in email_rows.all()
        }
        interested = {str(key) if key else None: count for key, count in interested_rows.all()}

        rows: list[dict] = []
        raw = lead_rows.all()
        mailbox_ids = [key for key, *_rest in raw if key is not None]
        labels = {}
        if mailbox_ids:
            for mailbox in await self.db.scalars(select(Integration).where(Integration.id.in_(mailbox_ids))):
                labels[mailbox.id] = mailbox.external_account_email or mailbox.name
        for key, enrolled, replied, meetings, opted_out in raw:
            key_text = str(key) if key else None
            sent, opened, bounced = sent_by_mailbox.get(key_text, (0, 0, 0))
            rows.append(
                {
                    "mailbox_id": key_text,
                    "mailbox_label": labels.get(key, "Removed mailbox") if key else "Not sent yet",
                    "enrolled": enrolled, "sent": sent, "opened": opened,
                    "replied": int(replied or 0), "interested": interested.get(key_text, 0),
                    "meeting_booked": int(meetings or 0), "bounced": bounced,
                    "unsubscribed": int(opted_out or 0),
                }
            )
        rows.sort(key=lambda row: (row["mailbox_id"] is None, row["mailbox_label"]))
        return rows

    async def funnel_by_step(self, campaign: Campaign) -> list[dict]:
        email_rows = await self.db.execute(
            select(
                SequenceStep.id, SequenceStep.step_order,
                func.count(Email.id),
                func.sum(case((Email.current_status.in_(_OPENED), 1), else_=0)),
                func.sum(case((Email.current_status == "bounced", 1), else_=0)),
            )
            .join(Email, Email.sequence_step_id == SequenceStep.id)
            .join(CampaignLead, CampaignLead.id == Email.campaign_lead_id)
            .where(CampaignLead.campaign_id == campaign.id, Email.sent_at.is_not(None))
            .group_by(SequenceStep.id, SequenceStep.step_order)
        )
        reply_rows = await self.db.execute(
            select(
                Email.sequence_step_id,
                func.sum(case((Message.kind.in_(("reply", "unsubscribe")), 1), else_=0)),
                func.sum(case((Message.kind == "unsubscribe", 1), else_=0)),
            )
            .join(Email, Email.id == Message.in_reply_to_email_id)
            .join(CampaignLead, CampaignLead.id == Email.campaign_lead_id)
            .where(CampaignLead.campaign_id == campaign.id)
            .group_by(Email.sequence_step_id)
        )
        replies = {step_id: (int(r or 0), int(u or 0)) for step_id, r, u in reply_rows.all()}
        rows = []
        for step_id, step_order, sent, opened, bounced in email_rows.all():
            replied, unsubscribed = replies.get(step_id, (0, 0))
            rows.append(
                {
                    "step_id": str(step_id), "step_order": step_order, "sent": sent, "opened": int(opened or 0),
                    "replied": replied, "bounced": int(bounced or 0), "unsubscribed": unsubscribed,
                }
            )
        rows.sort(key=lambda row: row["step_order"])
        return rows


async def reset_bounce_guard(db: AsyncSession, campaign: Campaign) -> dict:
    """Called on activate/resume: clears the auto-pause note and starts the
    bounce count afresh. Returns the new settings dict (caller saves it)."""
    sent, bounced = await CampaignHealthService(db).bounce_counts(campaign.id)
    settings = dict(campaign.settings or {})
    settings.pop(_AUTO_PAUSE_KEY, None)
    settings[_BASELINE_KEY] = {"sent": sent, "bounced": bounced}
    return settings


def auto_pause_info(campaign: Campaign) -> dict | None:
    value = (campaign.settings or {}).get(_AUTO_PAUSE_KEY)
    return dict(value) if isinstance(value, dict) else None
