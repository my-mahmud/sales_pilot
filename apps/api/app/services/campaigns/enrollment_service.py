"""Campaigns -> Lead enrollment (individual, bulk, and by saved filter)."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import NotFoundError, ValidationError
from app.models.campaigns.models import Campaign, CampaignLead, CampaignStepRun, Sequence
from app.models.crm.models import Lead
from app.models.enums import (
    ActivityTypeEnum, AuditActionEnum, CampaignLeadStatusEnum, CampaignStatusEnum,
)
from app.models.identity.models import User
from app.repositories.activity_repository import ActivityRepository
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.campaign_lead_repository import CampaignLeadRepository
from app.repositories.campaign_repository import CampaignRepository
from app.repositories.campaign_step_run_repository import CampaignStepRunRepository
from app.repositories.lead_repository import LeadRepository
from app.repositories.sequence_repository import SequenceRepository
from app.models.enums import CampaignStepRunStatusEnum
from app.schemas.campaigns import (
    AUDIENCE_MAX_LEADS, AudienceRulesResponse, AudienceSourceRequest, BulkEnrollResponse,
    EnrollAudienceRequest, EnrollAudienceResponse, EnrollByFilterRequest, PreflightLeadSample,
    PreflightReasonCount, PreflightResponse, ResumeHeldResponse,
)
from app.services.campaigns.audience_rules import (
    HELD_PREFIX, REASON_LABELS, REASON_ORDER, AudienceReport, AudienceRules, evaluate_audience, rules_for_campaign,
    verification_block_reason,
)
from app.services.campaigns.campaign_settings import pack_audience_rules
from app.services.campaigns.send_window import next_run_at

_SAMPLES_PER_REASON = 20


class EnrollmentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.campaigns = CampaignRepository(db)
        self.sequences = SequenceRepository(db)
        self.campaign_leads = CampaignLeadRepository(db)
        self.step_runs = CampaignStepRunRepository(db)
        self.leads = LeadRepository(db)
        self.activities = ActivityRepository(db)
        self.audit_log = AuditLogRepository(db)

    async def _resolve_sequence(
        self, campaign: Campaign, sequence_id: uuid.UUID | None
    ) -> Sequence:
        if sequence_id is not None:
            sequence = await self.sequences.get_by_id(sequence_id, campaign.organization_id)
            if sequence is None or sequence.campaign_id != campaign.id:
                raise NotFoundError("Sequence not found on this campaign.")
        else:
            sequence = await self.sequences.get_first_active(campaign.id, campaign.organization_id)
        if sequence is None:
            raise ValidationError("This campaign has no active sequence to enroll into.")
        active_steps = sorted((s for s in sequence.steps if s.is_active), key=lambda s: s.step_order)
        if not active_steps:
            raise ValidationError("This campaign's sequence has no steps yet.")
        return sequence

    def _first_step_run_at(self, campaign: Campaign, sequence: Sequence) -> tuple[uuid.UUID, datetime | None]:
        """When step 1 fires for a newly enrolled lead.

        Three cases, in order:
        - The campaign has a future `scheduled_start_at` -> that instant plus
          step 1's own delay. Enrolling more leads before the start time
          simply adds them to the same launch.
        - The campaign is not running yet (draft/paused) -> `None`. Nothing is
          scheduled until someone activates it, and `activate()` primes these
          rows at that point. Scheduling them here would mean a draft campaign
          quietly started sending the moment its first step came due.
        - Otherwise (already active) -> now plus step 1's delay.
        """
        from app.services.campaigns.campaign_scheduler_service import step_interval

        first_step = min((s for s in sequence.steps if s.is_active), key=lambda s: s.step_order)
        now = datetime.now(timezone.utc)

        if campaign.scheduled_start_at and campaign.scheduled_start_at > now:
            base: datetime | None = campaign.scheduled_start_at
        elif campaign.status != CampaignStatusEnum.ACTIVE.value:
            return first_step.id, None
        else:
            base = now

        run_at = next_run_at(
            base + step_interval(first_step),
            send_days=campaign.send_days, send_start_hour=campaign.send_start_hour,
            send_end_hour=campaign.send_end_hour, tz_name=campaign.timezone,
            respect_send_window=campaign.respect_send_window,
        )
        return first_step.id, run_at

    async def enroll_lead(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID, lead_id: uuid.UUID,
        *, sequence_id: uuid.UUID | None = None, actor: User,
    ) -> CampaignLead:
        campaign = await self.campaigns.get_by_id(campaign_id, organization_id)
        if campaign is None:
            raise NotFoundError("Campaign not found.")
        lead = await self.leads.get_by_id(lead_id, organization_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        if await self.campaign_leads.get_by_campaign_and_lead(campaign_id, lead_id) is not None:
            raise ValidationError(
                "This lead is already enrolled in this campaign.", errors={"lead_id": ["Already enrolled."]}
            )

        sequence = await self._resolve_sequence(campaign, sequence_id)
        next_step_id, next_action_at = self._first_step_run_at(campaign, sequence)
        first_step = next(s for s in sequence.steps if s.id == next_step_id)

        campaign_lead = await self.campaign_leads.create(
            campaign_id=campaign_id, lead_id=lead_id, organization_id=organization_id,
            sequence_id=sequence.id, status=CampaignLeadStatusEnum.ENROLLED.value,
            current_step_order=0, next_step_id=next_step_id, next_action_at=next_action_at,
        )
        await self.step_runs.get_or_create(
            organization_id=organization_id, campaign_id=campaign_id, campaign_lead_id=campaign_lead.id,
            lead_id=lead_id, step=first_step, scheduled_at=next_action_at,
        )
        await self.activities.record(
            organization_id=organization_id, lead_id=lead_id, actor_id=actor.id,
            activity_type=ActivityTypeEnum.BULK_ACTION,
            summary=f"Enrolled in campaign '{campaign.name}' by {actor.full_name}",
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.CREATE, resource_type="campaign_lead", resource_id=campaign_lead.id,
            changes={"event": "lead_enrolled", "campaign_id": str(campaign_id), "lead_id": str(lead_id)},
        )
        await self.db.commit()
        result = await self.campaign_leads.get_by_id(campaign_lead.id, organization_id)
        assert result is not None
        return result

    async def enroll_bulk(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID, lead_ids: list[uuid.UUID],
        *, sequence_id: uuid.UUID | None = None, actor: User,
    ) -> BulkEnrollResponse:
        campaign = await self.campaigns.get_by_id(campaign_id, organization_id)
        if campaign is None:
            raise NotFoundError("Campaign not found.")
        sequence = await self._resolve_sequence(campaign, sequence_id)
        next_step_id, next_action_at = self._first_step_run_at(campaign, sequence)
        first_step = next(s for s in sequence.steps if s.id == next_step_id)

        leads = await self.leads.get_many_by_ids(lead_ids, organization_id)
        found_ids = {lead.id for lead in leads}
        errors = [f"{lid}: lead not found in this organization." for lid in lead_ids if lid not in found_ids]

        enrolled = 0
        skipped = 0
        enrolled_ids: list[uuid.UUID] = []
        for lead in leads:
            if await self.campaign_leads.get_by_campaign_and_lead(campaign_id, lead.id) is not None:
                skipped += 1
                continue
            campaign_lead = await self.campaign_leads.create(
                campaign_id=campaign_id, lead_id=lead.id, organization_id=organization_id,
                sequence_id=sequence.id, status=CampaignLeadStatusEnum.ENROLLED.value,
                current_step_order=0, next_step_id=next_step_id, next_action_at=next_action_at,
            )
            await self.step_runs.get_or_create(
                organization_id=organization_id, campaign_id=campaign_id, campaign_lead_id=campaign_lead.id,
                lead_id=lead.id, step=first_step, scheduled_at=next_action_at,
            )
            enrolled_ids.append(lead.id)
            enrolled += 1

        for lead_id in enrolled_ids:
            await self.activities.record(
                organization_id=organization_id, lead_id=lead_id, actor_id=actor.id,
                activity_type=ActivityTypeEnum.BULK_ACTION,
                summary=f"Enrolled in campaign '{campaign.name}' by {actor.full_name}",
            )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.CREATE, resource_type="campaign_lead", resource_id=None,
            changes={
                "event": "lead_bulk_enrolled", "campaign_id": str(campaign_id),
                "requested": len(lead_ids), "enrolled": enrolled, "skipped": skipped,
            },
        )
        await self.db.commit()
        return BulkEnrollResponse(
            requested_count=len(lead_ids), enrolled_count=enrolled, skipped_count=skipped, errors=errors
        )

    # ─── Audience: pre-flight and enrollment ────────────────────────────────

    async def _filter_leads(self, organization_id: uuid.UUID, filters: EnrollByFilterRequest) -> list[Lead]:
        # Reuses `LeadRepository.list_for_organization` exactly — the same
        # filter-building logic the Leads list route uses — never
        # reimplemented here. A large page_size stands in for "no limit"
        # since enrollment needs the full matching set, not one page of it.
        leads, _total = await self.leads.list_for_organization(
            organization_id,
            search=filters.search, status=filters.status, source=filters.source,
            owner_ids=filters.owner_id, tag_names=filters.tag, country=filters.country,
            industry=filters.industry, company=filters.company, is_favorite=filters.favorite,
            is_archived=filters.archived, lead_score_min=filters.lead_score_min,
            lead_score_max=filters.lead_score_max, priority_min=filters.priority_min,
            priority_max=filters.priority_max, created_from=filters.created_from,
            created_to=filters.created_to, updated_from=filters.updated_from,
            updated_to=filters.updated_to, page=1, page_size=AUDIENCE_MAX_LEADS,
        )
        return list(leads)

    async def _audience_leads(
        self, organization_id: uuid.UUID, request: AudienceSourceRequest, actor: User
    ) -> tuple[list[Lead], int]:
        """The leads a source names, plus how many list/segment contacts had
        no lead to enroll."""
        if request.source == "ids":
            ids = list(dict.fromkeys(request.lead_ids or []))
            leads = await self.leads.get_many_by_ids(ids, organization_id)
            order = {lead_id: index for index, lead_id in enumerate(ids)}
            leads.sort(key=lambda lead: order.get(lead.id, 0))
            return leads, 0
        if request.source == "filter":
            return await self._filter_leads(organization_id, request.filters or EnrollByFilterRequest()), 0

        from app.services.segments.audience import AudienceRef, audience_page

        assert request.source_id is not None  # enforced by the schema
        ref = AudienceRef(request.source, request.source_id)
        contact_ids: list[uuid.UUID] = []
        cursor: uuid.UUID | None = None
        while True:
            page = await audience_page(self.db, organization_id, ref, after=cursor, limit=5000, actor=actor)
            contact_ids.extend(page.contact_ids)
            if len(contact_ids) > AUDIENCE_MAX_LEADS:
                raise ValidationError(f"This audience has more than {AUDIENCE_MAX_LEADS:,} contacts. Narrow it first.")
            if page.next_cursor is None:
                break
            cursor = page.next_cursor

        # One lead per contact: the most recently updated live one.
        by_contact: dict[uuid.UUID, Lead] = {}
        for start in range(0, len(contact_ids), 1000):
            chunk = contact_ids[start:start + 1000]
            rows = await self.db.scalars(
                select(Lead)
                .where(
                    Lead.organization_id == organization_id, Lead.contact_id.in_(chunk),
                    Lead.deleted_at.is_(None), Lead.is_archived.is_(False),
                )
                .order_by(Lead.updated_at.desc())
            )
            for lead in rows:
                if lead.contact_id is not None:
                    by_contact.setdefault(lead.contact_id, lead)
        leads = [by_contact[cid] for cid in contact_ids if cid in by_contact]
        return leads, len(contact_ids) - len(leads)

    async def _require_campaign(self, organization_id: uuid.UUID, campaign_id: uuid.UUID) -> Campaign:
        campaign = await self.campaigns.get_by_id(campaign_id, organization_id)
        if campaign is None:
            raise NotFoundError("Campaign not found.")
        return campaign

    async def _report(
        self, organization_id: uuid.UUID, campaign: Campaign, request: AudienceSourceRequest, actor: User
    ) -> AudienceReport:
        base = rules_for_campaign(campaign) or AudienceRules()
        rules = base.merged(request.rules.model_dump(exclude_none=True) if request.rules else None)
        leads, without_lead = await self._audience_leads(organization_id, request, actor)
        if len(leads) > AUDIENCE_MAX_LEADS:
            raise ValidationError(f"Select at most {AUDIENCE_MAX_LEADS:,} leads at a time.")
        report = await evaluate_audience(self.db, campaign, leads, rules)
        report.contacts_without_lead = without_lead
        return report

    @staticmethod
    def report_response(report: AudienceReport) -> PreflightResponse:
        counts = report.counts()
        groups: list[PreflightReasonCount] = []
        for reason in (*REASON_ORDER, "no_lead"):
            if not counts.get(reason):
                continue
            samples = [
                PreflightLeadSample(lead_id=str(item.lead_id), full_name=item.full_name, email=item.email)
                for item in report.excluded if item.reason == reason
            ][:_SAMPLES_PER_REASON]
            groups.append(PreflightReasonCount(
                reason=reason, label=REASON_LABELS[reason], count=counts[reason], samples=samples,
            ))
        return PreflightResponse(
            total_selected=report.total_selected + report.contacts_without_lead,
            ready_count=len(report.ready_ids),
            excluded_count=len(report.excluded) + report.contacts_without_lead,
            excluded=groups,
            needs_verification_lead_ids=[str(lead_id) for lead_id in report.needs_verification_ids()],
            contacts_without_lead=report.contacts_without_lead,
            rules=AudienceRulesResponse(**report.rules.to_dict()),
        )

    async def preflight(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID, request: AudienceSourceRequest, *, actor: User
    ) -> PreflightResponse:
        """Read-only: who would be enrolled, and why everyone else would not."""
        campaign = await self._require_campaign(organization_id, campaign_id)
        return self.report_response(await self._report(organization_id, campaign, request, actor))

    async def enroll_audience(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID, request: EnrollAudienceRequest, *, actor: User
    ) -> EnrollAudienceResponse:
        """Runs the pre-flight, saves the rules it used on the campaign (so
        the send-time gate applies the same ones), then enrolls only the
        ready leads."""
        campaign = await self._require_campaign(organization_id, campaign_id)
        report = await self._report(organization_id, campaign, request, actor)
        preflight = self.report_response(report)
        await self.campaigns.update(
            campaign, {"settings": pack_audience_rules(campaign.settings, report.rules.to_dict())},
            updated_by=actor.id,
        )
        await self.db.commit()
        if not report.ready_ids:
            return EnrollAudienceResponse(
                requested_count=preflight.total_selected, enrolled_count=0,
                skipped_count=preflight.excluded_count, errors=[], preflight=preflight,
            )
        result = await self.enroll_bulk(
            organization_id, campaign_id, report.ready_ids, sequence_id=request.sequence_id, actor=actor
        )
        return EnrollAudienceResponse(
            requested_count=preflight.total_selected, enrolled_count=result.enrolled_count,
            skipped_count=preflight.excluded_count + result.skipped_count, errors=result.errors,
            preflight=preflight,
        )

    # ─── Held / paused leads ────────────────────────────────────────────────

    async def _rearm(self, campaign_lead: CampaignLead, campaign: Campaign) -> None:
        """Put a paused enrollment back on the schedule at its current step."""
        run_at = next_run_at(
            datetime.now(timezone.utc),
            send_days=campaign.send_days, send_start_hour=campaign.send_start_hour,
            send_end_hour=campaign.send_end_hour, tz_name=campaign.timezone,
            respect_send_window=campaign.respect_send_window,
        )
        if campaign_lead.next_step_id is not None:
            run = await self.db.scalar(
                select(CampaignStepRun).where(
                    CampaignStepRun.campaign_lead_id == campaign_lead.id,
                    CampaignStepRun.sequence_step_id == campaign_lead.next_step_id,
                )
            )
            if run is not None and run.status in (
                CampaignStepRunStatusEnum.FAILED.value, CampaignStepRunStatusEnum.PROCESSING.value,
                CampaignStepRunStatusEnum.SCHEDULED.value,
            ):
                await self.step_runs.update(run, {
                    "status": CampaignStepRunStatusEnum.SCHEDULED.value, "scheduled_at": run_at,
                    "started_at": None, "error_message": None,
                })
        await self.campaign_leads.update(campaign_lead, {
            "status": (
                CampaignLeadStatusEnum.IN_PROGRESS.value if campaign_lead.current_step_order
                else CampaignLeadStatusEnum.ENROLLED.value
            ),
            # A draft/paused campaign gets its schedule from activate/resume.
            "next_action_at": run_at if campaign.status == CampaignStatusEnum.ACTIVE.value else None,
            "last_error": None,
        })

    async def resume(self, organization_id: uuid.UUID, campaign_lead_id: uuid.UUID, *, actor: User) -> CampaignLead:
        """Resume one paused enrollment (paused by an inbox reply, or held by
        the verification gate). A held lead is re-checked first."""
        campaign_lead = await self.campaign_leads.get_by_id(campaign_lead_id, organization_id)
        if campaign_lead is None:
            raise NotFoundError("Enrollment not found.")
        if campaign_lead.status != CampaignLeadStatusEnum.PAUSED.value:
            raise ValidationError("Only a paused enrollment can be resumed.")
        campaign = await self._require_campaign(organization_id, campaign_lead.campaign_id)
        lead = await self.leads.get_by_id(campaign_lead.lead_id, organization_id)
        if lead is None:
            raise NotFoundError("Lead not found.")
        if lead.status in ("unsubscribed", "bounced"):
            raise ValidationError(f"This lead is {lead.status}; it can't be emailed again.")
        rules = rules_for_campaign(campaign)
        if rules is not None:
            reason = verification_block_reason(lead, rules, check_staleness=not campaign_lead.current_step_order)
            if reason is not None:
                raise ValidationError(f"Still held: {REASON_LABELS[reason].lower()}. Verify the address first.")
        await self._rearm(campaign_lead, campaign)
        await self.activities.record(
            organization_id=organization_id, lead_id=lead.id, actor_id=actor.id,
            activity_type=ActivityTypeEnum.BULK_ACTION,
            summary=f"Sequence resumed in '{campaign.name}' by {actor.full_name}",
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="campaign_lead", resource_id=campaign_lead.id,
            changes={"event": "campaign_lead_resumed"},
        )
        await self.db.commit()
        result = await self.campaign_leads.get_by_id(campaign_lead.id, organization_id)
        assert result is not None
        return result

    async def resume_held(self, organization_id: uuid.UUID, campaign_id: uuid.UUID, *, actor: User) -> ResumeHeldResponse:
        """After verifying addresses: re-check every lead the verification
        gate held in this campaign and resume the ones that now pass."""
        campaign = await self._require_campaign(organization_id, campaign_id)
        rules = rules_for_campaign(campaign)
        held = list(await self.db.scalars(
            select(CampaignLead).where(
                CampaignLead.campaign_id == campaign_id,
                CampaignLead.organization_id == organization_id,
                CampaignLead.status == CampaignLeadStatusEnum.PAUSED.value,
                CampaignLead.last_error.like(f"{HELD_PREFIX}%"),
            )
        ))
        resumed = 0
        for campaign_lead in held:
            lead = await self.leads.get_by_id(campaign_lead.lead_id, organization_id)
            if lead is None or lead.status in ("unsubscribed", "bounced"):
                continue
            if rules is not None and verification_block_reason(
                lead, rules, check_staleness=not campaign_lead.current_step_order
            ):
                continue
            await self._rearm(campaign_lead, campaign)
            resumed += 1
        if resumed:
            await self.audit_log.record(
                organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.UPDATE, resource_type="campaign", resource_id=campaign_id,
                changes={"event": "held_leads_resumed", "resumed": resumed},
            )
        await self.db.commit()
        return ResumeHeldResponse(resumed_count=resumed, still_held_count=len(held) - resumed)

    async def enroll_by_filter(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID, filters: EnrollByFilterRequest, *, actor: User
    ) -> BulkEnrollResponse:
        leads = await self._filter_leads(organization_id, filters)
        return await self.enroll_bulk(
            organization_id, campaign_id, [lead.id for lead in leads],
            sequence_id=filters.sequence_id, actor=actor,
        )

    async def unenroll(
        self, organization_id: uuid.UUID, campaign_lead_id: uuid.UUID, *, reason: str | None, actor: User
    ) -> CampaignLead:
        campaign_lead = await self.campaign_leads.get_by_id(campaign_lead_id, organization_id)
        if campaign_lead is None:
            raise NotFoundError("Enrollment not found.")
        if campaign_lead.status == CampaignLeadStatusEnum.OPTED_OUT.value:
            raise ValidationError("This lead is already unenrolled.")

        campaign_lead = await self.campaign_leads.update(
            campaign_lead,
            {
                "status": CampaignLeadStatusEnum.OPTED_OUT.value,
                "opted_out_at": datetime.now(timezone.utc), "next_action_at": None,
            },
        )
        await self.activities.record(
            organization_id=organization_id, lead_id=campaign_lead.lead_id, actor_id=actor.id,
            activity_type=ActivityTypeEnum.BULK_ACTION,
            summary=f"Unenrolled from campaign by {actor.full_name}" + (f" — {reason}" if reason else ""),
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="campaign_lead", resource_id=campaign_lead.id,
            changes={"event": "lead_unenrolled", "reason": reason},
        )
        await self.db.commit()
        result = await self.campaign_leads.get_by_id(campaign_lead.id, organization_id)
        assert result is not None
        return result
