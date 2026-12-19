"""
Communication -> Inbox & AI Reply Classification.

`ingest_reply` is the single entry point for a prospect's reply landing in
the system, whichever provider's webhook delivered it. Classification never
calls an LLM SDK directly — it goes through `AIJobService.run_job(...)`
exactly like every other AI-touching module built on the AI Foundation.

Tenant resolution for the (public, unauthenticated) inbound webhook never
trusts caller-supplied data: the organization is resolved either from a
prior sent Email's to/from pairing (the common "reply in an existing
thread" case) or from `Organization.domain` — never from anything the
payload itself claims about which org it belongs to.
"""

import uuid
from datetime import datetime, timezone

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import NotFoundError
from app.models.ai.models import AIJob
from app.models.communication.models import Conversation, Message
from app.models.crm.models import Lead
from app.models.enums import (
    ActivityTypeEnum,
    AIAgentTypeEnum,
    AIJobStatusEnum,
    AuditActionEnum,
    BounceTypeEnum,
    LeadStatusEnum,
    MessageFolderEnum,
    MessageKindEnum,
    NotificationTypeEnum,
    ReplyClassificationEnum,
)
from app.models.identity.models import User
from app.repositories.activity_repository import ActivityRepository
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.email_repository import EmailRepository
from app.repositories.lead_repository import LeadRepository
from app.repositories.message_repository import MessageRepository
from app.repositories.notification_repository import NotificationRepository
from app.repositories.organization_repository import OrganizationRepository
from app.schemas.leads import LeadCreateRequest, LeadUpdateRequest
from app.services.ai.ai_job_service import AIJobService
from app.services.communication.inbound_parser import (  # noqa: F401
    ParsedInboundEmail,
    looks_like_unsubscribe,
    parse_inbound_payload,
)
from app.services.lead_service import LeadService
from app.services.lead_status_resolver import next_lead_status
from app.services.lead_suppression import suppress_lead
from app.services.system_actor import resolve_org_owner

logger = structlog.get_logger(__name__)

_TERMINAL_JOB_STATUSES = {AIJobStatusEnum.COMPLETED, AIJobStatusEnum.FAILED, AIJobStatusEnum.CANCELLED}
_REPLIED_ONLY_CLASSIFICATIONS = {
    ReplyClassificationEnum.NOT_INTERESTED, ReplyClassificationEnum.NEEDS_FOLLOW_UP,
    ReplyClassificationEnum.REFERRAL, ReplyClassificationEnum.OUT_OF_OFFICE,
    ReplyClassificationEnum.SPAM, ReplyClassificationEnum.UNKNOWN,
}


