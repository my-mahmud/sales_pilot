"""
Campaigns -> the sequence-execution engine. `execute_step` is the worker
task's entry point (one CampaignLead at a time); `advance_after_send` is the
shared "compute the next step" helper called both from the automation send
path here AND from `EmailSendingService._attempt_send`'s success hook when a
sequence-linked Draft is manually approved-then-sent — both converge on the
same logic instead of duplicating it, per the module spec.

Two execution modes share this one engine:

- **Autonomous** (`requires_approval=False`): research -> personalize ->
  generate -> send, with no human in the loop. An AI failure is retried
  against the campaign's own retry policy (`max_retries` /
  `retry_delay_seconds`, exponential) and, once exhausted, abandons *that
  step* and moves the lead on rather than killing the campaign.
- **Reviewed** (`requires_approval=True`): identical up to generation, then
  parks the Draft and waits for a human. Resumption comes back through
  `advance_after_send`.

Every step, in either mode, is bracketed by a `CampaignStepRun` row: claimed
under a row lock before any work starts, and updated as it moves through
processing -> ai_processing -> email_generated -> sending -> sent. That row
is both the exactly-once guard (a redelivered Celery message finds the run
already claimed and no-ops) and the campaign monitor's data source.

Orchestration only: generation goes through `EmailGenerationService`, sending
through `EmailSendingService`, engagement checks through
`email_status_resolver`/`lead_status_resolver` — nothing here reimplements
any of that.
"""

import asyncio
import random
import time
import uuid
from datetime import datetime, timedelta, timezone

from jinja2 import Environment, Undefined
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.ai.models import AIOutput
from app.models.campaigns.models import Campaign, CampaignLead, CampaignStepRun, SequenceStep
from app.models.communication.models import Email
from app.models.crm.models import Lead
from app.models.remaining_domains import Integration
from app.models.enums import (
    ActivityTypeEnum,
    AIJobStatusEnum,
    AuditActionEnum,
    CampaignLeadStatusEnum,
    CampaignStatusEnum,
    CampaignStepRunStatusEnum,
    EmailStatusEnum,
    EmailTemplateTypeEnum,
    EmailToneEnum,
    LeadStatusEnum,
    NotificationTypeEnum,
    SequenceStepTypeEnum,
)
from app.repositories.activity_repository import ActivityRepository
from app.repositories.ai_job_repository import AIJobRepository
from app.repositories.ai_output_repository import AIOutputRepository
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.campaign_lead_repository import CampaignLeadRepository
from app.repositories.campaign_repository import CampaignRepository
from app.repositories.campaign_step_run_repository import CampaignStepRunRepository
from app.repositories.email_repository import EmailRepository
from app.repositories.lead_repository import LeadRepository
from app.repositories.notification_repository import NotificationRepository
from app.repositories.sequence_repository import SequenceRepository
from app.services.ai.email_generation_service import EmailGenerationService
from app.services.campaigns.campaign_settings import get_requires_approval
from app.services.campaigns.audience_rules import (
    HELD_PREFIX, describe_block, rules_for_campaign, verification_block_reason,
)
from app.services.campaigns.mailbox_pool import MailboxPoolService
from app.services.campaigns.send_window import next_run_at
from app.services.campaigns.sequence_service import split_condition
from app.services.email import email_status_resolver
from app.services.email.email_sender_settings_service import EmailSenderSettingsService
from app.services.email.email_sending_service import EmailSendingService
from app.services.lead_status_resolver import has_reached as lead_has_reached
from app.services.system_actor import resolve_org_owner

_ACTIVE_CAMPAIGN_LEAD_STATUSES = {CampaignLeadStatusEnum.ENROLLED.value, CampaignLeadStatusEnum.IN_PROGRESS.value}
_ENGAGEMENT_MILESTONES: dict[str, EmailStatusEnum] = {
    "sent": EmailStatusEnum.SENT,
    "delivered": EmailStatusEnum.DELIVERED,
    "opened": EmailStatusEnum.OPENED,
    "clicked": EmailStatusEnum.CLICKED,
}


