"""
Campaigns -> Campaign CRUD + status control. Follows `company_service.py`'s
exact pattern: Activity + AuditLog on every mutation, `_json_safe()` reuse,
soft delete via the existing `deleted_at` timestamp column.

Status control is also the campaign engine's start/stop switch:

- `activate` primes every enrolled lead's first step. If the campaign has a
  `scheduled_start_at`, that exact instant (second precision) becomes the
  step-1 fire time; otherwise the sequence starts now. Leads whose schedule
  was cleared (enrolled while still a draft, or stalled after an exhausted
  retry) are re-primed here too, which is what makes activation idempotent
  and makes "fix the problem, re-activate" a working recovery path.
- `pause` leaves every `next_action_at` intact — `CampaignLeadRepository.
  claim_due_batch` filters on the campaign being ACTIVE, so a paused
  campaign's work simply stops being claimed and resumes untouched.
- `cancel` is the destructive counterpart: schedules are cleared and pending
  step runs are marked CANCELLED, which permanently blocks them from ever
  being claimed again.
"""

import uuid
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.utils import json_safe as _json_safe
from app.exceptions.errors import NotFoundError, ValidationError
from app.models.campaigns.models import Campaign
from app.models.enums import AuditActionEnum, CampaignLeadStatusEnum, CampaignStatusEnum
from app.models.identity.models import User
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.campaign_lead_repository import CampaignLeadRepository
from app.repositories.campaign_repository import CampaignRepository
from app.repositories.campaign_step_run_repository import CampaignStepRunRepository
from app.repositories.sequence_repository import SequenceRepository
from app.repositories.user_repository import UserRepository
from app.schemas.campaigns import CampaignCreateRequest, CampaignUpdateRequest
from app.services.campaigns.audience_rules import AudienceRules, rules_for_campaign
from app.services.campaigns.campaign_settings import pack_audience_rules, pack_requires_approval
from app.services.campaigns.launch_checklist import LaunchChecklistService
from app.services.campaigns.mailbox_pool import MailboxPoolService
from app.services.campaigns.send_window import next_run_at
from app.services.email.email_sender_settings_service import EmailSenderSettingsService

_ACTIVATE_FROM = {CampaignStatusEnum.DRAFT.value, CampaignStatusEnum.PAUSED.value}
_CANCELLABLE_FROM = {CampaignStatusEnum.ACTIVE.value, CampaignStatusEnum.PAUSED.value, CampaignStatusEnum.DRAFT.value}