class InboundEmailService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.emails = EmailRepository(db)
        self.conversations = ConversationRepository(db)
        self.messages = MessageRepository(db)
        self.leads = LeadRepository(db)
        self.organizations = OrganizationRepository(db)
        self.notifications = NotificationRepository(db)
        self.activities = ActivityRepository(db)
        self.audit_log = AuditLogRepository(db)
        self.lead_service = LeadService(db)
        self.ai_job_service = AIJobService(db)

    # ─── Ingestion ──────────────────────────────────────────────────────────────

    async def ingest_reply(self, provider: str, payload: dict) -> Message | None:
        return await self.ingest_parsed_reply(parse_inbound_payload(provider, payload))

    async def ingest_parsed_reply(
        self, parsed: ParsedInboundEmail, *, mailbox_id: uuid.UUID | None = None,
        folder: str = MessageFolderEnum.INBOX.value,
    ) -> Message | None:
        """The single ingestion path, shared by every inbound transport — the
        IMAP poller and the provider webhook both land here with an already
        parsed message, so tenant resolution, threading, de-duplication and
        classification behave identically no matter how the mail arrived.

        Every message is sorted into one `MessageKindEnum` first. Only a
        `reply` or `unsubscribe` is the prospect speaking: a bounce goes to
        the bounce path, and an out-of-office is stored but never counts as
        a reply, so it can't stop a sequence or move the lead's status.

        `folder="spam"` (a message found in the mailbox's Spam folder) is
        stored only when it answers something we sent: Spam is full of mail
        that has nothing to do with outreach."""
        if parsed.external_message_id:
            existing = await self.messages.get_by_external_message_id(parsed.external_message_id)
            if existing is not None:
                return existing  # already ingested — idempotent no-op

        if parsed.bounce is not None:
            return await self._ingest_bounce(parsed, mailbox_id=mailbox_id, folder=folder)

        # Resolve the exact Email this is a reply to BEFORE anything else.
        # Everything downstream (which tenant, which lead, which conversation)
        # is derived from this when it succeeds, because the Message-IDs it
        # matches on were minted by this system at send time and are the only
        # signal a mail client cannot get wrong.
        replied_to_email = await self._resolve_replied_to_email(parsed)

        # A stub lead is only ever created for a human writing in. A machine
        # (out-of-office, newsletter, `noreply@`) or anything sitting in Spam
        # that we can't link to a send is dropped instead of becoming a fake
        # lead that could later be enrolled into a campaign.
        allow_stub = not (
            parsed.auto_response_type or parsed.is_automated or folder == MessageFolderEnum.SPAM.value
        )
        resolution = await self._resolve_organization_and_lead(
            parsed, replied_to_email, allow_stub=allow_stub
        )
        if resolution is None:
            logger.info(
                "inbound_message_not_attributed",
                to_email=parsed.to_email, from_email=parsed.from_email, folder=folder,
                automated=parsed.is_automated, auto_response=parsed.auto_response_type,
            )
            return None  # cannot attribute this to any tenant — nothing valid to store it under

        organization_id, lead, is_matched = resolution
        if folder == MessageFolderEnum.SPAM.value and not is_matched:
            return None
        if parsed.is_automated and not is_matched:
            return None

        if parsed.auto_response_type or parsed.is_automated:
            kind = MessageKindEnum.AUTO_REPLY
        elif not is_matched:
            kind = MessageKindEnum.UNMATCHED
        elif looks_like_unsubscribe(parsed.body_text):
            kind = MessageKindEnum.UNSUBSCRIBE
        else:
            kind = MessageKindEnum.REPLY
        is_prospect_reply = kind in (MessageKindEnum.REPLY, MessageKindEnum.UNSUBSCRIBE)

        # Prefer the thread the original email already belongs to. Falling
        # straight to "any open conversation for this lead" (as this did
        # before) silently merged replies from two different campaigns into
        # one thread, and started a brand-new conversation whenever the
        # lead's existing one had been closed — both of which the spec calls
        # out as forbidden.
        conversation = None
        if replied_to_email is not None and replied_to_email.conversation_id:
            conversation = await self.conversations.get_by_id(
                replied_to_email.conversation_id, organization_id
            )
        if conversation is None:
            conversation = await self.conversations.get_open_for_lead(lead.id, organization_id)
        if conversation is None:
            conversation = await self.conversations.create(
                organization_id=organization_id, lead_id=lead.id, subject=parsed.subject, is_active=True,
            )

        in_reply_to_email_id = (
            replied_to_email.id if replied_to_email is not None
            else await self._resolve_in_reply_to(conversation, parsed)
        )

        message = await self.messages.create(
            organization_id=organization_id, conversation_id=conversation.id, lead_id=lead.id,
            in_reply_to_email_id=in_reply_to_email_id,
            from_email=parsed.from_email, from_name=parsed.from_name, subject=parsed.subject,
            body_text=parsed.body_text, body_html=parsed.body_html,
            external_message_id=parsed.external_message_id,
            kind=kind.value, folder=folder, mailbox_id=mailbox_id,
            # Stamped here, not by the DB default: `now()` is the start of the
            # transaction, which can predate the send this message answers and
            # would sort it before our email in the thread.
            received_at=datetime.now(timezone.utc),
            # An auto-reply needs no action, so it doesn't count as unread.
            is_read=kind == MessageKindEnum.AUTO_REPLY,
            reply_classification=None if is_matched else ReplyClassificationEnum.UNKNOWN.value,
            ai_suggested_action=None if is_matched else "Unmatched sender — review and link to the correct lead.",
        )
        await self.conversations.touch(conversation)
        await self._update_thread_state(
            conversation, kind=kind, mailbox_id=mailbox_id, replied_to_email=replied_to_email
        )

        # The original email's own lifecycle advances to REPLIED here, and
        # only here — via the same append-only EmailEvent ledger every other
        # status transition goes through, so the timeline reads
        # sent → (delivered) → opened → replied off one source of truth.
        # Only the prospect speaking counts: an out-of-office is not a reply.
        if replied_to_email is not None and is_prospect_reply:
            await self._record_replied_event(replied_to_email, message)

        try:
            system_actor = await resolve_org_owner(self.db, organization_id)
        except NotFoundError:
            system_actor = None

        if is_matched and is_prospect_reply and system_actor is not None:
            new_status = next_lead_status(lead.status, LeadStatusEnum.REPLIED)
            if new_status != lead.status:
                await self.lead_service.update(lead, payload=LeadUpdateRequest(status=new_status), actor=system_actor)

        summaries = {
            MessageKindEnum.REPLY: f"Reply received from {lead.full_name}",
            MessageKindEnum.UNSUBSCRIBE: f"Unsubscribe request received from {lead.full_name}",
            MessageKindEnum.AUTO_REPLY: f"Automatic reply (out of office) from {lead.full_name}",
            MessageKindEnum.UNMATCHED: f"Reply received from unmatched sender {parsed.from_email}",
        }
        summary = summaries[kind]
        if folder == MessageFolderEnum.SPAM.value:
            summary += " — found in the Spam folder"
        await self.activities.record(
            organization_id=organization_id, lead_id=lead.id, actor_id=None,
            activity_type=ActivityTypeEnum.EMAIL_REPLIED,
            summary=summary,
            entity_type="message", entity_id=message.id, idempotency_key=f"reply:{message.id}",
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.CREATE, resource_type="message", resource_id=message.id,
            changes={"event": "reply_ingested", "matched": is_matched, "kind": kind.value, "folder": folder},
        )
        if kind in (MessageKindEnum.REPLY, MessageKindEnum.UNMATCHED):
            await self._notify_owner(organization_id, lead, message)
        await self.db.commit()

        if kind == MessageKindEnum.AUTO_REPLY:
            # Not the prospect speaking, so it must not consume an LLM call
            # or drive automation. It is still stored and shown — the
            # operator needs to see the address is on vacation — but it is
            # labelled at ingest rather than guessed at by the classifier.
            await self._apply_auto_response_classification(
                organization_id, message, parsed.auto_response_type or "automated"
            )
        elif kind == MessageKindEnum.UNSUBSCRIBE:
            # "Remove me" is unambiguous enough to act on without the LLM,
            # and acting at once matters: the next step could be minutes away.
            await self._apply_rule_classification(
                organization_id, lead, message, ReplyClassificationEnum.UNSUBSCRIBE_REQUEST,
                suggested_action="Unsubscribe request — the lead was suppressed and removed from campaigns.",
            )
        elif is_matched:
            await self._trigger_classification(organization_id, lead, message)

        return message

    async def _ingest_bounce(
        self, parsed: ParsedInboundEmail, *, mailbox_id: uuid.UUID | None, folder: str
    ) -> Message | None:
        """A delivery-failure notification, attached to the email it returned.

        Attribution, strongest first: the returned original's own Message-ID
        (inside the DSN), then the DSN's threading headers, then the most
        recent email this mailbox sent to the failed address. A bounce that
        can't be attributed is dropped: there's no lead to attach it to, and
        creating a "mailer-daemon" lead would be wrong.

        Hard bounces suppress the lead through `EmailTrackingService`, the
        same path a provider webhook bounce takes. Soft bounces and policy
        blocks are only stored: they say nothing permanent about the address."""
        bounce = parsed.bounce
        assert bounce is not None

        original = None
        if bounce.original_message_id:
            original = await self.emails.get_by_external_message_id(bounce.original_message_id)
        if original is None:
            original = await self._resolve_replied_to_email(parsed)
        if original is None and bounce.recipient:
            original = await self.emails.find_correspondence(bounce.recipient, parsed.to_email)
        if original is None:
            logger.info(
                "inbound_bounce_unattributed",
                to_email=parsed.to_email, recipient=bounce.recipient, status=bounce.status_code,
            )
            return None

        organization_id = original.organization_id
        lead = await self.leads.get_by_id(original.lead_id, organization_id)
        if lead is None:
            return None

        conversation = None
        if original.conversation_id:
            conversation = await self.conversations.get_by_id(original.conversation_id, organization_id)
        if conversation is None:
            conversation = await self.conversations.get_open_for_lead(lead.id, organization_id)
        if conversation is None:
            conversation = await self.conversations.create(
                organization_id=organization_id, lead_id=lead.id, subject=original.subject, is_active=True,
            )

        explanation = {
            BounceTypeEnum.HARD.value: "the address doesn't exist or is disabled. The lead was suppressed "
            "and removed from its campaigns.",
            BounceTypeEnum.SOFT.value: "a temporary problem (mailbox full, server busy or delayed). "
            "The address was not suppressed.",
            BounceTypeEnum.BLOCK.value: "the receiving server refused the message for policy or reputation "
            "reasons. This points at the sending mailbox or domain, not the address.",
        }[bounce.bounce_type]
        code = f" ({bounce.status_code})" if bounce.status_code else ""
        message = await self.messages.create(
            organization_id=organization_id, conversation_id=conversation.id, lead_id=lead.id,
            in_reply_to_email_id=original.id,
            from_email=parsed.from_email, from_name=parsed.from_name, subject=parsed.subject,
            body_text=parsed.body_text, body_html=parsed.body_html,
            external_message_id=parsed.external_message_id,
            kind=MessageKindEnum.BOUNCE.value, folder=folder, mailbox_id=mailbox_id,
            received_at=datetime.now(timezone.utc),
            is_read=True,
            bounce_type=bounce.bounce_type, bounce_status_code=bounce.status_code,
            bounce_recipient=bounce.recipient or original.to_email,
            ai_suggested_action=f"{bounce.bounce_type.capitalize()} bounce{code}: {explanation}",
        )
        await self.conversations.touch(conversation)
        await self._update_thread_state(
            conversation, kind=MessageKindEnum.BOUNCE, mailbox_id=mailbox_id, replied_to_email=original
        )
        await self.activities.record(
            organization_id=organization_id, lead_id=lead.id, actor_id=None,
            activity_type=ActivityTypeEnum.EMAIL_BOUNCED,
            summary=f"{bounce.bounce_type.capitalize()} bounce{code} for {bounce.recipient or original.to_email}",
            entity_type="message", entity_id=message.id, idempotency_key=f"bounce:{message.id}",
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.CREATE, resource_type="message", resource_id=message.id,
            changes={
                "event": "bounce_ingested", "bounce_type": bounce.bounce_type,
                "status_code": bounce.status_code, "email_id": str(original.id),
            },
        )
        await self.db.commit()

        if bounce.bounce_type == BounceTypeEnum.HARD.value:
            from app.services.email.email_tracking_service import EmailTrackingService

            await EmailTrackingService(self.db).record_inbound_bounce(
                original,
                provider_event_id=f"dsn:{parsed.external_message_id or message.id}",
                occurred_at=message.received_at or datetime.now(timezone.utc),
                status_code=bounce.status_code, recipient=bounce.recipient,
                reason=bounce.diagnostic or bounce.status_code,
            )
        return message

    async def _update_thread_state(
        self, conversation: Conversation, *, kind: MessageKindEnum, mailbox_id: uuid.UUID | None,
        replied_to_email,
    ) -> None:
        """Unified Inbox bookkeeping for a newly stored inbound message.

        A reply (or a message from someone we can't place) means the thread
        is waiting for us: `needs_reply` turns on and a done/snoozed thread
        reopens. Auto-replies, bounces and unsubscribe requests need no
        answer, so they leave both alone."""
        if conversation.mailbox_id is None and mailbox_id is not None:
            conversation.mailbox_id = mailbox_id
        if conversation.campaign_id is None and replied_to_email is not None and replied_to_email.campaign_lead_id:
            from sqlalchemy import select

            from app.models.campaigns.models import CampaignLead

            conversation.campaign_id = await self.db.scalar(
                select(CampaignLead.campaign_id).where(CampaignLead.id == replied_to_email.campaign_lead_id)
            )
        if kind in (MessageKindEnum.REPLY, MessageKindEnum.UNSUBSCRIBE, MessageKindEnum.UNMATCHED):
            conversation.last_inbound_at = datetime.now(timezone.utc)
        if kind in (MessageKindEnum.REPLY, MessageKindEnum.UNMATCHED):
            conversation.needs_reply = True
            if conversation.status != "open":
                conversation.status = "open"
                conversation.snoozed_until = None
        await self.db.flush()

    async def _apply_rule_classification(
        self, organization_id: uuid.UUID, lead: Lead, message: Message,
        classification: ReplyClassificationEnum, *, suggested_action: str,
    ) -> None:
        """A classification decided by a deterministic rule, not the LLM —
        same side effects as an AI result, recorded as such in the audit."""
        await self.messages.update(
            message,
            {
                "reply_classification": classification.value,
                "ai_suggested_action": suggested_action,
                "ai_classified_at": datetime.now(timezone.utc),
            },
        )
        try:
            actor = await resolve_org_owner(self.db, organization_id)
        except NotFoundError:
            actor = None
        if actor is not None:
            await self._apply_classification_side_effects(lead, classification, actor)
        await self.audit_log.record(
            organization_id=organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.UPDATE, resource_type="message", resource_id=message.id,
            changes={"event": "reply_classified_rule", "classification": classification.value},
        )
        await self.db.commit()

    async def _resolve_replied_to_email(self, parsed: ParsedInboundEmail):
        """The Email this reply answers, resolved from RFC 5322 threading
        headers alone.

        `In-Reply-To` names the immediate parent and is checked first;
        `References` (newest last) is the fallback for clients that omit
        `In-Reply-To` or that reply to an older message in the chain. Both
        contain Message-IDs this system generated at send time, which makes
        this attribution exact — unlike address matching, it cannot confuse
        two campaigns running to the same person, and it still works when the
        prospect replies from a different address than the one we mailed."""
        # `In-Reply-To` is tried alone first, and only then `References`.
        # Merging them into one lookup would let the most recent email in the
        # chain win over the message the prospect was actually looking at when
        # they hit reply — which is exactly the distinction `In-Reply-To`
        # exists to express.
        if parsed.in_reply_to:
            matched = await self.emails.find_by_thread_reference([parsed.in_reply_to])
            if matched is not None:
                return matched
        if parsed.references:
            return await self.emails.find_by_thread_reference(list(parsed.references))
        return None

    async def _record_replied_event(self, replied_to_email, message: Message) -> None:
        from app.models.enums import EmailEventTypeEnum
        from app.repositories.email_event_repository import EmailEventRepository
        from app.services.email.email_status_resolver import next_status

        events = EmailEventRepository(self.db)
        # `provider_event_id` is keyed on the *inbound* message id, so the
        # unique constraint on that column makes a re-ingested reply (a retry,
        # an overlapping poll) a no-op instead of a second REPLIED event.
        _event, was_created = await events.create_idempotent_by_provider_event_id(
            organization_id=replied_to_email.organization_id,
            email_id=replied_to_email.id,
            event_type=EmailEventTypeEnum.REPLIED.value,
            provider_event_id=f"reply:{message.external_message_id or message.id}",
            provider="inbound",
            occurred_at=message.received_at or datetime.now(timezone.utc),
            metadata_={"message_id": str(message.id)},
        )
        if not was_created:
            return
        new_status = next_status(replied_to_email.current_status, EmailEventTypeEnum.REPLIED)
        if new_status != replied_to_email.current_status:
            replied_to_email.current_status = new_status
            await self.db.flush()

    async def _apply_auto_response_classification(
        self, organization_id: uuid.UUID, message: Message, auto_response_type: str
    ) -> None:
        # Bounces never reach here (they take `_ingest_bounce`), so every
        # automated response is an out-of-office for classification purposes.
        classification = ReplyClassificationEnum.OUT_OF_OFFICE
        await self.messages.update(
            message,
            {
                "reply_classification": classification.value,
                "ai_suggested_action": "Automated response — no prospect action implied.",
                "ai_classified_at": datetime.now(timezone.utc),
            },
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.UPDATE, resource_type="message", resource_id=message.id,
            changes={"event": "reply_classified_auto_response", "auto_response_type": auto_response_type},
        )
        await self.db.commit()

    async def _resolve_organization_and_lead(
        self, parsed: ParsedInboundEmail, replied_to_email=None, *, allow_stub: bool = True
    ) -> tuple[uuid.UUID, Lead, bool] | None:
        # Strongest signal first: the reply quotes the Message-ID of an email
        # we sent, so both the tenant and the lead follow directly from that
        # row with no inference at all.
        if replied_to_email is not None:
            lead = await self.leads.get_by_id(replied_to_email.lead_id, replied_to_email.organization_id)
            if lead is not None:
                return replied_to_email.organization_id, lead, True

        # Next: the most recent Email we sent FROM the address this reply
        # arrived AT and TO the address this reply arrived FROM — covers
        # clients that strip threading headers.
        matched_email = await self.emails.find_correspondence(parsed.from_email, parsed.to_email)
        if matched_email is not None:
            lead = await self.leads.get_by_id(matched_email.lead_id, matched_email.organization_id)
            if lead is not None:
                return matched_email.organization_id, lead, True

        # Fallback: resolve the organization by the recipient domain, then
        # look up the lead by sender email within that org.
        to_domain = parsed.to_email.rsplit("@", 1)[-1] if "@" in parsed.to_email else None
        if not to_domain:
            return None
        organization = await self.organizations.get_by_domain(to_domain)
        if organization is None:
            return None  # cannot attribute this to any tenant

        lead = await self.leads.get_by_email(organization.id, parsed.from_email)
        if lead is not None:
            return organization.id, lead, True

        if not allow_stub:
            return None

        # Organization resolved but no matching lead — auto-create a
        # minimal stub Lead so the reply isn't dropped (Message.lead_id is
        # NOT NULL, so there's nowhere else to attach it) and flag it via
        # UNKNOWN classification + a note, per the module's "still store the
        # message, don't drop data" requirement.
        try:
            system_actor = await resolve_org_owner(self.db, organization.id)
        except NotFoundError:
            return None
        stub_lead = await self.lead_service.create(
            organization_id=organization.id,
            payload=LeadCreateRequest(
                first_name=parsed.from_name, email=parsed.from_email, source="inbound_reply",
            ),
            actor=system_actor,
        )
        return organization.id, stub_lead, False

    async def _resolve_in_reply_to(self, conversation: Conversation, parsed: ParsedInboundEmail) -> uuid.UUID | None:
        if parsed.in_reply_to:
            matched = await self.emails.get_by_external_message_id(parsed.in_reply_to)
            if matched is not None and matched.conversation_id == conversation.id:
                return matched.id
        latest = await self.emails.get_latest_for_conversation(conversation.id)
        return latest.id if latest else None

    async def _notify_owner(self, organization_id: uuid.UUID, lead: Lead, message: Message) -> None:
        if not lead.owner_id:
            return
        await self.notifications.create(
            organization_id=organization_id, user_id=lead.owner_id,
            notification_type=NotificationTypeEnum.NEW_REPLY.value,
            title=f"New reply from {lead.full_name}",
            body=(message.body_text or "")[:280],
            entity_type="message", entity_id=message.id,
            action_url=f"/inbox?conversation={message.conversation_id}",
        )

    # ─── Classification (AI + manual) ────────────────────────────────────────────

    async def _trigger_classification(self, organization_id: uuid.UUID, lead: Lead, message: Message) -> AIJob:
        job = await self.ai_job_service.run_job(
            organization_id=organization_id, job_type="classify_reply", entity_type="message", entity_id=message.id,
            prompt_template_name="classify_reply",
            variables={
                "lead_first_name": lead.first_name or "",
                "original_subject": message.subject or "",
                "reply_body": message.body_text,
            },
            agent_type=AIAgentTypeEnum.REPLY_ANALYSIS, initiated_by=None, response_format="json",
        )
        if job.status in _TERMINAL_JOB_STATUSES:
            await self.finalize_classification(job, message.id, organization_id)
        else:
            from app.workers.inbox_tasks import finalize_reply_classification

            finalize_reply_classification.apply_async(
                args=[str(job.id), str(organization_id), str(message.id)], queue="inbox"
            )
        return job

    async def finalize_classification(self, job: AIJob, message_id: uuid.UUID, organization_id: uuid.UUID) -> None:
        if job.status != AIJobStatusEnum.COMPLETED:
            return  # leave classification null — surfaces as "unclassified", never a silently wrong guess

        raw_output = job.outputs[-1] if job.outputs else None
        parsed = raw_output.content_json if raw_output else None
        if not isinstance(parsed, dict):
            return

        classification_raw = parsed.get("classification")
        try:
            classification = ReplyClassificationEnum(classification_raw)
        except ValueError:
            classification = ReplyClassificationEnum.UNKNOWN
            logger.warning("reply_classification_out_of_enum", value=classification_raw, message_id=str(message_id))

        confidence = parsed.get("confidence")
        suggested_action = parsed.get("suggested_action")

        message = await self.messages.get_by_id(message_id, organization_id)
        if message is None:
            return
        changes = {
            "reply_classification": classification.value, "ai_suggested_action": suggested_action,
            "ai_confidence": confidence, "ai_classified_at": datetime.now(timezone.utc),
        }
        if classification == ReplyClassificationEnum.UNSUBSCRIBE_REQUEST and message.kind == MessageKindEnum.REPLY.value:
            changes["kind"] = MessageKindEnum.UNSUBSCRIBE.value
        await self.messages.update(message, changes)

        lead = await self.leads.get_by_id(message.lead_id, organization_id)
        if lead is not None:
            try:
                actor = await resolve_org_owner(self.db, organization_id)
            except NotFoundError:
                actor = None
            if actor is not None:
                await self._apply_classification_side_effects(lead, classification, actor)

        if lead is not None:
            # The timeline needs "AI classified reply: Interested" as its own
            # entry — it is a real event with its own timestamp, distinct
            # from the reply arriving.
            await self.activities.record(
                organization_id=organization_id, lead_id=lead.id, actor_id=None,
                activity_type=ActivityTypeEnum.REPLY_CLASSIFIED,
                summary=f"AI classified reply: {classification.value.replace('_', ' ')}"
                + (f" ({confidence:.0%} confidence)" if isinstance(confidence, (int, float)) else ""),
            )

        await self.audit_log.record(
            organization_id=organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.UPDATE, resource_type="message", resource_id=message.id,
            changes={"event": "reply_classified_ai", "classification": classification.value, "confidence": confidence},
        )
        await self.db.commit()

        await self._alert_interested_reply(organization_id, lead, message, classification)
        await self._maybe_start_reply_automation(organization_id, message.id, classification)

    async def _alert_interested_reply(
        self, organization_id: uuid.UUID, lead: Lead | None, message: Message,
        classification: ReplyClassificationEnum,
    ) -> None:
        """M5: an interested reply is the one alert that should reach the
        owner instantly, in the app and by email, whatever the automation
        does next."""
        if lead is None or classification not in (
            ReplyClassificationEnum.INTERESTED, ReplyClassificationEnum.MEETING_REQUESTED
        ):
            return
        from app.services.monitoring.alerts import AlertService

        wants = "asked for a meeting" if classification == ReplyClassificationEnum.MEETING_REQUESTED else "is interested"
        snippet = " ".join((message.body_text or "").split())[:200]
        await AlertService(self.db).raise_alert(
            organization_id, notification_type=NotificationTypeEnum.INTERESTED_REPLY,
            title=f"{lead.full_name} {wants}",
            body=f"{lead.full_name}{f' ({lead.company_name})' if lead.company_name else ''} replied: \"{snippet}\"",
            action_path=f"/inbox?conversation={message.conversation_id}",
            entity_type="message", entity_id=message.id, recipient_id=lead.owner_id,
        )

    async def _maybe_start_reply_automation(
        self, organization_id: uuid.UUID, message_id: uuid.UUID, classification: ReplyClassificationEnum
    ) -> None:
        """Hands an interested reply to the meeting automation, on the worker
        rather than inline — availability lookup, AI generation and an SMTP
        send together take far too long to hold this path open, and the
        automation must survive this process exiting."""
        from app.services.communication.reply_automation_service import AUTOMATION_CLASSIFICATIONS

        if classification not in AUTOMATION_CLASSIFICATIONS:
            return  # not interested / follow-up / spam — nothing to propose, campaign logic handles the rest

        from app.workers.inbox_tasks import process_interested_reply

        process_interested_reply.apply_async(
            args=[str(organization_id), str(message_id)], queue="inbox"
        )

    async def reclassify_message(
        self, organization_id: uuid.UUID, message_id: uuid.UUID, *, classification: ReplyClassificationEnum, actor: User
    ) -> Message:
        message = await self.messages.get_by_id(message_id, organization_id)
        if message is None:
            raise NotFoundError("Message not found.")
        previous = message.reply_classification
        changes: dict = {"reply_classification": classification.value}
        lead = await self.leads.get_by_id(message.lead_id, organization_id)

        # A person correcting the label also corrects the kind. Turning an
        # auto-reply into a real reply ("that wasn't an out-of-office, they
        # answered") must then do what a reply does: mark the email replied
        # and move the lead, so the sequence stops.
        promoted_to_reply = False
        if message.kind != MessageKindEnum.BOUNCE.value:
            if classification == ReplyClassificationEnum.UNSUBSCRIBE_REQUEST:
                changes["kind"] = MessageKindEnum.UNSUBSCRIBE.value
            elif classification == ReplyClassificationEnum.OUT_OF_OFFICE:
                changes["kind"] = MessageKindEnum.AUTO_REPLY.value
            elif message.kind in (MessageKindEnum.AUTO_REPLY.value, MessageKindEnum.UNSUBSCRIBE.value):
                promoted_to_reply = message.kind == MessageKindEnum.AUTO_REPLY.value
                changes["kind"] = MessageKindEnum.REPLY.value
        await self.messages.update(message, changes)

        if promoted_to_reply and lead is not None:
            if message.in_reply_to_email_id:
                replied_to = await self.emails.get_by_id(message.in_reply_to_email_id, organization_id)
                if replied_to is not None:
                    await self._record_replied_event(replied_to, message)
            new_status = next_lead_status(lead.status, LeadStatusEnum.REPLIED)
            if new_status != lead.status:
                await self.lead_service.update(lead, payload=LeadUpdateRequest(status=new_status), actor=actor)

        if lead is not None:
            await self._apply_classification_side_effects(lead, classification, actor)

        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="message", resource_id=message.id,
            changes={"event": "reply_reclassified_manual", "from": previous, "to": classification.value},
        )
        await self.db.commit()
        result = await self.messages.get_by_id(message.id, organization_id)
        assert result is not None
        return result

    async def _apply_classification_side_effects(
        self, lead: Lead, classification: ReplyClassificationEnum, actor: User
    ) -> None:
        if classification in (ReplyClassificationEnum.INTERESTED, ReplyClassificationEnum.MEETING_REQUESTED):
            new_status = next_lead_status(lead.status, LeadStatusEnum.INTERESTED)
            if new_status != lead.status:
                await self.lead_service.update(lead, payload=LeadUpdateRequest(status=new_status), actor=actor)
        elif classification == ReplyClassificationEnum.UNSUBSCRIBE_REQUEST:
            await suppress_lead(
                self.db, lead, status=LeadStatusEnum.UNSUBSCRIBED, audit_event="lead_auto_suppressed",
                actor=actor, extra_changes={"reason": "unsubscribe_request_reply"},
            )
        elif classification in _REPLIED_ONLY_CLASSIFICATIONS:
            pass  # explicitly no additional status change beyond the REPLIED transition already applied at ingest time

    # ─── Read paths ─────────────────────────────────────────────────────────────

    async def require_conversation(self, conversation_id: uuid.UUID, organization_id: uuid.UUID) -> Conversation:
        conversation = await self.conversations.get_by_id(conversation_id, organization_id)
        if conversation is None:
            raise NotFoundError("Conversation not found.")
        return conversation

    async def require_message(self, message_id: uuid.UUID, organization_id: uuid.UUID) -> Message:
        message = await self.messages.get_by_id(message_id, organization_id)
        if message is None:
            raise NotFoundError("Message not found.")
        return message

    async def mark_conversation_read(
        self, organization_id: uuid.UUID, conversation_id: uuid.UUID, *, is_read: bool
    ) -> Conversation:
        conversation = await self.require_conversation(conversation_id, organization_id)
        for message in conversation.messages:
            if message.is_read != is_read:
                message.is_read = is_read
        await self.db.commit()
        return await self.require_conversation(conversation_id, organization_id)