class StepRetry(Exception):
    """Raised internally when a step failed in a way worth retrying. Carries
    the reason so the step run and the enrollment both record it."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class CampaignSchedulerService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.campaign_leads = CampaignLeadRepository(db)
        self.step_runs = CampaignStepRunRepository(db)
        self.sequences = SequenceRepository(db)
        self.campaigns = CampaignRepository(db)
        self.leads = LeadRepository(db)
        self.emails = EmailRepository(db)
        self.ai_jobs = AIJobRepository(db)
        self.ai_outputs = AIOutputRepository(db)
        self.notifications = NotificationRepository(db)
        self.activities = ActivityRepository(db)
        self.audit_log = AuditLogRepository(db)
        self.email_generation = EmailGenerationService(db)
        self.email_sending = EmailSendingService(db)
        self.sender_settings = EmailSenderSettingsService(db)
        self.mailbox_pool = MailboxPoolService(db)

    # ─── Entry point (worker task) ─────────────────────────────────────────────

    async def execute_step(self, campaign_lead_id: uuid.UUID) -> None:
        campaign_lead = await self.campaign_leads.get_for_processing(campaign_lead_id)
        if campaign_lead is None or campaign_lead.status not in _ACTIVE_CAMPAIGN_LEAD_STATUSES:
            return  # already terminal/paused, or the row vanished — safe no-op

        lead = campaign_lead.lead
        campaign = campaign_lead.campaign
        if lead is None or campaign is None:
            return

        if await self._auto_stop_if_needed(campaign_lead, lead):
            return

        if campaign.status != CampaignStatusEnum.ACTIVE.value:
            # Paused/archived between the claim and now. `claim_due_batch`
            # already excludes non-active campaigns, so this is the narrow
            # race only — restore the schedule so resuming loses nothing.
            await self.campaign_leads.update(campaign_lead, {"next_action_at": datetime.now(timezone.utc)})
            await self.db.commit()
            return

        step = campaign_lead.next_step
        if step is None:
            await self._complete(campaign_lead, campaign)
            return

        run = await self.step_runs.get_or_create(
            organization_id=campaign_lead.organization_id,
            campaign_id=campaign.id,
            campaign_lead_id=campaign_lead.id,
            lead_id=lead.id,
            step=step,
            scheduled_at=campaign_lead.next_action_at or datetime.now(timezone.utc),
        )
        if not await self.step_runs.claim(run):
            # Already sent/skipped/cancelled, or another worker holds it. This
            # is the exactly-once guard doing its job — do NOT advance the
            # sequence here, the holder will.
            await self.db.commit()
            return
        await self.campaign_leads.update(
            campaign_lead, {"last_processed_at": datetime.now(timezone.utc), "last_error": None}
        )
        await self.db.commit()

        rules, content_source = split_condition(step.condition)
        if await self._should_skip(rules, lead, campaign):
            await self.step_runs.update(run, {"status": CampaignStepRunStatusEnum.SKIPPED.value})
            await self.db.commit()
            await self._advance_to_next_step(campaign_lead, step, campaign)
            return

        try:
            if step.step_type == SequenceStepTypeEnum.WAIT.value:
                await self.step_runs.update(
                    run,
                    {"status": CampaignStepRunStatusEnum.SKIPPED.value, "sent_at": datetime.now(timezone.utc)},
                )
                await self.db.commit()
                await self._advance_to_next_step(campaign_lead, step, campaign)
            elif step.step_type == SequenceStepTypeEnum.TASK.value:
                await self._execute_task_step(campaign, lead, step)
                await self.step_runs.update(
                    run,
                    {"status": CampaignStepRunStatusEnum.SKIPPED.value, "sent_at": datetime.now(timezone.utc)},
                )
                await self.db.commit()
                await self._advance_to_next_step(campaign_lead, step, campaign)
            elif step.step_type == SequenceStepTypeEnum.EMAIL.value:
                await self._execute_email_step(campaign_lead, step, lead, campaign, content_source, run)
            else:
                # Unsupported types are rejected at creation time — defensive
                # fallback only, never reached in practice.
                await self.step_runs.update(run, {"status": CampaignStepRunStatusEnum.SKIPPED.value})
                await self.db.commit()
                await self._advance_to_next_step(campaign_lead, step, campaign)
        except StepRetry as retry:
            await self._handle_step_failure(campaign_lead, campaign, step, run, retry.reason)

    # ─── Retry policy ───────────────────────────────────────────────────────────

    async def _handle_step_failure(
        self,
        campaign_lead: CampaignLead,
        campaign: Campaign,
        step: SequenceStep,
        run: CampaignStepRun,
        reason: str,
    ) -> None:
        """A failed step never kills the campaign. It is retried up to
        `campaign.max_retries` with exponential backoff off
        `campaign.retry_delay_seconds`; once exhausted the step is marked
        FAILED and the lead moves on to the next step, so one lead's bad
        research or one flaky provider call can't strand the whole sequence.

        Retries re-arm `next_action_at` on the *same* `next_step_id`, so the
        ordinary beat -> claim -> execute path picks the work back up: there
        is no second retry mechanism to keep in sync, and a process that dies
        mid-retry simply resumes from the database like everything else."""
        attempt = run.retry_count + 1
        max_retries = max(campaign.max_retries or 0, 0)

        if attempt <= max_retries:
            backoff = max(campaign.retry_delay_seconds or 60, 1) * (2 ** (attempt - 1))
            retry_at = self._schedule(campaign, datetime.now(timezone.utc) + timedelta(seconds=backoff))
            await self.step_runs.update(
                run,
                {
                    "status": CampaignStepRunStatusEnum.SCHEDULED.value,
                    "retry_count": attempt,
                    "error_message": reason,
                    "scheduled_at": retry_at,
                },
            )
            await self.campaign_leads.update(
                campaign_lead,
                {
                    "status": CampaignLeadStatusEnum.IN_PROGRESS.value,
                    "next_step_id": step.id,
                    "next_action_at": retry_at,
                    "last_error": reason,
                },
            )
            await self.db.commit()
            return

        await self.step_runs.update(
            run,
            {
                "status": CampaignStepRunStatusEnum.FAILED.value,
                "retry_count": attempt,
                "error_message": reason,
            },
        )
        await self.audit_log.record(
            organization_id=campaign.organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.UPDATE, resource_type="campaign_step_run", resource_id=run.id,
            changes={
                "event": "campaign_step_abandoned", "reason": reason,
                "attempts": attempt, "step_order": step.step_order,
            },
        )
        await self.campaign_leads.update(campaign_lead, {"last_error": reason})
        await self.db.commit()
        # Abandon this step, keep the sequence alive.
        await self._advance_to_next_step(campaign_lead, step, campaign)

    async def retry_step_run(self, run: CampaignStepRun) -> CampaignStepRun:
        """Operator-triggered retry of a FAILED step run (the monitor's
        "Retry" action). Re-arms the enrollment on that same step and lets
        the ordinary scheduler pass execute it."""
        campaign_lead = await self.campaign_leads.get_by_id(run.campaign_lead_id, run.organization_id)
        if campaign_lead is None:
            return run
        now = datetime.now(timezone.utc)
        await self.step_runs.update(
            run,
            {
                "status": CampaignStepRunStatusEnum.SCHEDULED.value,
                "error_message": None, "scheduled_at": now, "started_at": None,
            },
        )
        await self.campaign_leads.update(
            campaign_lead,
            {
                "status": CampaignLeadStatusEnum.IN_PROGRESS.value,
                "next_step_id": run.sequence_step_id,
                "next_action_at": now,
                "last_error": None,
            },
        )
        await self.db.commit()
        return run

    # ─── Auto-stop ──────────────────────────────────────────────────────────────

    async def _auto_stop_if_needed(self, campaign_lead: CampaignLead, lead: Lead) -> bool:
        """The single most important correctness rule in this module: never
        touch a lead again once they've replied, unsubscribed, bounced, or
        already booked a meeting. Checked first, before anything else."""
        new_status: CampaignLeadStatusEnum | None = None
        if lead.status == LeadStatusEnum.UNSUBSCRIBED.value:
            new_status = CampaignLeadStatusEnum.OPTED_OUT
        elif lead.status == LeadStatusEnum.BOUNCED.value:
            new_status = CampaignLeadStatusEnum.BOUNCED
        elif lead_has_reached(lead.status, LeadStatusEnum.DEMO_SCHEDULED):
            new_status = CampaignLeadStatusEnum.MEETING_BOOKED
        elif lead_has_reached(lead.status, LeadStatusEnum.REPLIED):
            new_status = CampaignLeadStatusEnum.REPLIED

        if new_status is None:
            return False

        await self.campaign_leads.update(
            campaign_lead,
            {"status": new_status.value, "completed_at": datetime.now(timezone.utc), "next_action_at": None},
        )
        await self.activities.record(
            organization_id=campaign_lead.organization_id, lead_id=lead.id, actor_id=None,
            activity_type=ActivityTypeEnum.BULK_ACTION,
            summary=f"Sequence auto-stopped ({new_status.value}) for {lead.full_name}",
        )
        await self.db.commit()
        return True

    # ─── Conditional skip ───────────────────────────────────────────────────────

    async def _should_skip(self, rules: dict, lead: Lead, campaign: Campaign) -> bool:
        skip_if = rules.get("skip_if")
        only_if = rules.get("only_if")
        if not skip_if and not only_if:
            return False

        latest_email = await self.emails.get_latest_for_lead_in_campaign(lead.id, campaign.id)

        def _reached(milestone_key: str) -> bool:
            if milestone_key == "replied":
                return lead_has_reached(lead.status, LeadStatusEnum.REPLIED)
            email_milestone = _ENGAGEMENT_MILESTONES.get(milestone_key)
            if email_milestone is None or latest_email is None:
                return False
            return email_status_resolver.has_reached(latest_email.current_status, email_milestone)

        if skip_if and _reached(skip_if):
            return True
        if only_if and not _reached(only_if):
            return True
        return False

    # ─── Step execution ─────────────────────────────────────────────────────────

    async def _execute_task_step(self, campaign: Campaign, lead: Lead, step: SequenceStep) -> None:
        """No Task domain exists in this schema — a Notification stands in
        for a reminder, per the module spec's explicit scope call."""
        owner_id = lead.owner_id or campaign.owner_id
        if owner_id is None:
            return
        await self.notifications.create(
            organization_id=campaign.organization_id, user_id=owner_id,
            notification_type=NotificationTypeEnum.SYSTEM.value,
            title=f"Campaign task: {campaign.name}",
            body=f"A task step is due for {lead.full_name} in '{campaign.name}'.",
            entity_type="lead", entity_id=lead.id, action_url=f"/leads/{lead.id}",
        )

    async def _execute_email_step(
        self,
        campaign_lead: CampaignLead,
        step: SequenceStep,
        lead: Lead,
        campaign: Campaign,
        content_source: str,
        run: CampaignStepRun,
    ) -> None:
        if not lead.email:
            # Not retryable — no amount of waiting gives this lead an address.
            await self.step_runs.update(
                run,
                {
                    "status": CampaignStepRunStatusEnum.FAILED.value,
                    "error_message": "Lead has no email address on file.",
                },
            )
            await self.audit_log.record(
                organization_id=campaign.organization_id, actor_id=None, actor_email=None,
                action=AuditActionEnum.UPDATE, resource_type="campaign_lead", resource_id=campaign_lead.id,
                changes={"event": "campaign_step_skipped_no_email", "lead_id": str(lead.id)},
            )
            await self.db.commit()
            await self._advance_to_next_step(campaign_lead, step, campaign)
            return

        # Verification gate — the same rule the enrollment pre-flight applies
        # (`audience_rules`), re-checked here because an address can go bad
        # or stale while the lead waits in the queue. Checked before any AI
        # generation, so a held lead costs nothing.
        rules = rules_for_campaign(campaign)
        if rules is not None:
            block = verification_block_reason(lead, rules, check_staleness=not campaign_lead.current_step_order)
            if block is not None:
                await self._hold(campaign_lead, step, run, f"{HELD_PREFIX}{describe_block(block).lower()}.")
                return

        sent_today = await self.emails.count_sent_today_for_campaign(campaign.id)
        if sent_today >= campaign.daily_send_limit:
            # Not a failure — defer without consuming a retry. The step run
            # goes back to SCHEDULED so tomorrow's pass re-claims it.
            next_slot = self._schedule(campaign, datetime.now(timezone.utc) + timedelta(days=1))
            await self.step_runs.update(
                run,
                {
                    "status": CampaignStepRunStatusEnum.SCHEDULED.value, "scheduled_at": next_slot,
                    "started_at": None,
                    "error_message": f"Campaign daily send limit ({campaign.daily_send_limit}) reached.",
                },
            )
            await self.campaign_leads.update(
                campaign_lead,
                {
                    "status": CampaignLeadStatusEnum.IN_PROGRESS.value,
                    "next_step_id": step.id, "next_action_at": next_slot,
                },
            )
            await self.db.commit()
            return

        # Mailbox pool (M4): the lead's own mailbox if it has one, else the
        # least-loaded pool mailbox with room today. A full mailbox is a
        # wait, never a failure; a paused one holds the lead.
        choice = await self.mailbox_pool.choose(campaign, campaign_lead)
        if choice.outcome == "full":
            await self._defer(
                campaign_lead, step, run, self._tomorrow(campaign),
                "Sending mailbox reached today's cap (daily limit or ramp-up); continues tomorrow.",
            )
            return
        if choice.outcome == "paused":
            await self._hold(campaign_lead, step, run, f"{HELD_PREFIX}its sending mailbox is paused.")
            return
        if choice.outcome == "health_paused":
            # Not a hold: nothing is wrong with the lead. It checks back
            # hourly and goes out as soon as someone resumes the mailbox.
            await self._defer(
                campaign_lead, step, run, self._schedule(campaign, datetime.now(timezone.utc) + timedelta(hours=1)),
                "Waiting: the sending mailbox was paused by its health check.",
            )
            return
        mailbox = choice.mailbox
        if mailbox is not None and campaign_lead.assigned_mailbox_id is None:
            # Pinned on the lead's first email and never changed afterwards,
            # so every follow-up threads under it and the reply comes back to
            # the same inbox.
            await self.campaign_leads.update(campaign_lead, {"assigned_mailbox_id": mailbox.id})
            await self.db.commit()

        if mailbox is not None and not get_requires_approval(campaign):
            # Pacing: a random 2-8 minute gap between this mailbox's sends.
            # Reserved before any AI work so a deferred step costs nothing.
            free_at = await self.mailbox_pool.reserve_send_slot(mailbox.id)
            await self.db.commit()
            if free_at is not None:
                await self._defer(
                    campaign_lead, step, run, self._schedule(campaign, free_at),
                    "Pacing: waiting for the sending mailbox's next free slot.",
                )
                return

        actor = await resolve_org_owner(self.db, campaign.organization_id)
        from_email, from_name, mailbox_id = await self._resolve_sender_identity(campaign, actor, mailbox)
        await self.step_runs.update(run, {"sender_mailbox_id": mailbox_id})

        if content_source == "ai_personalized":
            email = await self._generate_ai_email(
                campaign_lead, lead, campaign, run, actor=actor, from_email=from_email, from_name=from_name
            )
        else:
            email = await self._create_email_from_template(
                campaign_lead, step, lead, campaign, from_email=from_email, from_name=from_name
            )
        if email is None:
            raise StepRetry("Email content could not be produced for this step.")

        personalization = dict(email.personalization_data or {})
        if mailbox_id is not None:
            # Routes this send through the campaign's chosen mailbox — the
            # same JSONB key `EmailSendingService` reads at dispatch time and
            # Mailbox Daily Activity counts against.
            personalization["sender_mailbox_id"] = str(mailbox_id)
        await self.emails.update(
            email,
            {
                "campaign_lead_id": campaign_lead.id, "sequence_step_id": step.id,
                "personalization_data": personalization or None,
            },
        )
        await self.step_runs.update(
            run,
            {
                "status": CampaignStepRunStatusEnum.EMAIL_GENERATED.value,
                "email_id": email.id, "generated_at": datetime.now(timezone.utc),
            },
        )
        await self.db.commit()

        if get_requires_approval(campaign):
            owner_id = lead.owner_id or campaign.owner_id
            if owner_id:
                await self.notifications.create(
                    organization_id=campaign.organization_id, user_id=owner_id,
                    notification_type=NotificationTypeEnum.AI_EMAIL_GENERATED.value,
                    title="Sequence email awaiting approval",
                    body=f"A draft for {lead.full_name} in '{campaign.name}' is ready to review.",
                    entity_type="email", entity_id=email.id, action_url=f"/leads/{lead.id}",
                )
            await self.step_runs.update(run, {"status": CampaignStepRunStatusEnum.AWAITING_APPROVAL.value})
            await self.campaign_leads.update(
                campaign_lead, {"status": CampaignLeadStatusEnum.IN_PROGRESS.value, "next_action_at": None}
            )
            await self.db.commit()
            # Stalled by design until a human approves & sends the Draft —
            # `EmailSendingService._attempt_send`'s success hook calls
            # `advance_after_send` at that point, resuming the sequence.
            return

        # Full automation: send immediately, no approval screen.
        await self.step_runs.update(run, {"status": CampaignStepRunStatusEnum.SENDING.value})
        await self.db.commit()
        try:
            await self.email_sending.send_now(campaign.organization_id, email.id, actor=actor)
        except Exception as exc:  # noqa: BLE001 — every send failure reason is already recorded on the Email row
            raise StepRetry(f"Send failed: {exc}") from exc
        # On success, `_attempt_send`'s hook already called `advance_after_send`
        # (which also marks this run SENT) — nothing more to do here.

    async def _defer(
        self, campaign_lead: CampaignLead, step: SequenceStep, run: CampaignStepRun, until: datetime, reason: str
    ) -> None:
        """Put this step back in the queue for `until` without consuming a
        retry: a cap or a pacing gap is a wait, not a failure."""
        await self.step_runs.update(
            run,
            {
                "status": CampaignStepRunStatusEnum.SCHEDULED.value, "scheduled_at": until,
                "started_at": None, "error_message": reason,
            },
        )
        await self.campaign_leads.update(
            campaign_lead,
            {
                "status": CampaignLeadStatusEnum.IN_PROGRESS.value
                if campaign_lead.current_step_order
                else campaign_lead.status,
                "next_step_id": step.id, "next_action_at": until,
            },
        )
        await self.db.commit()

    def _tomorrow(self, campaign: Campaign) -> datetime:
        """The first slot after the daily counters reset (they count from UTC
        midnight), spread over a few minutes so a whole pool of deferred
        leads does not fire in the same second."""
        now = datetime.now(timezone.utc)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return self._schedule(campaign, midnight + timedelta(seconds=random.randint(0, 900)))

    async def _hold(
        self, campaign_lead: CampaignLead, step: SequenceStep, run: CampaignStepRun, reason: str
    ) -> None:
        """Park the enrollment on this step without sending or failing it. It
        stays PAUSED until someone resumes it (one lead, or "resume held" for
        the campaign after verifying), which re-arms this same step."""
        await self.step_runs.update(
            run, {"status": CampaignStepRunStatusEnum.SCHEDULED.value, "started_at": None, "error_message": reason}
        )
        await self.campaign_leads.update(
            campaign_lead,
            {
                "status": CampaignLeadStatusEnum.PAUSED.value, "next_step_id": step.id,
                "next_action_at": None, "last_error": reason,
            },
        )
        await self.audit_log.record(
            organization_id=campaign_lead.organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.UPDATE, resource_type="campaign_lead", resource_id=campaign_lead.id,
            changes={"event": "campaign_lead_held", "reason": reason, "step_order": step.step_order},
        )
        await self.db.commit()

    async def _resolve_sender_identity(
        self, campaign: Campaign, actor, mailbox: Integration | None
    ) -> tuple[str, str | None, uuid.UUID | None]:
        """The mailbox the pool chose wins; otherwise fall back to the
        campaign owner / org owner identity that was used before per-campaign
        mailboxes existed."""
        if mailbox is not None:
            try:
                mailbox_email, mailbox_from_name, _reply_to = await self.sender_settings.get_mailbox_identity(
                    campaign.organization_id, mailbox.id
                )
            except Exception:  # noqa: BLE001 — mailbox deleted/disconnected mid-campaign; fall through to the owner identity
                mailbox_email = ""
                mailbox_from_name = None
            if mailbox_email:
                owner_name = campaign.owner.full_name if campaign.owner else actor.full_name
                return mailbox_email, (mailbox_from_name or owner_name), mailbox.id

        from_email = campaign.owner.email if campaign.owner else actor.email
        from_name = campaign.owner.full_name if campaign.owner else actor.full_name
        return from_email, from_name, None

    async def _create_email_from_template(
        self, campaign_lead: CampaignLead, step: SequenceStep, lead: Lead, campaign: Campaign,
        *, from_email: str, from_name: str | None,
    ) -> Email | None:
        template = step.email_template
        if template is None:
            await self.audit_log.record(
                organization_id=campaign.organization_id, actor_id=None, actor_email=None,
                action=AuditActionEnum.UPDATE, resource_type="campaign_lead", resource_id=campaign_lead.id,
                changes={"event": "campaign_step_missing_template", "step_id": str(step.id)},
            )
            await self.db.commit()
            return None

        variables = _render_context(lead)
        subject = step.subject_override or _render(template.subject, variables)
        body_html = step.body_override or _render(template.body_html, variables)
        body_text = _render(template.body_text, variables) if template.body_text else None

        email = await self.emails.create(
            organization_id=campaign.organization_id, lead_id=lead.id,
            from_email=from_email, from_name=from_name, to_email=lead.email, to_name=lead.full_name,
            subject=subject, body_html=body_html, body_text=body_text,
            current_status=EmailStatusEnum.DRAFT.value, ai_generated=False, email_template_id=template.id,
        )
        await self.db.commit()
        return email

    async def _generate_ai_email(
        self, campaign_lead: CampaignLead, lead: Lead, campaign: Campaign, run: CampaignStepRun,
        *, actor, from_email: str, from_name: str | None,
    ) -> Email | None:
        """Runs the full AI job — company research, prospect analysis and
        email copy all flow from the organization's configured system prompt
        (`EmailGenerationService` -> `AIJobService` -> the active
        `PromptVersion`), which is exactly the knob the operator is meant to
        use to control how the AI does this job."""
        template_type = (
            EmailTemplateTypeEnum.COLD_OUTREACH if campaign_lead.current_step_order == 0
            else EmailTemplateTypeEnum.FOLLOW_UP
        )
        await self.step_runs.update(run, {"status": CampaignStepRunStatusEnum.AI_PROCESSING.value})
        await self.db.commit()

        try:
            job = await self.email_generation.generate_email(
                campaign.organization_id, lead.id, actor=actor, template_type=template_type,
                tone=EmailToneEnum.PROFESSIONAL, variant_count=1,
            )
        except Exception as exc:  # noqa: BLE001 — research not ready, plan limit, provider error: all retryable
            await self.step_runs.update(
                run, {"ai_status": AIJobStatusEnum.FAILED.value, "error_message": str(exc)}
            )
            await self.db.commit()
            raise StepRetry(f"AI generation could not start: {exc}") from exc

        await self.step_runs.update(run, {"ai_job_id": job.id, "ai_status": job.status})
        await self.db.commit()

        output = await self._wait_for_variant(job.id, campaign.organization_id)
        if output is None:
            final_job = await self.ai_jobs.get_by_id(job.id, campaign.organization_id)
            await self.step_runs.update(
                run,
                {
                    "ai_status": (final_job.status if final_job else AIJobStatusEnum.FAILED.value),
                    "error_message": (final_job.error_message if final_job else None) or "AI generation produced no email variant.",
                },
            )
            await self.audit_log.record(
                organization_id=campaign.organization_id, actor_id=None, actor_email=None,
                action=AuditActionEnum.UPDATE, resource_type="campaign_lead", resource_id=campaign_lead.id,
                changes={"event": "campaign_step_ai_generation_failed", "ai_job_id": str(job.id)},
            )
            await self.db.commit()
            raise StepRetry("AI generation produced no email variant.")

        await self.step_runs.update(run, {"ai_status": AIJobStatusEnum.COMPLETED.value})
        # `approve_variant` is a content-materialization step here, not a
        # human gate: in autonomous mode nobody is asked, the DRAFT it creates
        # is sent moments later by the caller. Reused rather than
        # reimplemented so AI-drafted campaign emails carry the identical
        # AIOutput linkage, template handling and lead-status side effects as
        # a hand-approved one.
        return await self.email_generation.approve_variant(
            campaign.organization_id, output.id, actor=actor, from_email=from_email, from_name=from_name,
        )

    async def _wait_for_variant(self, job_id: uuid.UUID, organization_id: uuid.UUID) -> AIOutput | None:
        """Polls for the AIOutput row rather than calling `EmailGenerationService.
        finalize()` itself — that would race the SAME job's own dispatched
        finalize task (see `generate_email`'s eager/async branch) into
        creating duplicate variants. Whichever path's `finalize()` runs, this
        just waits for its result."""
        settings = get_settings()
        timeout_seconds = settings.ai_job_timeout_seconds * (settings.ai_max_retries + 1) + 60
        deadline = time.monotonic() + timeout_seconds
        while True:
            output = await self.ai_outputs.get_latest_for_job(job_id, organization_id, output_type="email_variant")
            if output is not None:
                return output
            job = await self.ai_jobs.get_by_id(job_id, organization_id)
            if job is not None and job.status in (AIJobStatusEnum.FAILED, AIJobStatusEnum.CANCELLED):
                return None
            if time.monotonic() > deadline:
                return None
            await asyncio.sleep(2)

    # ─── Advance / complete ─────────────────────────────────────────────────────

    async def advance_after_send(self, campaign_lead_id: uuid.UUID, email_id: uuid.UUID | None = None) -> None:
        """Called both by this service's own automation send path (via the
        `_attempt_send` hook, same call stack) and externally by
        `EmailSendingService._attempt_send` when a sequence-linked Draft is
        manually approved and sent later — the single place "what's next"
        is computed, so both paths never drift apart."""
        campaign_lead = await self.campaign_leads.get_for_processing(campaign_lead_id)
        if campaign_lead is None or campaign_lead.next_step is None:
            return
        campaign = campaign_lead.campaign or await self.campaigns.get_by_id(
            campaign_lead.campaign_id, campaign_lead.organization_id
        )
        if campaign is None:
            return

        if email_id is not None:
            run = await self.step_runs.get_by_email_id(email_id)
            if run is not None:
                await self.step_runs.update(
                    run,
                    {
                        "status": CampaignStepRunStatusEnum.SENT.value,
                        "sent_at": datetime.now(timezone.utc), "error_message": None,
                    },
                )
                await self.db.commit()

        await self._advance_to_next_step(campaign_lead, campaign_lead.next_step, campaign)

    def _schedule(self, campaign: Campaign, candidate: datetime) -> datetime:
        """Every "when does this run" decision in this module goes through
        here, so the `respect_send_window` opt-out is honoured in exactly one
        place instead of at each call site."""
        return next_run_at(
            candidate,
            send_days=campaign.send_days, send_start_hour=campaign.send_start_hour,
            send_end_hour=campaign.send_end_hour, tz_name=campaign.timezone,
            respect_send_window=campaign.respect_send_window,
        )

    async def _advance_to_next_step(
        self, campaign_lead: CampaignLead, completed_step: SequenceStep, campaign: Campaign
    ) -> None:
        next_step = await self.sequences.get_next_step(completed_step.sequence_id, completed_step.step_order)
        if next_step is None:
            await self.campaign_leads.update(
                campaign_lead,
                {
                    "status": CampaignLeadStatusEnum.COMPLETED.value, "current_step_order": completed_step.step_order,
                    "next_step_id": None, "next_action_at": None, "completed_at": datetime.now(timezone.utc),
                },
            )
            await self.db.commit()
            await self._maybe_complete_campaign(campaign)
            return

        run_at = self._schedule(campaign, datetime.now(timezone.utc) + step_interval(next_step))
        await self.campaign_leads.update(
            campaign_lead,
            {
                "status": CampaignLeadStatusEnum.IN_PROGRESS.value, "current_step_order": completed_step.step_order,
                "next_step_id": next_step.id, "next_action_at": run_at,
            },
        )
        # Pre-create the next run row so the monitor shows what is coming,
        # not just what has already happened. `get_or_create` keeps this
        # idempotent if the step is later re-scheduled.
        await self.step_runs.get_or_create(
            organization_id=campaign_lead.organization_id, campaign_id=campaign.id,
            campaign_lead_id=campaign_lead.id, lead_id=campaign_lead.lead_id,
            step=next_step, scheduled_at=run_at,
        )
        # Only worth surfacing when there's an actual wait — an immediate
        # (zero-delay) advance isn't a "time left" the owner needs a
        # countdown notification for. Minute-scale autonomous steps are
        # likewise too frequent to be worth a notification each.
        owner_id = campaign.owner_id
        if owner_id and step_interval(next_step) >= timedelta(hours=1):
            lead = campaign_lead.lead
            await self.notifications.create(
                organization_id=campaign.organization_id, user_id=owner_id,
                notification_type=NotificationTypeEnum.CAMPAIGN_STEP_UPCOMING.value,
                title=f"Next step scheduled: {campaign.name}",
                body=(
                    f"The next step for {lead.full_name} runs "
                    f"{run_at.strftime('%b %d, %Y at %H:%M UTC')}."
                ) if lead else f"The next step in '{campaign.name}' runs {run_at.strftime('%b %d, %Y at %H:%M UTC')}.",
                entity_type="campaign_lead", entity_id=campaign_lead.id, action_url=f"/campaigns/{campaign.id}",
            )
        await self.db.commit()

    async def _complete(self, campaign_lead: CampaignLead, campaign: Campaign) -> None:
        await self.campaign_leads.update(
            campaign_lead,
            {
                "status": CampaignLeadStatusEnum.COMPLETED.value, "next_step_id": None,
                "next_action_at": None, "completed_at": datetime.now(timezone.utc),
            },
        )
        await self.db.commit()
        await self._maybe_complete_campaign(campaign)

    async def _maybe_complete_campaign(self, campaign: Campaign) -> None:
        """Campaign.status auto-advances draft->active->...->completed once
        every enrolled lead has reached a terminal per-lead status — there is
        no explicit "complete" action in the API (only activate/pause/
        archive), so this is the only place COMPLETED is ever reached."""
        if campaign.status != CampaignStatusEnum.ACTIVE.value:
            return
        counts = await self.campaigns.funnel_counts(campaign.id)
        total = sum(counts.values())
        if total == 0:
            return
        non_terminal = sum(
            count for status, count in counts.items()
            if status in _ACTIVE_CAMPAIGN_LEAD_STATUSES
        )
        if non_terminal == 0:
            await self.campaigns.update(
                campaign, {"status": CampaignStatusEnum.COMPLETED.value, "completed_at": datetime.now(timezone.utc)},
                updated_by=None,
            )
            if campaign.owner_id:
                await self.notifications.create(
                    organization_id=campaign.organization_id, user_id=campaign.owner_id,
                    notification_type=NotificationTypeEnum.CAMPAIGN_COMPLETED.value,
                    title="Campaign completed",
                    body=f"'{campaign.name}' has finished — every enrolled lead has reached a terminal step.",
                    entity_type="campaign", entity_id=campaign.id, action_url=f"/campaigns/{campaign.id}",
                )
            await self.db.commit()


