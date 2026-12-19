"""
Communication -> Unified Inbox actions: reply from the app, done / snooze /
reopen, and linking an unmatched thread to the right lead.

Replying never re-implements sending. It composes an ordinary `Email` and
sends it through `EmailSendingService` like every other send, so suppression,
mailbox limits, threading headers and the conversation counters behave
exactly as they do everywhere else. What this module adds is the inbox
meaning of a reply: it goes out from the mailbox the thread already uses, it
names the prospect's last message as its parent, it isn't tracked, it clears
"needs reply", and it pauses any automated sequence still running for that
lead (a person has taken over).
"""

import re
import uuid
from datetime import datetime, timezone

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import NotFoundError, ValidationError
from app.models.campaigns.models import CampaignLead
from app.models.communication.models import Conversation, Email, Message
from app.models.enums import (
    ActivityTypeEnum,
    AuditActionEnum,
    CampaignLeadStatusEnum,
    MessageKindEnum,
)
from app.models.identity.models import User
from app.repositories.activity_repository import ActivityRepository
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.lead_repository import LeadRepository
from app.services.email.email_sending_service import EmailSendingService

logger = structlog.get_logger(__name__)

_PROSPECT_KINDS = (MessageKindEnum.REPLY.value, MessageKindEnum.UNSUBSCRIBE.value, MessageKindEnum.UNMATCHED.value)
_ACTIVE_CAMPAIGN_LEAD = (CampaignLeadStatusEnum.ENROLLED.value, CampaignLeadStatusEnum.IN_PROGRESS.value)
_RE_PREFIX = re.compile(r"^\s*((re|aw|sv|antw)\s*:\s*)+", re.IGNORECASE)

CONVERSATION_STATUSES = ("open", "done", "snoozed")


def reply_subject(subject: str | None) -> str:
    base = _RE_PREFIX.sub("", subject or "").strip()
    return f"Re: {base}" if base else "Re:"


