"""
Communication -> Interested-Reply Automation.

The bridge between "the AI decided this prospect is interested" and "a real,
personalized meeting proposal is in their inbox". Runs entirely in a Celery
worker (`inbox.process_interested_reply`), so it works with SalesPilot
closed.

The sequence is deliberately ordered so that nothing is ever claimed to have
happened that did not:

    classification is interested/meeting_requested
        -> campaign opted into autonomous replies?      (else: draft only)
        -> owner has a live Google Calendar?            (else: stop, flag it)
        -> read REAL free/busy from that calendar       (never synthesized)
        -> Meeting row created, status PROPOSED         (never CONFIRMED here)
        -> AI writes the reply from the prospect's own words + those slots
        -> send through the normal EmailSendingService  (same suppression,
           limits, threading and tracking as any other send)
        -> CRM activity recorded for what actually occurred

Two things this deliberately does NOT do. It never books a calendar event —
a meeting becomes CONFIRMED only when the prospect picks a slot through the
public booking page (`MeetingService.confirm_slot`), which is the only point
a human has actually agreed to a time. And it never invents availability: if
the calendar is not connected, the automation stops and says so rather than
proposing times it cannot honour.
"""

import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import (
    CalendarNotConnectedError,
    CalendarProviderError,
    EmailSendError,
    NotFoundError,
    RecipientSuppressedError,
    ValidationError,
)
from app.models.ai.models import AIJob
from app.models.campaigns.models import Campaign, CampaignLead
from app.models.communication.models import Message
from app.models.enums import (
    ActivityTypeEnum,
    AIAgentTypeEnum,
    AIJobStatusEnum,
    AuditActionEnum,
    ReplyClassificationEnum,
)
from app.repositories.activity_repository import ActivityRepository
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.email_repository import EmailRepository
from app.repositories.lead_repository import LeadRepository
from app.repositories.message_repository import MessageRepository
from app.repositories.organization_repository import OrganizationRepository
from app.services.ai.ai_job_service import AIJobService
from app.services.communication.meeting_service import MeetingService
from app.services.system_actor import resolve_org_owner

logger = structlog.get_logger(__name__)

AUTOMATION_CLASSIFICATIONS = {
    ReplyClassificationEnum.INTERESTED,
    ReplyClassificationEnum.MEETING_REQUESTED,
}

_TERMINAL_JOB_STATUSES = {AIJobStatusEnum.COMPLETED, AIJobStatusEnum.FAILED, AIJobStatusEnum.CANCELLED}
_DEFAULT_MEETING_MINUTES = 30
_SLOT_COUNT = 3


class ReplyAutomationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.messages = MessageRepository(db)
        self.leads = LeadRepository(db)
        self.emails = EmailRepository(db)
        self.organizations = OrganizationRepository(db)
        self.activities = ActivityRepository(db)
        self.audit_log = AuditLogRepository(db)
        self.meetings = MeetingService(db)
        self.ai_job_service = AIJobService(db)

    async def handle_interested_reply(self, organization_id: uuid.UUID, message_id: uuid.UUID) -> None:
        message = await self.messages.get_by_id(message_id, organization_id)
        if message is None:
            return
        try:
            classification = ReplyClassificationEnum(message.reply_classification)
        except (ValueError, TypeError):
            return
        if classification not in AUTOMATION_CLASSIFICATIONS:
            return

        lead = await self.leads.get_by_id(message.lead_id, organization_id)
        if lead is None or not lead.email:
            return

        try:
            actor = await resolve_org_owner(self.db, organization_id)
        except NotFoundError:
            return

        original_email = (
            await self.emails.get_by_id(message.in_reply_to_email_id, organization_id)
            if message.in_reply_to_email_id else None
        )
        campaign = await self._resolve_campaign(original_email)
        is_autonomous = bool(campaign is not None and campaign.autonomous_replies)

        owner_id = lead.owner_id or actor.id

        # Real availability, or nothing. A "not connected" calendar ends the
        # automation with a visible reason — proposing invented times would
        # book the rep into slots they may not have.
        try:
            meeting = await self.meetings.create_meeting(
                organization_id, lead.id, owner_id,
                title=f"Intro call with {lead.full_name}",
                duration_minutes=_DEFAULT_MEETING_MINUTES,
                actor=actor,
                description="Auto-proposed after the prospect replied with interest.",
                source_message_id=message.id,
            )
            meeting, booking_url = await self.meetings.propose_times(
                organization_id, meeting.id, slot_count=_SLOT_COUNT, actor=actor
            )
        except CalendarNotConnectedError:
            await self._record_blocked(
                organization_id, lead, message,
                reason="calendar_not_connected",
                summary="Prospect replied with interest, but no Google Calendar is connected — "
                        "connect one to let SalesPilot propose times automatically.",
            )
            return
        except (CalendarProviderError, ValidationError) as exc:
            await self._record_blocked(
                organization_id, lead, message,
                reason="calendar_unavailable",
                summary=f"Prospect replied with interest, but calendar availability could not be read: {exc}",
            )
            return

        organization = await self.organizations.get_by_id(organization_id)
        tz_name = (organization.timezone if organization else None) or "UTC"
        drafted = await self._generate_reply_email(
            organization_id=organization_id, lead=lead, message=message,
            original_email=original_email, classification=classification,
            meeting=meeting, booking_url=booking_url, tz_name=tz_name,
            sender_name=actor.full_name,
        )
        if drafted is None:
            await self._record_blocked(
                organization_id, lead, message,
                reason="generation_failed",
                summary="Prospect replied with interest, but the meeting reply could not be generated — "
                        "propose times manually.",
            )
            return

        from app.services.email.email_sending_service import EmailSendingService

        sending = EmailSendingService(self.db)
        # Reply in the SAME thread as the email being answered, so the
        # prospect sees one conversation and any further reply threads back
        # onto this one too.
        email = await sending.compose(
            organization_id, lead.id,
            subject=drafted["subject"], body_html=drafted["body_html"], body_text=drafted.get("body_text"),
            to_email=lead.email, to_name=lead.full_name,
            reply_to=original_email.reply_to if original_email else None,
            sender_mailbox_id=self._mailbox_of(original_email),
            template_id=None,
            send_now=False,
            actor=actor,
        )
        if original_email is not None:
            # Same thread, and same sender identity as the email being
            # answered. `compose` falls back to the acting user's own login
            # address when no mailbox is stamped on the row (an org sending
            # through the platform SMTP fallback), which would make the reply
            # arrive from a different address than the original — breaking
            # threading for the prospect and landing their next reply in a
            # mailbox this system does not poll.
            if original_email.conversation_id:
                email.conversation_id = original_email.conversation_id
            email.from_email = original_email.from_email
            email.from_name = original_email.from_name
            await self.db.flush()
            await self.db.commit()

        if not is_autonomous:
            # Left as a DRAFT on purpose: this campaign has not opted into
            # unattended outbound mail, so a human approves it in the outbox.
            await self.activities.record(
                organization_id=organization_id, lead_id=lead.id, actor_id=None,
                activity_type=ActivityTypeEnum.AI_EMAIL_GENERATED,
                summary=f"AI drafted a meeting proposal for {lead.full_name} — awaiting approval.",
            )
            await self.audit_log.record(
                organization_id=organization_id, actor_id=None, actor_email=None,
                action=AuditActionEnum.CREATE, resource_type="email", resource_id=email.id,
                changes={"event": "reply_automation_drafted", "message_id": str(message.id)},
            )
            await self.db.commit()
            return

        try:
            await sending.send_now(organization_id, email.id, actor=actor)
        except (EmailSendError, RecipientSuppressedError, ValidationError) as exc:
            logger.warning(
                "reply_automation_send_failed",
                organization_id=str(organization_id), message_id=str(message.id), error=str(exc),
            )
            return  # the Email row already carries the failure reason and shows in the outbox

        await self.activities.record(
            organization_id=organization_id, lead_id=lead.id, actor_id=None,
            activity_type=ActivityTypeEnum.MEETING_PROPOSED,
            summary=f"AI sent {lead.full_name} a meeting proposal with {len(meeting.proposed_times or [])} times.",
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.UPDATE, resource_type="email", resource_id=email.id,
            changes={
                "event": "reply_automation_sent",
                "message_id": str(message.id), "meeting_id": str(meeting.id),
                "classification": classification.value,
            },
        )
        await self.db.commit()

    # ─── Helpers ────────────────────────────────────────────────────────────────

    async def _resolve_campaign(self, original_email) -> Campaign | None:
        if original_email is None or not original_email.campaign_lead_id:
            return None
        return await self.db.scalar(
            select(Campaign)
            .join(CampaignLead, CampaignLead.campaign_id == Campaign.id)
            .where(CampaignLead.id == original_email.campaign_lead_id)
        )

    @staticmethod
    def _mailbox_of(original_email) -> uuid.UUID | None:
        """Reply from the same mailbox the original went out of — replying
        from a different address would break the thread for the prospect and
        strand their next reply in a mailbox we may not even poll."""
        if original_email is None:
            return None
        raw = (original_email.personalization_data or {}).get("sender_mailbox_id")
        return uuid.UUID(raw) if raw else None

    def _format_slots(self, meeting, tz_name: str) -> str:
        try:
            tz = ZoneInfo(tz_name)
        except Exception:  # noqa: BLE001 — unknown tz string from org settings
            tz = ZoneInfo("UTC")
        lines = []
        for entry in meeting.proposed_times or []:
            start = datetime.fromisoformat(entry["start"])
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            local = start.astimezone(tz)
            lines.append(local.strftime("%A %d %B, %H:%M"))
        return "\n".join(f"- {line}" for line in lines)

    async def _generate_reply_email(
        self, *, organization_id: uuid.UUID, lead, message: Message, original_email,
        classification: ReplyClassificationEnum, meeting, booking_url: str, tz_name: str,
        sender_name: str,
    ) -> dict | None:
        job = await self.ai_job_service.run_job(
            organization_id=organization_id,
            job_type="propose_meeting_reply",
            entity_type="message",
            entity_id=message.id,
            prompt_template_name="propose_meeting_reply",
            variables={
                "lead_first_name": lead.first_name or "there",
                "lead_job_title": lead.job_title or "",
                "company_name": (lead.company.name if getattr(lead, "company", None) else "") or "",
                "original_email": (original_email.body_text or original_email.subject) if original_email else "",
                "reply_body": message.body_text,
                "classification": classification.value.replace("_", " "),
                "proposed_slots": self._format_slots(meeting, tz_name),
                "booking_url": booking_url,
                "timezone": tz_name,
                "sender_name": sender_name,
            },
            agent_type=AIAgentTypeEnum.MEETING,
            initiated_by=None,
            response_format="json",
        )
        job = await self._await_job(job, organization_id)
        if job is None or job.status != AIJobStatusEnum.COMPLETED:
            return None

        raw_output = job.outputs[-1] if job.outputs else None
        parsed = raw_output.content_json if raw_output else None
        if not isinstance(parsed, dict) or not parsed.get("subject") or not parsed.get("body_html"):
            return None
        return parsed

    async def _await_job(self, job: AIJob, organization_id: uuid.UUID) -> AIJob | None:
        """Blocks this worker task until the AI job reaches a terminal state,
        mirroring `inbox_tasks._wait_for_terminal`. Safe here because this
        already runs on the `inbox` queue, never in a request."""
        if job.status in _TERMINAL_JOB_STATUSES:
            return job

        import asyncio
        import time

        from app.core.config import get_settings
        from app.repositories.ai_job_repository import AIJobRepository

        settings = get_settings()
        deadline = time.monotonic() + settings.ai_job_timeout_seconds * (settings.ai_max_retries + 1) + 60
        jobs = AIJobRepository(self.db)
        while True:
            refreshed = await jobs.get_by_id(job.id, organization_id)
            if refreshed is None or refreshed.status in _TERMINAL_JOB_STATUSES:
                return refreshed
            if time.monotonic() > deadline:
                return refreshed
            await asyncio.sleep(2)

    async def _record_blocked(
        self, organization_id: uuid.UUID, lead, message: Message, *, reason: str, summary: str
    ) -> None:
        """Records why the automation stopped, so the timeline explains the
        absence of a meeting email instead of silently showing nothing."""
        await self.activities.record(
            organization_id=organization_id, lead_id=lead.id, actor_id=None,
            activity_type=ActivityTypeEnum.MEETING_PROPOSAL_BLOCKED,
            summary=summary,
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.UPDATE, resource_type="message", resource_id=message.id,
            changes={"event": "reply_automation_blocked", "reason": reason},
        )
        await self.db.commit()