class CampaignService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.campaigns = CampaignRepository(db)
        self.campaign_leads = CampaignLeadRepository(db)
        self.step_runs = CampaignStepRunRepository(db)
        self.sequences = SequenceRepository(db)
        self.users = UserRepository(db)
        self.audit_log = AuditLogRepository(db)
        self.mailbox_pool = MailboxPoolService(db)

    async def require_campaign(self, campaign_id: uuid.UUID, organization_id: uuid.UUID) -> Campaign:
        campaign = await self.campaigns.get_by_id(campaign_id, organization_id)
        if campaign is None:
            raise NotFoundError("Campaign not found.")
        return campaign

    async def _validate_owner(self, organization_id: uuid.UUID, owner_id: uuid.UUID | None) -> None:
        if owner_id is None:
            return
        owner = await self.users.get_by_id(owner_id)
        if owner is None or owner.organization_id != organization_id:
            raise ValidationError(
                "Owner must be a member of this organization.", errors={"owner_id": ["Invalid owner."]}
            )

    async def _validate_mailbox(self, organization_id: uuid.UUID, mailbox_id: uuid.UUID | None) -> None:
        if mailbox_id is None:
            return
        # `require_mailbox` already scopes by organization and rejects a
        # non-SMTP integration — reused rather than re-checking here, so a
        # campaign can never be pointed at another tenant's mailbox.
        await EmailSenderSettingsService(self.db).require_mailbox(organization_id, mailbox_id)

    @staticmethod
    def _normalize_start(scheduled_start_at: datetime | None, tz_name: str | None) -> datetime | None:
        """A naive `scheduled_start_at` means wall-clock time in the campaign's
        own timezone — that is how a user thinks about "start at 10:30:45",
        and the API documents it that way. Resolve it here, at the boundary,
        so every consumer downstream only ever sees an aware UTC instant."""
        if scheduled_start_at is None or scheduled_start_at.tzinfo is not None:
            return scheduled_start_at
        try:
            tz = ZoneInfo(tz_name or "UTC")
        except Exception:  # noqa: BLE001 — bad/unknown tz string, fall back safely
            tz = ZoneInfo("UTC")
        return scheduled_start_at.replace(tzinfo=tz).astimezone(timezone.utc)

    async def create(self, *, organization_id: uuid.UUID, payload: CampaignCreateRequest, actor: User) -> Campaign:
        await self._validate_owner(organization_id, payload.owner_id)
        await self._validate_mailbox(organization_id, payload.sender_mailbox_id)
        fields: dict[str, Any] = payload.model_dump(exclude={"requires_approval", "audience_rules"})
        fields["scheduled_start_at"] = self._normalize_start(payload.scheduled_start_at, payload.timezone)
        fields["settings"] = pack_requires_approval(None, payload.requires_approval)
        # Every new campaign starts with the safe audience rules, so its
        # send-time verification gate is on from the first email.
        rules = AudienceRules().merged(payload.audience_rules.model_dump(exclude_none=True) if payload.audience_rules else None)
        fields["settings"] = pack_audience_rules(fields["settings"], rules.to_dict())
        campaign = await self.campaigns.create(
            organization_id=organization_id, created_by=actor.id,
            status=CampaignStatusEnum.DRAFT.value, **fields,
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.CREATE, resource_type="campaign", resource_id=campaign.id,
            changes={"event": "campaign_created", "name": campaign.name},
        )
        await self.db.commit()
        return await self.require_campaign(campaign.id, organization_id)

    async def update(self, campaign: Campaign, *, payload: CampaignUpdateRequest, actor: User) -> Campaign:
        changes = payload.model_dump(exclude_unset=True, exclude={"requires_approval", "audience_rules"})
        if "owner_id" in changes:
            await self._validate_owner(campaign.organization_id, changes["owner_id"])
        if "sender_mailbox_id" in changes:
            await self._validate_mailbox(campaign.organization_id, changes["sender_mailbox_id"])
        if "scheduled_start_at" in changes:
            changes["scheduled_start_at"] = self._normalize_start(
                changes["scheduled_start_at"], changes.get("timezone") or campaign.timezone
            )
        if payload.requires_approval is not None:
            changes["settings"] = pack_requires_approval(campaign.settings, payload.requires_approval)
        if payload.audience_rules is not None:
            current = rules_for_campaign(campaign) or AudienceRules()
            merged = current.merged(payload.audience_rules.model_dump(exclude_none=True))
            changes["settings"] = pack_audience_rules(changes.get("settings", campaign.settings), merged.to_dict())

        before = {field: getattr(campaign, field) for field in changes}
        campaign = await self.campaigns.update(campaign, changes, updated_by=actor.id)
        await self.audit_log.record(
            organization_id=campaign.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="campaign", resource_id=campaign.id,
            changes={"event": "campaign_updated", "before": _json_safe(before), "after": _json_safe(changes)},
        )
        await self.db.commit()
        return await self.require_campaign(campaign.id, campaign.organization_id)

    async def delete(self, campaign: Campaign, *, actor: User) -> None:
        if campaign.status == CampaignStatusEnum.ACTIVE.value:
            raise ValidationError("Pause this campaign before deleting it.")
        await self.campaigns.soft_delete(campaign)
        await self.audit_log.record(
            organization_id=campaign.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.DELETE, resource_type="campaign", resource_id=campaign.id,
            changes={"event": "campaign_deleted"},
        )
        await self.db.commit()

    # ─── Status control ─────────────────────────────────────────────────────────

    async def activate(self, campaign: Campaign, *, actor: User) -> Campaign:
        if campaign.status not in _ACTIVATE_FROM:
            raise ValidationError(f"Cannot activate a campaign in '{campaign.status}' status.")
        if get_settings().campaign_launch_checklist_enabled:
            checklist = await LaunchChecklistService(self.db).build(campaign)
            if not checklist.ready:
                raise ValidationError(
                    "The launch checklist is not complete: "
                    + " ".join(item.detail for item in checklist.failures),
                    errors={item.key: [item.detail] for item in checklist.failures},
                )

        changes: dict[str, Any] = {"status": CampaignStatusEnum.ACTIVE.value}
        from app.services.monitoring.campaign_health import reset_bounce_guard

        changes["settings"] = await reset_bounce_guard(self.db, campaign)
        if campaign.started_at is None:
            changes["started_at"] = datetime.now(timezone.utc)
        campaign = await self.campaigns.update(campaign, changes, updated_by=actor.id)
        primed = await self._prime_pending_enrollments(campaign)
        await self.audit_log.record(
            organization_id=campaign.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="campaign", resource_id=campaign.id,
            changes={
                "event": "campaign_activated",
                "scheduled_start_at": campaign.scheduled_start_at.isoformat() if campaign.scheduled_start_at else None,
                "enrollments_primed": primed,
            },
        )
        await self.db.commit()
        return await self.require_campaign(campaign.id, campaign.organization_id)

    async def _prime_pending_enrollments(self, campaign: Campaign) -> int:
        """Give every non-terminal enrollment with nothing scheduled a fire
        time, so activation is what actually starts the sequence.

        The base instant is `scheduled_start_at` when it is still in the
        future (that is the whole point of scheduling a campaign — activate
        now, start at 10:30:45 next Monday); otherwise "now". Step 1's own
        configured delay is added on top, and the result passes through the
        send-window rules exactly like any later step."""
        from app.services.campaigns.campaign_scheduler_service import step_interval

        pending = await self.campaign_leads.list_resumable(campaign.id)
        if not pending:
            return 0

        now = datetime.now(timezone.utc)
        base = campaign.scheduled_start_at if (campaign.scheduled_start_at and campaign.scheduled_start_at > now) else now
        first_step = await self.sequences.get_first_step(campaign.id, campaign.organization_id)

        for campaign_lead in pending:
            step = campaign_lead.next_step or first_step
            if step is None:
                continue
            run_at = next_run_at(
                base + step_interval(step),
                send_days=campaign.send_days, send_start_hour=campaign.send_start_hour,
                send_end_hour=campaign.send_end_hour, tz_name=campaign.timezone,
                respect_send_window=campaign.respect_send_window,
            )
            await self.campaign_leads.update(
                campaign_lead,
                {
                    "status": CampaignLeadStatusEnum.ENROLLED.value
                    if campaign_lead.current_step_order == 0
                    else CampaignLeadStatusEnum.IN_PROGRESS.value,
                    "next_step_id": step.id,
                    "next_action_at": run_at,
                },
            )
            # Keep the monitor honest: a lead enrolled while the campaign was
            # still a draft already has a step run with no scheduled time.
            run = await self.step_runs.get_or_create(
                organization_id=campaign_lead.organization_id, campaign_id=campaign.id,
                campaign_lead_id=campaign_lead.id, lead_id=campaign_lead.lead_id,
                step=step, scheduled_at=run_at,
            )
            if run.scheduled_at != run_at:
                await self.step_runs.update(run, {"scheduled_at": run_at})
        return len(pending)

    # ─── Mailbox pool (M4) ──────────────────────────────────────────────────────

    async def set_mailbox_pool(
        self, campaign: Campaign, entries: list[tuple[uuid.UUID, int]], *, actor: User
    ) -> None:
        before = [
            {"mailbox_id": str(row.mailbox_id), "weight": row.weight}
            for row, _mailbox in await self.mailbox_pool.pool_rows(campaign.id)
        ]
        await self.mailbox_pool.replace_pool(campaign, entries, actor_id=actor.id)
        await self.audit_log.record(
            organization_id=campaign.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="campaign", resource_id=campaign.id,
            changes={
                "event": "campaign_mailbox_pool_updated", "before": before,
                "after": [{"mailbox_id": str(mailbox_id), "weight": weight} for mailbox_id, weight in entries],
            },
        )
        await self.db.commit()

    async def pause(self, campaign: Campaign, *, actor: User) -> Campaign:
        if campaign.status != CampaignStatusEnum.ACTIVE.value:
            raise ValidationError("Only an active campaign can be paused.")
        # `next_action_at` is deliberately left alone: the claim query skips
        # non-active campaigns, so pausing suspends the sequence without
        # losing where each lead was in it.
        campaign = await self.campaigns.update(
            campaign, {"status": CampaignStatusEnum.PAUSED.value}, updated_by=actor.id
        )
        await self.audit_log.record(
            organization_id=campaign.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="campaign", resource_id=campaign.id,
            changes={"event": "campaign_paused"},
        )
        await self.db.commit()
        return await self.require_campaign(campaign.id, campaign.organization_id)

    async def cancel(self, campaign: Campaign, *, actor: User) -> Campaign:
        """Stop a campaign for good: no lead is ever processed again, and no
        pending step run can be claimed even by an already-queued worker task
        (they are moved to the terminal CANCELLED state, which `claim`
        refuses). Distinct from `pause`, which is reversible, and from
        `archive`, which is a shelf for an already-finished campaign."""
        if campaign.status not in _CANCELLABLE_FROM:
            raise ValidationError(f"Cannot cancel a campaign in '{campaign.status}' status.")

        cancelled_runs = await self.step_runs.cancel_pending_for_campaign(campaign.id)
        cleared = await self.campaign_leads.clear_schedules_for_campaign(campaign.id)
        campaign = await self.campaigns.update(
            campaign,
            {"status": CampaignStatusEnum.ARCHIVED.value, "completed_at": datetime.now(timezone.utc)},
            updated_by=actor.id,
        )
        await self.audit_log.record(
            organization_id=campaign.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="campaign", resource_id=campaign.id,
            changes={"event": "campaign_cancelled", "cancelled_runs": cancelled_runs, "cleared_enrollments": cleared},
        )
        await self.db.commit()
        return await self.require_campaign(campaign.id, campaign.organization_id)

    async def archive(self, campaign: Campaign, *, actor: User) -> Campaign:
        if campaign.status == CampaignStatusEnum.ARCHIVED.value:
            raise ValidationError("This campaign is already archived.")
        campaign = await self.campaigns.update(
            campaign, {"status": CampaignStatusEnum.ARCHIVED.value}, updated_by=actor.id
        )
        await self.audit_log.record(
            organization_id=campaign.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="campaign", resource_id=campaign.id,
            changes={"event": "campaign_archived"},
        )
        await self.db.commit()
        return await self.require_campaign(campaign.id, campaign.organization_id)