def step_interval(step: SequenceStep) -> timedelta:
    """A step's configured delay as a single duration. Split across four
    columns rather than one seconds count so the builder UI can round-trip
    "2 days 3 hours" without unit-guessing, and so pre-existing
    days/hours-only steps keep working untouched."""
    return timedelta(
        days=step.delay_days or 0,
        hours=step.delay_hours or 0,
        minutes=step.delay_minutes or 0,
        seconds=step.delay_seconds or 0,
    )


def _render_context(lead: Lead) -> dict:
    return {
        "lead": {
            "first_name": lead.first_name or "", "last_name": lead.last_name or "",
            "full_name": lead.full_name, "job_title": lead.job_title or "",
            "email": lead.email or "", "company_name": lead.company_name or "",
        },
        "company": {
            "name": lead.company_name or "", "industry": lead.industry or "",
        },
    }


class _LenientUndefined(Undefined):
    def __str__(self) -> str:
        return ""


_jinja = Environment(undefined=_LenientUndefined, autoescape=False)


def _render(template_str: str | None, variables: dict) -> str:
    """Lenient rendering (missing variables render as empty, never raise) —
    unlike `PromptService.render_prompt`'s `StrictUndefined`, this runs
    unattended inside an automated sequence and must never crash a step over
    a lead missing an optional field."""
    if not template_str:
        return ""
    return _jinja.from_string(template_str).render(**variables)
