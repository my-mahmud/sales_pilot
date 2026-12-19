"""
Communication -> Email Sending Infrastructure.

Takes an approved DRAFT `Email` row (produced by the Email Generation
module) from DRAFT/SCHEDULED to SENT, or to FAILED with a captured reason.
Every dispatch path funnels through `_attempt_send`, which is the single
place suppression is checked, the daily limit is enforced, and the
compliance footer is injected — "do not treat this as just call an SMTP
API" per the module's own compliance mandate.

Retry model: rather than a separate Celery-native retry decorator, a
transient failure (outside a synchronous "Send Now" click) reschedules the
row a short backoff later (`current_status="scheduled"`, `scheduled_at`
bumped) — the periodic due-scheduled dispatcher (`app/workers/
email_sending_tasks.py`) naturally retries it on its next pass. This reuses
the scheduling mechanism as the retry mechanism instead of building a
second one, while `send_retry_count`/`send_error` on the Email row still
give the outbox UI the same visibility AIJob's retry_count/error_message do.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import EmailSendError, NotFoundError, RecipientSuppressedError, ValidationError
from app.models.campaigns.models import Campaign, CampaignLead
from app.models.communication.models import Conversation, Email, Message
from app.models.crm.models import Lead
from app.models.enums import ActivityTypeEnum, AuditActionEnum, LeadStatusEnum, NotificationTypeEnum
from app.models.identity.models import User
from app.repositories.activity_repository import ActivityRepository
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.email_repository import EmailRepository
from app.repositories.email_template_repository import EmailTemplateRepository
from app.repositories.lead_repository import LeadRepository
from app.repositories.notification_repository import NotificationRepository
from app.repositories.organization_repository import OrganizationRepository
from app.schemas.leads import LeadUpdateRequest
from app.security.tokens import create_unsubscribe_token
from app.services.email.email_sender_settings_service import EmailSenderSettingsService
from app.services.email.email_tracking_service import EmailTrackingService
from app.services.email.sender_client import get_sender_client
from app.services.monitoring.mailbox_health import is_health_paused
from app.services.lead_service import LeadService
from app.services.lead_suppression import suppress_lead
from app.services.system_actor import resolve_org_owner

_UNSENDABLE_STATUSES = {"sent", "delivered", "opened", "clicked", "replied", "bounced", "spam"}
_DEFAULT_SEND_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday"]


@dataclass(frozen=True)
class ThreadHeaders:
    """RFC 5322 threading headers for one outgoing send — see
    `EmailSendingService._resolve_thread_headers`."""

    in_reply_to: str | None
    references: list[str]


class EmailSendingService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.emails = EmailRepository(db)
        self.leads = LeadRepository(db)
        self.organizations = OrganizationRepository(db)
        self.sender_settings = EmailSenderSettingsService(db)
        self.activities = ActivityRepository(db)
        self.audit_log = AuditLogRepository(db)
        self.lead_service = LeadService(db)
        self.templates = EmailTemplateRepository(db)
        self.notifications = NotificationRepository(db)

    async def require_email(self, email_id: uuid.UUID, organization_id: uuid.UUID) -> Email:
        email = await self.emails.get_by_id(email_id, organization_id)
        if email is None:
            raise NotFoundError("Email not found.")
        return email

    # ─── Public actions ─────────────────────────────────────────────────────────

    async def compose(
        self, organization_id: uuid.UUID, lead_id: uuid.UUID, *,
        subject: str, body_html: str, body_text: str | None,
        to_email: str | None, to_name: str | None, reply_to: str | None,
        sender_mailbox_id: uuid.UUID | None, template_id: uuid.UUID | None,
        send_now: bool, actor: User,
    ) -> Email:
        """Phase X Issue 08 — a human-typed email for a lead, independent of
        both the AI generation flow (`EmailGenerationService.approve_variant`)
        and campaign sequences (`CampaignSchedulerService`). Creates a DRAFT
        `Email` row (so it gets identical delivered/opened/clicked/replied/
        bounce tracking to every other Email — that machinery is already
        generic, keyed off `email_id`, not `ai_generated`/`campaign_lead_id`),
        then optionally sends it immediately through the exact same
        `send_now` path everything else uses."""
        lead = await self.leads.get_by_id(lead_id, organization_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        resolved_to_email = to_email or lead.email
        if not resolved_to_email:
            raise ValidationError(
                "This lead has no email address on file — provide a recipient explicitly.",
                errors={"to_email": ["Required."]},
            )

        if sender_mailbox_id is not None:
            from_email, mailbox_from_name, mailbox_reply_to = await self.sender_settings.get_mailbox_identity(
                organization_id, sender_mailbox_id
            )
            from_name = mailbox_from_name or actor.full_name
            reply_to = reply_to or mailbox_reply_to
        else:
            from_email, from_name = actor.email, actor.full_name

        template_ref = None
        if template_id is not None:
            template_ref = await self.templates.get_by_id(template_id, organization_id)
            if template_ref is None:
                raise NotFoundError("Email template not found.")

        personalization_data = {"sender_mailbox_id": str(sender_mailbox_id)} if sender_mailbox_id else None

        email = await self.emails.create(
            organization_id=organization_id, lead_id=lead.id,
            from_email=from_email, from_name=from_name,
            to_email=resolved_to_email, to_name=to_name or lead.full_name, reply_to=reply_to,
            subject=subject, body_html=body_html, body_text=body_text,
            current_status="draft", ai_generated=False,
            email_template_id=template_ref.id if template_ref else None,
            personalization_data=personalization_data,
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.CREATE, resource_type="email", resource_id=email.id,
            changes={"event": "email_composed", "lead_id": str(lead.id), "sender_mailbox_id": str(sender_mailbox_id) if sender_mailbox_id else None},
        )
        await self.db.commit()

        if send_now:
            return await self.send_now(organization_id, email.id, actor=actor)
        return await self.require_email(email.id, organization_id)

    async def send_now(self, organization_id: uuid.UUID, email_id: uuid.UUID, *, actor: User) -> Email:
        email = await self._require_locked(email_id, organization_id)
        return await self._attempt_send(email, actor=actor, mark_failed_immediately=True)

    async def schedule_send(
        self, organization_id: uuid.UUID, email_id: uuid.UUID, *, scheduled_at: datetime, actor: User
    ) -> Email:
        email = await self._require_locked(email_id, organization_id)
        if email.current_status not in ("draft", "failed"):
            raise ValidationError("Only draft or failed emails can be scheduled.")
        if scheduled_at <= datetime.now(timezone.utc):
            raise ValidationError(
                "Scheduled time must be in the future.", errors={"scheduled_at": ["Must be in the future."]}
            )
        email = await self.emails.update(
            email,
            {"current_status": "scheduled", "scheduled_at": scheduled_at, "send_error": None, "sent_by": actor.id},
            updated_by=actor.id,
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="email", resource_id=email.id,
            changes={"event": "email_scheduled", "scheduled_at": scheduled_at.isoformat()},
        )
        await self.db.commit()
        return await self.require_email(email.id, organization_id)

    async def cancel_scheduled(self, organization_id: uuid.UUID, email_id: uuid.UUID, *, actor: User) -> Email:
        email = await self._require_locked(email_id, organization_id)
        if email.current_status != "scheduled":
            raise ValidationError("Only a scheduled email can be cancelled.")
        email = await self.emails.update(
            email,
            {"current_status": "draft", "scheduled_at": None, "send_error": None, "send_retry_count": 0},
            updated_by=actor.id,
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="email", resource_id=email.id,
            changes={"event": "email_send_cancelled"},
        )
        await self.db.commit()
        return await self.require_email(email.id, organization_id)

    async def bulk_send(
        self, organization_id: uuid.UUID, lead_ids: list[str], *, actor: User
    ) -> tuple[int, int, list[str]]:
        errors: list[str] = []
        parsed_ids: list[uuid.UUID] = []
        for raw_id in lead_ids:
            try:
                parsed_ids.append(uuid.UUID(raw_id))
            except ValueError:
                errors.append(f"{raw_id}: not a valid lead id.")

        success = 0
        for lead_id in parsed_ids:
            drafts = await self.emails.list_for_lead(lead_id, organization_id, status="draft")
            if not drafts:
                errors.append(f"{lead_id}: no draft email to send.")
                continue
            try:
                email = await self._require_locked(drafts[0].id, organization_id)
                await self._attempt_send(email, actor=actor, mark_failed_immediately=True)
                success += 1
            except (RecipientSuppressedError, EmailSendError, ValidationError, NotFoundError) as exc:
                errors.append(f"{lead_id}: {exc}")

        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="email", resource_id=None,
            changes={"event": "bulk_send_triggered", "requested": len(lead_ids), "success": success, "failed": len(errors)},
        )
        await self.db.commit()
        return len(lead_ids), success, errors

    async def process_scheduled(self, email_id: uuid.UUID, organization_id: uuid.UUID, actor: User) -> Email:
        """The scheduler's per-row entry point (`app/workers/
        email_sending_tasks.py`). Re-locks and re-checks status itself, so a
        redelivered/duplicate Celery task for the same row is a safe no-op."""
        email = await self._require_locked(email_id, organization_id)
        if email.current_status != "scheduled":
            return email
        return await self._attempt_send(email, actor=actor, mark_failed_immediately=False)

    async def preview(self, organization_id: uuid.UUID, email_id: uuid.UUID) -> dict:
        email = await self.require_email(email_id, organization_id)
        lead = await self.leads.get_by_id(email.lead_id, organization_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        organization = await self.organizations.get_by_id(organization_id)
        body_html, body_text, unsubscribe_url = self._inject_compliance_footer(email, lead, organization)
        body_html, body_text = await EmailTrackingService(self.db).instrument_content(
            email, body_html, body_text, unsubscribe_url, include_open_pixel=False
        )
        await self.db.commit()  # persists tracking_pixel_id if this is the first time it was generated
        return {
            "subject": email.subject, "body_html": body_html, "body_text": body_text,
            "to_email": email.to_email, "to_name": email.to_name,
            "from_email": email.from_email, "from_name": email.from_name,
        }

    # ─── Guarded send attempt (shared by send_now / bulk_send / scheduler) ──────

    async def _require_locked(self, email_id: uuid.UUID, organization_id: uuid.UUID) -> Email:
        email = await self.emails.get_for_update(email_id, organization_id)
        if email is None:
            raise NotFoundError("Email not found.")
        return email

    async def _attempt_send(self, email: Email, *, actor: User, mark_failed_immediately: bool) -> Email:
        if email.current_status in _UNSENDABLE_STATUSES:
            return email  # idempotency guard — never re-send an already-dispatched email

        lead = await self.leads.get_by_id(email.lead_id, email.organization_id)
        if lead is None:
            await self.emails.update(
                email, {"current_status": "failed", "send_error": "Lead not found."}, updated_by=actor.id
            )
            await self.db.commit()
            raise NotFoundError("Lead not found.")

        # Suppression — the LAST gate, immediately before dispatch. A lead
        # could have unsubscribed between draft-approval and send time.
        suppressed_reason = await self._suppression_reason(lead, email)
        if suppressed_reason:
            await self.emails.update(
                email, {"current_status": "failed", "send_error": suppressed_reason}, updated_by=actor.id
            )
            await self.audit_log.record(
                organization_id=email.organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.UPDATE, resource_type="email", resource_id=email.id,
                changes={"event": "email_send_failed", "reason": suppressed_reason},
            )
            await self.db.commit()
            raise RecipientSuppressedError(suppressed_reason)

        # Daily send limit — defer to the next window rather than fail outright.
        # Scoped to the mailbox this email will actually go through when one is
        # pinned (a campaign's configured mailbox, or a manually chosen one):
        # with several mailboxes connected, an org-wide count would let one
        # busy mailbox exhaust the quota of every other, and would silently
        # ignore each mailbox's own provider limit.
        pinned_mailbox_id = (email.personalization_data or {}).get("sender_mailbox_id")
        if pinned_mailbox_id and email.campaign_lead_id:
            # Health pause (M5): no campaign email leaves a paused mailbox,
            # even an approved draft. It waits, checking back hourly; manual
            # inbox replies are not campaign email and still go out.
            pinned = await self.sender_settings.integrations.get_by_id(uuid.UUID(pinned_mailbox_id), email.organization_id)
            if pinned is not None and is_health_paused(pinned):
                await self.emails.update(
                    email,
                    {
                        "current_status": "scheduled",
                        "scheduled_at": datetime.now(timezone.utc) + timedelta(hours=1),
                        "send_error": "Waiting: the sending mailbox was paused by its health check.",
                    },
                    updated_by=actor.id,
                )
                await self.db.commit()
                return email
        if pinned_mailbox_id:
            mailbox_uuid = uuid.UUID(pinned_mailbox_id)
            limit = await self.sender_settings.mailbox_daily_send_limit(email.organization_id, mailbox_uuid)
            sent_today = await self.emails.count_sent_today_for_mailbox(email.organization_id, mailbox_uuid)
        else:
            limit = await self.sender_settings.daily_send_limit(email.organization_id)
            sent_today = await self.emails.count_sent_today(email.organization_id)
        if sent_today >= limit:
            organization = await self.organizations.get_by_id(email.organization_id)
            next_slot = self._next_send_window_start(organization.timezone if organization else "UTC")
            await self.emails.update(
                email, {"current_status": "scheduled", "scheduled_at": next_slot}, updated_by=actor.id
            )
            await self.audit_log.record(
                organization_id=email.organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.UPDATE, resource_type="email", resource_id=None,
                changes={"event": "daily_send_limit_reached", "limit": limit, "deferred_to": next_slot.isoformat()},
            )
            await self.db.commit()
            return email

        # Send-window: only enforced for automated dispatch, not an explicit
        # "Send Now" click — see module docstring's judgment call.
        if not mark_failed_immediately:
            organization = await self.organizations.get_by_id(email.organization_id)
            if not await self._within_send_window(email, organization):
                return email  # left as-is; the scheduler reconsiders it next tick

        # Billing -> Plan Enforcement: `ai_emails_per_day` is a distinct
        # concept from the mailbox-level `daily_send_limit` above — it's a
        # per-organization-plan cap, not a per-mailbox-provider one, and
        # (unlike that limit) is surfaced as a clear, upgrade-oriented
        # rejection rather than a silent defer-to-tomorrow, so the frontend
        # can render the "Upgrade to Pro" prompt `PlanLimitExceededError.meta`
        # carries. Deliberately placed after every other early-return gate
        # above (suppression, mailbox daily limit, send-window) — a
        # reservation must only be taken immediately before dispatch is truly
        # about to happen, or an unrelated early return would strand a
        # consumed slot no send ever used. Atomic INCR-first — see
        # `EntitlementService.reserve_ai_email_send`'s docstring for why this,
        # not a plain count check, is what closes the concurrent-request
        # race; released in the `except EmailSendError` branch below if the
        # send that follows doesn't end up succeeding.
        if email.ai_generated:
            from app.exceptions.errors import PlanLimitExceededError
            from app.services.billing.entitlement_service import EntitlementService

            try:
                await EntitlementService(self.db).reserve_ai_email_send(email.organization_id)
            except PlanLimitExceededError as exc:
                await self.emails.update(
                    email, {"current_status": "failed", "send_error": str(exc)}, updated_by=actor.id
                )
                await self.audit_log.record(
                    organization_id=email.organization_id, actor_id=actor.id, actor_email=actor.email,
                    action=AuditActionEnum.UPDATE, resource_type="email", resource_id=email.id,
                    changes={"event": "email_send_failed", "reason": "ai_emails_per_day_limit_reached"},
                )
                await self.db.commit()
                raise

        # Sender Mailbox Management: a specific mailbox chosen at compose time
        # (Manual Email / AI Email / campaign step / test send) is tagged
        # onto the row's `personalization_data` — no schema migration needed,
        # this JSONB field already exists for exactly this kind of per-email
        # metadata (see `email_generation_service.py`'s `ai_output_id`
        # tagging). Absent that, `resolve_credentials` falls back to the
        # org's default mailbox.
        sender_mailbox_id = (email.personalization_data or {}).get("sender_mailbox_id")
        credentials = await self.sender_settings.resolve_credentials(
            email.organization_id, mailbox_id=uuid.UUID(sender_mailbox_id) if sender_mailbox_id else None
        )
        if sender_mailbox_id is None:
            # Stamp the mailbox this send actually resolved to, so Mailbox
            # Daily Activity can attribute it. Without this, only explicitly
            # routed emails would ever appear in a mailbox's counters and a
            # single-mailbox org's activity view would read zero across the
            # board. (Nothing is stamped when the send falls through to the
            # platform-level SMTP env fallback — there is no mailbox to
            # attribute it to.)
            resolved_mailbox = await self.sender_settings.resolve_default_mailbox(email.organization_id)
            if resolved_mailbox is not None:
                sender_mailbox_id = str(resolved_mailbox.id)
                await self.emails.update(
                    email,
                    {"personalization_data": {**(email.personalization_data or {}), "sender_mailbox_id": sender_mailbox_id}},
                )
        if credentials is None:
            if email.ai_generated:
                from app.services.billing.entitlement_service import EntitlementService

                await EntitlementService(self.db).release_ai_email_reservation(email.organization_id)
            message = "No outreach sending mailbox is configured for this organization."
            await self.emails.update(email, {"current_status": "failed", "send_error": message}, updated_by=actor.id)
            await self.audit_log.record(
                organization_id=email.organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.UPDATE, resource_type="email", resource_id=email.id,
                changes={"event": "email_send_failed", "reason": message},
            )
            await self.db.commit()
            raise EmailSendError(message)
        host, port, username, password, use_tls, encryption_type = credentials

        organization = await self.organizations.get_by_id(email.organization_id)
        # Two distinct bodies, and the difference matters a great deal:
        #
        #   `stored_*`  — content + compliance footer. This is what gets
        #                 persisted on the Email row and is therefore what the
        #                 CRM renders in the lead timeline / inbox thread.
        #   `wire_*`    — `stored_*` PLUS the open pixel and rewritten
        #                 click-tracking links. Handed to the SMTP client and
        #                 never written back to the database.
        #
        # Persisting the instrumented body instead (as this did previously)
        # made every email report itself as OPENED almost immediately: the
        # stored HTML still carried `<img src=".../track/open/{pixel}.png">`,
        # and the frontend renders stored bodies through
        # `sanitizeEmailHtml`, which deliberately allows `img`/`src`. So the
        # first teammate to open the lead in the CRM fetched the pixel from
        # their own browser — a genuine, correctly-recorded open event
        # against a request the recipient never made. Keeping tracking
        # instrumentation out of the stored body is what makes "opened" mean
        # the recipient opened it.
        stored_html, stored_text, unsubscribe_url = self._inject_compliance_footer(email, lead, organization)
        wire_html, wire_text = await EmailTrackingService(self.db).instrument_content(
            email, stored_html, stored_text, unsubscribe_url
        )
        # Threading headers must be resolved BEFORE dispatch, which is why
        # the conversation is attached here rather than only after a
        # successful send: `In-Reply-To`/`References` have to name the
        # Message-IDs of the earlier emails in this same thread, and those
        # only exist once the row is tied to its Conversation. Attaching
        # first also means a send that fails still leaves the email in the
        # right thread instead of orphaned.
        await self._attach_conversation(email, lead)
        thread_headers = await self._resolve_thread_headers(email)
        await self.emails.update(email, {"current_status": "sending"}, updated_by=actor.id)
        await self.db.commit()

        client = get_sender_client(
            "smtp", host=host, port=port, username=username, password=password, use_tls=use_tls,
            encryption_type=encryption_type,
        )
        try:
            result = await client.send(
                from_email=email.from_email, from_name=email.from_name,
                to_email=email.to_email, to_name=email.to_name, reply_to=email.reply_to,
                subject=email.subject, body_html=wire_html, body_text=wire_text,
                in_reply_to=thread_headers.in_reply_to, references=thread_headers.references,
                headers=self._list_unsubscribe_headers(email, lead),
            )
        except EmailSendError as exc:
            if email.ai_generated:
                from app.services.billing.entitlement_service import EntitlementService

                # This attempt's reservation must be released — it didn't
                # result in a sent email, so it must not consume today's
                # quota. If `_handle_send_failure` reschedules a retry, that
                # later attempt takes its own fresh reservation when it runs.
                await EntitlementService(self.db).release_ai_email_reservation(email.organization_id)
            return await self._handle_send_failure(email, exc, actor=actor, mark_failed_immediately=mark_failed_immediately)

        await self.emails.update(
            email,
            {
                "current_status": "sent", "sent_at": datetime.now(timezone.utc),
                "external_message_id": result.external_message_id,
                "body_html": stored_html, "body_text": stored_text, "sent_by": actor.id,
            },
            updated_by=actor.id,
        )
        await self._record_conversation_message(email)
        await EmailTrackingService(self.db).record_sent(email)
        if email.email_template_id:
            template = await self.templates.get_by_id(email.email_template_id, email.organization_id)
            if template is not None:
                template.total_sent += 1
                await self.db.flush()
        await self.activities.record(
            organization_id=email.organization_id, lead_id=lead.id, actor_id=actor.id,
            activity_type=ActivityTypeEnum.EMAIL_SENT,
            summary=f"Email sent to {lead.full_name} by {actor.full_name}",
            entity_type="email", entity_id=email.id, idempotency_key=f"email_sent:{email.id}",
            metadata={"campaign_id": str(email.campaign_id)} if getattr(email, "campaign_id", None) else None,
        )
        await self.notifications.create(
            organization_id=email.organization_id, user_id=lead.owner_id or actor.id,
            notification_type=NotificationTypeEnum.EMAIL_SENT.value,
            title="Email sent successfully",
            body=f"Your email to {lead.full_name} was sent.",
            entity_type="email", entity_id=email.id, action_url=f"/leads/{lead.id}",
        )
        fresh_lead = await self.leads.get_by_id(lead.id, lead.organization_id)
        if fresh_lead is not None and fresh_lead.status in (
            LeadStatusEnum.NEW.value, LeadStatusEnum.RESEARCHING.value,
            LeadStatusEnum.RESEARCH_DONE.value, LeadStatusEnum.EMAIL_GENERATED.value,
        ):
            await self.lead_service.update(
                fresh_lead, payload=LeadUpdateRequest(status=LeadStatusEnum.CONTACTED.value), actor=actor
            )
        await self.audit_log.record(
            organization_id=email.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="email", resource_id=email.id,
            changes={"event": "email_sent", "external_message_id": result.external_message_id},
        )
        await self.db.commit()

        if email.campaign_lead_id:
            # Campaigns module hook: resumes a sequence stalled at a DRAFT
            # awaiting approval (module 11's requires_approval=True path), and
            # is the same call the scheduler's own full-automation send path
            # uses right after this same `send_now()` succeeds — one place
            # "what's next" is computed either way. Deferred import avoids a
            # circular import (campaigns services call back into this one).
            from app.services.campaigns.campaign_scheduler_service import CampaignSchedulerService

            # `email.id` lets the scheduler close out this step's
            # CampaignStepRun (status SENT + sent_at) before computing the
            # next step — the monitor's "Email Sent" row comes from here.
            await CampaignSchedulerService(self.db).advance_after_send(email.campaign_lead_id, email.id)

        return await self.require_email(email.id, email.organization_id)

    async def _handle_send_failure(
        self, email: Email, exc: EmailSendError, *, actor: User, mark_failed_immediately: bool
    ) -> Email:
        new_retry_count = email.send_retry_count + 1
        max_retries = get_settings().outreach_send_max_retries
        if not mark_failed_immediately and new_retry_count <= max_retries:
            backoff_seconds = 60 * (2 ** (new_retry_count - 1))
            email = await self.emails.update(
                email,
                {
                    "current_status": "scheduled",
                    "scheduled_at": datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds),
                    "send_error": str(exc), "send_retry_count": new_retry_count,
                },
                updated_by=actor.id,
            )
            await self.db.commit()
            return email
        email = await self.emails.update(
            email, {"current_status": "failed", "send_error": str(exc), "send_retry_count": new_retry_count},
            updated_by=actor.id,
        )
        await self.audit_log.record(
            organization_id=email.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="email", resource_id=email.id,
            changes={"event": "email_send_failed", "error": str(exc), "retry_count": new_retry_count},
        )
        lead = await self.leads.get_by_id(email.lead_id, email.organization_id)
        if lead is not None:
            await self.notifications.create(
                organization_id=email.organization_id, user_id=lead.owner_id or actor.id,
                notification_type=NotificationTypeEnum.EMAIL_FAILED.value,
                title="Email failed to send",
                body=f"Your email to {lead.full_name} could not be delivered: {exc}",
                entity_type="email", entity_id=email.id, action_url=f"/leads/{lead.id}",
            )
        await self.db.commit()
        raise exc

    # ─── Suppression / limits / window helpers ───────────────────────────────────

    async def _suppression_reason(self, lead: Lead, email: Email) -> str | None:
        if lead.status in (LeadStatusEnum.UNSUBSCRIBED.value, LeadStatusEnum.BOUNCED.value):
            return f"Recipient has status '{lead.status}'."
        prior_bounce = await self.emails.get_prior_hard_bounce(email.organization_id, email.to_email)
        if prior_bounce is not None:
            return "This address has a prior hard bounce on file."
        return None

    def _next_send_window_start(self, org_timezone: str) -> datetime:
        settings = get_settings()
        try:
            tz = ZoneInfo(org_timezone or "UTC")
        except Exception:  # noqa: BLE001 — bad/unknown tz string, fall back safely
            tz = ZoneInfo("UTC")
        local_now = datetime.now(tz)
        next_day = (local_now + timedelta(days=1)).replace(
            hour=settings.outreach_default_send_start_hour, minute=0, second=0, microsecond=0
        )
        return next_day.astimezone(timezone.utc)

    async def _resolve_send_window(
        self, email: Email
    ) -> tuple[list[str], int, int, str] | None:
        """The window this email must land in, or `None` when it is exempt —
        a campaign with `respect_send_window=False` runs a precisely-timed
        autonomous sequence whose steps are minutes apart, so applying
        business hours to it would hold every step past 17:00 until the next
        morning and break the schedule the operator explicitly set."""
        if email.campaign_lead_id:
            campaign = await self.db.scalar(
                select(Campaign)
                .join(CampaignLead, CampaignLead.campaign_id == Campaign.id)
                .where(CampaignLead.id == email.campaign_lead_id)
            )
            if campaign is not None:
                if not campaign.respect_send_window:
                    return None
                return (campaign.send_days or _DEFAULT_SEND_DAYS, campaign.send_start_hour, campaign.send_end_hour, campaign.timezone)
        settings = get_settings()
        organization = await self.organizations.get_by_id(email.organization_id)
        return (
            _DEFAULT_SEND_DAYS, settings.outreach_default_send_start_hour,
            settings.outreach_default_send_end_hour, (organization.timezone if organization else "UTC"),
        )

    async def _within_send_window(self, email: Email, organization) -> bool:
        window = await self._resolve_send_window(email)
        if window is None:
            return True
        send_days, start_hour, end_hour, tz_name = window
        try:
            tz = ZoneInfo(tz_name or "UTC")
        except Exception:  # noqa: BLE001
            tz = ZoneInfo("UTC")
        local_now = datetime.now(tz)
        day_name = local_now.strftime("%A").lower()
        return day_name in send_days and start_hour <= local_now.hour < end_hour

    # ─── Compliance footer (CAN-SPAM: unsubscribe link + org identity) ──────────

    def _inject_compliance_footer(self, email: Email, lead: Lead, organization) -> tuple[str, str, str]:
        """Injected server-side at send time — never trusted from the
        AI-generated or user-edited body, so it can't be accidentally
        stripped or edited out. The stored Draft/AIOutput content stays pure;
        only the actually-dispatched (and then-persisted) body carries it."""
        settings = get_settings()
        token = create_unsubscribe_token(str(lead.id), str(email.organization_id))
        unsubscribe_url = f"{settings.frontend_url}/unsubscribe/{token}"
        org_name = organization.name if organization else "SalesPilot"
        address_parts = []
        if organization and organization.address:
            address_parts = [v for v in organization.address.values() if v]
        org_address = ", ".join(str(p) for p in address_parts) if address_parts else None

        html_footer = (
            '<hr style="margin-top:24px;border:none;border-top:1px solid #E5E7EB;" />'
            '<p style="margin-top:12px;font-size:12px;line-height:18px;color:#9CA3AF;">'
            f"{org_name}"
            + (f", {org_address}" if org_address else "")
            + f'<br />Don\'t want to hear from us? <a href="{unsubscribe_url}" style="color:#6B7280;">Unsubscribe</a>.'
            "</p>"
        )
        text_footer = (
            f"\n\n---\n{org_name}" + (f", {org_address}" if org_address else "")
            + f"\nUnsubscribe: {unsubscribe_url}"
        )
        return (email.body_html or "") + html_footer, (email.body_text or "") + text_footer, unsubscribe_url

    @staticmethod
    def _list_unsubscribe_headers(email: Email, lead: Lead) -> dict[str, str]:
        """RFC 2369 `List-Unsubscribe` plus RFC 8058 one-click
        `List-Unsubscribe-Post`. Gmail and Yahoo require both from bulk
        senders and show their own "Unsubscribe" button, which beats a spam
        report. The HTTPS target is the API's public `POST /unsubscribe/
        {token}` (the provider POSTs `List-Unsubscribe=One-Click` to it with
        no browser involved, so it must not point at the frontend page); the
        mailto target is a reply the inbound pipeline already treats as an
        unsubscribe."""
        settings = get_settings()
        token = create_unsubscribe_token(str(lead.id), str(email.organization_id))
        https_url = f"{settings.api_base_url.rstrip('/')}{settings.api_v1_prefix}/unsubscribe/{token}"
        targets = [f"<{https_url}>"]
        mailbox = email.reply_to or email.from_email
        if mailbox:
            targets.append(f"<mailto:{mailbox}?subject=unsubscribe>")
        return {
            "List-Unsubscribe": ", ".join(targets),
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }

    # ─── Conversation threading ─────────────────────────────────────────────────

    async def _resolve_thread_headers(self, email: Email) -> ThreadHeaders:
        """The RFC 5322 `In-Reply-To`/`References` pair for this send.

        These are what make a reply *reliably* attributable: the recipient's
        mail client copies our `Message-ID` into its own `In-Reply-To` and
        appends our `References` chain, so the inbound side can resolve the
        exact Email row a reply answers instead of guessing from
        sender/recipient addresses alone. Without them a threaded reply is
        indistinguishable from a fresh cold email to the same person.

        Only emails that actually reached the provider contribute — a draft
        or failed row has no `external_message_id` and never belonged to the
        thread as far as any mail client is concerned.
        """
        if not email.conversation_id:
            return ThreadHeaders(None, [])
        prior = await self.emails.list_thread_message_ids(email.conversation_id, exclude_email_id=email.id)
        # The prospect's own messages are part of the thread too. Replying to
        # their reply must name *it* as the parent (`In-Reply-To`), or their
        # mail client files our answer under our older email instead of under
        # what they just wrote. Machine messages (bounces, auto-replies) are
        # not part of the conversation and are left out.
        inbound = await self._thread_inbound_message_ids(email.conversation_id)
        if inbound:
            merged = sorted(
                [(at, mid) for at, mid in await self._thread_outbound_message_times(email.conversation_id, email.id)]
                + inbound,
                key=lambda item: item[0],
            )
            prior = [mid for _at, mid in merged]
        if not prior:
            return ThreadHeaders(None, [])
        # `References` is the whole ancestry oldest-first; `In-Reply-To` is
        # the single immediate parent (the newest message in the thread).
        return ThreadHeaders(in_reply_to=prior[-1], references=list(prior))

    async def _thread_inbound_message_ids(self, conversation_id: uuid.UUID) -> list[tuple[datetime, str]]:
        rows = await self.db.execute(
            select(Message.received_at, Message.external_message_id)
            .where(
                Message.conversation_id == conversation_id,
                Message.external_message_id.is_not(None),
                Message.kind.in_(("reply", "unsubscribe", "unmatched")),
            )
            .order_by(Message.received_at.asc())
        )
        return [(at, mid) for at, mid in rows.all()]

    async def _thread_outbound_message_times(
        self, conversation_id: uuid.UUID, exclude_email_id: uuid.UUID
    ) -> list[tuple[datetime, str]]:
        rows = await self.db.execute(
            select(Email.sent_at, Email.created_at, Email.external_message_id)
            .where(
                Email.conversation_id == conversation_id, Email.external_message_id.is_not(None),
                Email.id != exclude_email_id,
            )
            .order_by(Email.created_at.asc())
        )
        return [(sent_at or created_at, mid) for sent_at, created_at, mid in rows.all()]

    async def _attach_conversation(self, email: Email, lead: Lead) -> None:
        """Thread membership only — deliberately does NOT touch the
        conversation's counters.

        This runs *before* dispatch, because `_resolve_thread_headers` needs
        the thread to exist in order to build `References`. Bumping
        `message_count`/`last_message_at` here as well would count a message
        that has not been sent yet and may still fail, so those live in
        `_record_conversation_message`, called only after the provider
        accepts the send."""
        if email.conversation_id:
            return
        conversation = await self.db.scalar(
            select(Conversation).where(
                Conversation.organization_id == email.organization_id,
                Conversation.lead_id == lead.id,
                Conversation.is_active.is_(True),
            )
        )
        if conversation is None:
            conversation = Conversation(
                organization_id=email.organization_id, lead_id=lead.id, subject=email.subject,
                is_active=True, last_message_at=None, message_count=0,
            )
            self.db.add(conversation)
            await self.db.flush()
        email.conversation_id = conversation.id
        await self.db.flush()

    async def _record_conversation_message(self, email: Email) -> None:
        """Counts this email against its thread, once it has actually been
        dispatched."""
        if not email.conversation_id:
            return
        conversation = await self.db.get(Conversation, email.conversation_id)
        if conversation is None:
            return
        conversation.last_message_at = datetime.now(timezone.utc)
        conversation.message_count += 1
        # Unified Inbox: the thread remembers the mailbox and campaign it runs
        # through (for filters, and so a reply goes out from the same inbox),
        # and an answer from us means it no longer waits for one.
        mailbox_id = (email.personalization_data or {}).get("sender_mailbox_id")
        if conversation.mailbox_id is None and mailbox_id:
            conversation.mailbox_id = uuid.UUID(mailbox_id)
        if conversation.campaign_id is None and email.campaign_lead_id:
            conversation.campaign_id = await self.db.scalar(
                select(CampaignLead.campaign_id).where(CampaignLead.id == email.campaign_lead_id)
            )
        if email.source == "manual_reply":
            conversation.needs_reply = False
        await self.db.flush()

    # ─── Unsubscribe ────────────────────────────────────────────────────────────

    async def get_unsubscribe_info(self, lead_id: uuid.UUID, organization_id: uuid.UUID) -> dict:
        lead = await self.leads.get_by_id(lead_id, organization_id)
        if lead is None:
            raise NotFoundError("This link is invalid or has expired.")
        organization = await self.organizations.get_by_id(organization_id)
        return {
            "lead_first_name": lead.first_name,
            "organization_name": organization.name if organization else "SalesPilot",
            "already_unsubscribed": lead.status == LeadStatusEnum.UNSUBSCRIBED.value,
        }

    async def process_unsubscribe(self, lead_id: uuid.UUID, organization_id: uuid.UUID) -> dict:
        lead = await self.leads.get_by_id(lead_id, organization_id)
        if lead is None:
            raise NotFoundError("This link is invalid or has expired.")
        if lead.status != LeadStatusEnum.UNSUBSCRIBED.value:
            try:
                system_user = await resolve_org_owner(self.db, organization_id)
            except NotFoundError as exc:
                raise NotFoundError("This link is invalid or has expired.") from exc
            await suppress_lead(
                self.db, lead, status=LeadStatusEnum.UNSUBSCRIBED,
                audit_event="unsubscribe_processed", actor=system_user,
            )
            await self.db.commit()
        organization = await self.organizations.get_by_id(organization_id)
        return {"lead_first_name": lead.first_name, "organization_name": organization.name if organization else "SalesPilot"}