class InboxActionsService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.conversations = ConversationRepository(db)
        self.leads = LeadRepository(db)
        self.activities = ActivityRepository(db)
        self.audit_log = AuditLogRepository(db)

    async def _require(self, organization_id: uuid.UUID, conversation_id: uuid.UUID) -> Conversation:
        conversation = await self.conversations.get_by_id(conversation_id, organization_id)
        if conversation is None:
            raise NotFoundError("Conversation not found.")
        return conversation

    # ─── Reply ──────────────────────────────────────────────────────────────────

    async def reply(
        self, organization_id: uuid.UUID, conversation_id: uuid.UUID, *,
        body_html: str, body_text: str | None, actor: User,
    ) -> Email:
        conversation = await self._require(organization_id, conversation_id)
        lead = conversation.lead
        if lead is None:
            raise NotFoundError("Lead not found.")

        last_inbound = max(
            (m for m in conversation.messages if m.kind in _PROSPECT_KINDS),
            key=lambda m: m.received_at, default=None,
        )
        last_outbound = max(
            (e for e in conversation.emails if e.external_message_id),
            key=lambda e: e.sent_at or e.created_at, default=None,
        )
        to_email = (last_inbound.from_email if last_inbound else None) or lead.email
        if not to_email:
            raise ValidationError("There is no address to reply to in this conversation.")

        mailbox_id = conversation.mailbox_id or (last_inbound.mailbox_id if last_inbound else None)
        if mailbox_id is None and last_outbound is not None:
            pinned = (last_outbound.personalization_data or {}).get("sender_mailbox_id")
            mailbox_id = uuid.UUID(pinned) if pinned else None

        subject_source = (
            (last_inbound.subject if last_inbound else None)
            or (last_outbound.subject if last_outbound else None)
            or conversation.subject
        )

        sending = EmailSendingService(self.db)
        draft = await sending.compose(
            organization_id, lead.id, subject=reply_subject(subject_source),
            body_html=body_html, body_text=body_text, to_email=to_email, to_name=None, reply_to=None,
            sender_mailbox_id=mailbox_id, template_id=None, send_now=False, actor=actor,
        )
        # Part of this thread (so threading headers name the prospect's last
        # message), marked as a person's reply, and not tracked: a pixel or a
        # rewritten link in a one-to-one reply adds spam signals and nothing
        # else.
        draft.conversation_id = conversation.id
        draft.source = "manual_reply"
        draft.is_open_tracked = False
        draft.is_click_tracked = False
        if last_outbound is not None and last_outbound.campaign_lead_id:
            draft.campaign_lead_id = None  # a manual reply is not a sequence step
        await self.db.commit()

        sent = await sending.send_now(organization_id, draft.id, actor=actor)

        if sent.current_status == "sent":
            paused = await self._pause_sequences(organization_id, lead.id)
            await self.audit_log.record(
                organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.CREATE, resource_type="email", resource_id=sent.id,
                changes={
                    "event": "inbox_reply_sent", "conversation_id": str(conversation.id),
                    "paused_campaign_leads": paused,
                },
            )
            await self.db.commit()
        return sent

    async def _pause_sequences(self, organization_id: uuid.UUID, lead_id: uuid.UUID) -> int:
        """Once a person answers by hand, no automated follow-up may land on
        top of that conversation. Paused, not completed: the operator can
        resume the sequence if the conversation goes quiet again."""
        rows = list(await self.db.scalars(
            select(CampaignLead).where(
                CampaignLead.organization_id == organization_id,
                CampaignLead.lead_id == lead_id,
                CampaignLead.status.in_(_ACTIVE_CAMPAIGN_LEAD),
            )
        ))
        for row in rows:
            row.status = CampaignLeadStatusEnum.PAUSED.value
        if rows:
            await self.activities.record(
                organization_id=organization_id, lead_id=lead_id, actor_id=None,
                activity_type=ActivityTypeEnum.BULK_ACTION,
                summary=f"Sequence paused in {len(rows)} campaign(s): replied manually from the inbox",
            )
        await self.db.flush()
        return len(rows)

    # ─── Status ─────────────────────────────────────────────────────────────────

    async def set_status(
        self, organization_id: uuid.UUID, conversation_id: uuid.UUID, *,
        status: str, snoozed_until: datetime | None, actor: User,
    ) -> Conversation:
        if status not in CONVERSATION_STATUSES:
            raise ValidationError(f"Status must be one of: {', '.join(CONVERSATION_STATUSES)}.")
        conversation = await self._require(organization_id, conversation_id)
        if status == "snoozed":
            if snoozed_until is None:
                raise ValidationError("snoozed_until is required to snooze a conversation.")
            if snoozed_until.tzinfo is None:
                snoozed_until = snoozed_until.replace(tzinfo=timezone.utc)
            if snoozed_until <= datetime.now(timezone.utc):
                raise ValidationError("snoozed_until must be in the future.")
            conversation.snoozed_until = snoozed_until
        else:
            conversation.snoozed_until = None
        if status == "done":
            conversation.needs_reply = False
        conversation.status = status
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="conversation", resource_id=conversation.id,
            changes={"event": "conversation_status_changed", "status": status},
        )
        await self.db.commit()
        return await self._require(organization_id, conversation_id)

    # ─── Link an unmatched thread to a lead ─────────────────────────────────────

    async def link_lead(
        self, organization_id: uuid.UUID, conversation_id: uuid.UUID, *, lead_id: uuid.UUID, actor: User,
    ) -> Conversation:
        """Moves a thread from the placeholder lead it was filed under (an
        unknown sender) to the real lead. Its messages become ordinary
        replies, and the placeholder is archived when nothing else uses it.
        Existing leads are never deleted."""
        conversation = await self._require(organization_id, conversation_id)
        target = await self.leads.get_by_id(lead_id, organization_id)
        if target is None:
            raise NotFoundError("Lead not found.")
        previous_lead_id = conversation.lead_id
        if previous_lead_id == target.id:
            return conversation

        await self.db.execute(
            update(Message).where(Message.conversation_id == conversation.id).values(lead_id=target.id)
        )
        await self.db.execute(
            update(Message)
            .where(Message.conversation_id == conversation.id, Message.kind == MessageKindEnum.UNMATCHED.value)
            .values(kind=MessageKindEnum.REPLY.value, reply_classification=None, ai_suggested_action=None)
        )
        await self.db.execute(
            update(Email).where(Email.conversation_id == conversation.id).values(lead_id=target.id)
        )
        conversation.lead_id = target.id

        previous = await self.leads.get_by_id(previous_lead_id, organization_id)
        archived_placeholder = False
        if previous is not None and previous.source == "inbound_reply":
            other_threads = await self.db.scalar(
                select(Conversation.id).where(
                    Conversation.lead_id == previous.id, Conversation.id != conversation.id
                ).limit(1)
            )
            if other_threads is None and not previous.is_archived:
                previous.is_archived = True
                archived_placeholder = True

        await self.activities.record(
            organization_id=organization_id, lead_id=target.id, actor_id=actor.id,
            activity_type=ActivityTypeEnum.EMAIL_REPLIED,
            summary=f"Inbox conversation linked to {target.full_name}",
            entity_type="conversation", entity_id=conversation.id,
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="conversation", resource_id=conversation.id,
            changes={
                "event": "conversation_linked_to_lead", "from_lead_id": str(previous_lead_id),
                "to_lead_id": str(target.id), "placeholder_archived": archived_placeholder,
            },
        )
        await self.db.commit()
        self.db.expire_all()
        return await self._require(organization_id, conversation_id)
