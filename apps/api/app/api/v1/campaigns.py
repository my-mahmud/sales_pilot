"""
Campaigns -> Multi-Step Sequence Automation routes. Four small routers in one
file (matching prefixes that don't nest under a single parent path):
`campaigns_router` (/campaigns), `sequences_router` (/sequences),
`sequence_steps_router` (/sequence-steps), `campaign_leads_router`
(/campaign-leads) — all registered in `app/api/v1/router.py`.

NOTE ON ROUTE ORDER: within `campaigns_router`, static-string routes
(none needed here beyond the sub-resource paths, which are already more
specific than the bare `/{campaign_id}`) are declared so `/{campaign_id}/...`
sub-paths never get swallowed by a bare `/{campaign_id}` route — same lesson
as every other router in this codebase.
"""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_permission, require_plan_limit
from app.database.session import get_db
from app.exceptions.errors import NotFoundError, ValidationError
from app.models.identity.models import Organization, User
from app.repositories.campaign_lead_repository import CampaignLeadRepository
from app.repositories.campaign_repository import CampaignRepository
from app.repositories.campaign_step_run_repository import CampaignStepRunRepository
from app.repositories.email_repository import EmailRepository
from app.schemas.campaign_serializers import (
    serialize_campaign,
    serialize_campaign_lead,
    serialize_sequence,
    serialize_sequence_step,
    serialize_step_run,
    step_run_counts,
)
from app.schemas.campaigns import (
    BulkEnrollRequest,
    BulkEnrollResponse,
    CampaignCreateRequest,
    CampaignDashboardResponse,
    CampaignFunnelCounts,
    CampaignLeadResponse,
    CampaignAutoPause,
    CampaignMailboxFunnelRow,
    CampaignMailboxPoolRequest,
    CampaignMailboxPoolResponse,
    CampaignMailboxResponse,
    CampaignResponse,
    CampaignStepFunnelRow,
    CampaignStepRunResponse,
    CampaignUpdateRequest,
    AudienceSourceRequest,
    EnrollAudienceRequest,
    EnrollAudienceResponse,
    EnrollByFilterRequest,
    EnrollLeadRequest,
    LaunchChecklistItemResponse,
    LaunchChecklistResponse,
    PreflightResponse,
    ResumeHeldResponse,
    SequenceCreateRequest,
    SequenceResponse,
    SequenceStepCreateRequest,
    SequenceStepResponse,
    SequenceStepUpdateRequest,
    SequenceUpdateRequest,
)
from app.schemas.common import ApiResponse
from app.services.campaigns.campaign_scheduler_service import CampaignSchedulerService
from app.services.campaigns.campaign_service import CampaignService
from app.services.campaigns.enrollment_service import EnrollmentService
from app.services.campaigns.launch_checklist import LaunchChecklistService
from app.services.campaigns.mailbox_pool import MailboxPoolService
from app.services.campaigns.sequence_service import SequenceService
from app.services.email.mailbox_ramp_up import effective_daily_limit, ramp_up_cap
from app.services.monitoring.campaign_health import CampaignHealthService, auto_pause_info

campaigns_router = APIRouter(prefix="/campaigns", tags=["campaigns"])
sequences_router = APIRouter(prefix="/sequences", tags=["campaigns"])
sequence_steps_router = APIRouter(prefix="/sequence-steps", tags=["campaigns"])
campaign_leads_router = APIRouter(prefix="/campaign-leads", tags=["campaigns"])
campaign_step_runs_router = APIRouter(prefix="/campaign-step-runs", tags=["campaigns"])


# ─── Campaigns: list / create ────────────────────────────────────────────────────


@campaigns_router.get("", response_model=ApiResponse[list[CampaignResponse]])
async def list_campaigns(
    status_filter: list[str] | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None, max_length=255),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[CampaignResponse]]:
    repo = CampaignRepository(db)
    campaigns, total = await repo.list_for_organization(
        user.organization_id, status=status_filter, search=search, page=page, page_size=page_size
    )
    enrolled_counts = await repo.enrolled_counts_for_campaigns([c.id for c in campaigns])
    return ApiResponse(
        data=[serialize_campaign(c, enrolled_count=enrolled_counts.get(c.id, 0)) for c in campaigns],
        meta={"page": page, "page_size": page_size, "total": total},
    )


@campaigns_router.post("", response_model=ApiResponse[CampaignResponse], status_code=201)
async def create_campaign(
    payload: CampaignCreateRequest,
    user: User = Depends(require_permission("campaigns", "create")),
    _plan_limit: Organization = Depends(require_plan_limit("campaigns")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignResponse]:
    campaign = await CampaignService(db).create(organization_id=user.organization_id, payload=payload, actor=user)
    return ApiResponse(data=serialize_campaign(campaign), message="Campaign created.")


# ─── Campaigns: single resource + status control ─────────────────────────────────


@campaigns_router.get("/{campaign_id}", response_model=ApiResponse[CampaignResponse])
async def get_campaign(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignResponse]:
    service = CampaignService(db)
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    enrolled_count = await service.campaigns.enrolled_count(campaign_id)
    funnel = await service.campaigns.funnel_counts(campaign_id)
    return ApiResponse(data=serialize_campaign(campaign, enrolled_count=enrolled_count, funnel_counts=funnel))


@campaigns_router.patch("/{campaign_id}", response_model=ApiResponse[CampaignResponse])
async def update_campaign(
    campaign_id: uuid.UUID,
    payload: CampaignUpdateRequest,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignResponse]:
    service = CampaignService(db)
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    campaign = await service.update(campaign, payload=payload, actor=user)
    return ApiResponse(data=serialize_campaign(campaign), message="Campaign updated.")


@campaigns_router.delete("/{campaign_id}", response_model=ApiResponse[None])
async def delete_campaign(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "delete")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    service = CampaignService(db)
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    await service.delete(campaign, actor=user)
    return ApiResponse(message="Campaign deleted.")


@campaigns_router.post("/{campaign_id}/activate", response_model=ApiResponse[CampaignResponse])
async def activate_campaign(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignResponse]:
    service = CampaignService(db)
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    campaign = await service.activate(campaign, actor=user)
    return ApiResponse(data=serialize_campaign(campaign), message="Campaign activated.")


@campaigns_router.post("/{campaign_id}/pause", response_model=ApiResponse[CampaignResponse])
async def pause_campaign(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignResponse]:
    service = CampaignService(db)
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    campaign = await service.pause(campaign, actor=user)
    return ApiResponse(data=serialize_campaign(campaign), message="Campaign paused.")


@campaigns_router.post("/{campaign_id}/resume", response_model=ApiResponse[CampaignResponse])
async def resume_campaign(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignResponse]:
    """Resume a paused campaign. Same code path as activation — every lead
    kept its `next_action_at` while paused, and any lead that had none gets
    re-primed, so a resumed campaign picks up exactly where it stopped."""
    service = CampaignService(db)
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    campaign = await service.activate(campaign, actor=user)
    return ApiResponse(data=serialize_campaign(campaign), message="Campaign resumed.")


@campaigns_router.post("/{campaign_id}/cancel", response_model=ApiResponse[CampaignResponse])
async def cancel_campaign(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignResponse]:
    service = CampaignService(db)
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    campaign = await service.cancel(campaign, actor=user)
    return ApiResponse(data=serialize_campaign(campaign), message="Campaign cancelled.")


@campaigns_router.post("/{campaign_id}/archive", response_model=ApiResponse[CampaignResponse])
async def archive_campaign(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignResponse]:
    service = CampaignService(db)
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    campaign = await service.archive(campaign, actor=user)
    return ApiResponse(data=serialize_campaign(campaign), message="Campaign archived.")


# ─── Campaigns: mailbox pool + launch checklist (M4) ─────────────────────────────


async def _pool_response(db: AsyncSession, campaign) -> CampaignMailboxPoolResponse:
    pool_service = MailboxPoolService(db)
    has_rows = bool(await pool_service.pool_rows(campaign.id))
    entries = await pool_service.pool(campaign)
    assigned = await pool_service.assigned_counts(campaign.id)
    mailboxes = []
    for entry in entries:
        mailbox = entry.mailbox
        sent_today = await pool_service.sent_today(mailbox)
        limit = effective_daily_limit(mailbox)
        mailboxes.append(
            CampaignMailboxResponse(
                mailbox_id=str(mailbox.id), name=mailbox.name,
                email_address=mailbox.external_account_email or (mailbox.config or {}).get("username"),
                weight=entry.weight, is_active=mailbox.is_active, daily_limit=limit,
                ramp_up_daily_cap=ramp_up_cap(mailbox), sent_today=sent_today,
                remaining_today=max(limit - sent_today, 0), assigned_leads=assigned.get(mailbox.id, 0),
            )
        )
    source = "pool" if has_rows else ("campaign_mailbox" if entries else "default")
    return CampaignMailboxPoolResponse(source=source, mailboxes=mailboxes)


@campaigns_router.get("/{campaign_id}/mailboxes", response_model=ApiResponse[CampaignMailboxPoolResponse])
async def get_campaign_mailbox_pool(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignMailboxPoolResponse]:
    campaign = await CampaignService(db).require_campaign(campaign_id, user.organization_id)
    return ApiResponse(data=await _pool_response(db, campaign))


@campaigns_router.put("/{campaign_id}/mailboxes", response_model=ApiResponse[CampaignMailboxPoolResponse])
async def set_campaign_mailbox_pool(
    campaign_id: uuid.UUID,
    payload: CampaignMailboxPoolRequest,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignMailboxPoolResponse]:
    service = CampaignService(db)
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    await service.set_mailbox_pool(
        campaign, [(entry.mailbox_id, entry.weight) for entry in payload.mailboxes], actor=user
    )
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    return ApiResponse(data=await _pool_response(db, campaign), message="Mailbox pool saved.")


@campaigns_router.get("/{campaign_id}/launch-checklist", response_model=ApiResponse[LaunchChecklistResponse])
async def get_campaign_launch_checklist(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[LaunchChecklistResponse]:
    campaign = await CampaignService(db).require_campaign(campaign_id, user.organization_id)
    checklist = await LaunchChecklistService(db).build(campaign)
    return ApiResponse(
        data=LaunchChecklistResponse(
            ready=checklist.ready,
            items=[
                LaunchChecklistItemResponse(key=i.key, label=i.label, passed=i.passed, detail=i.detail)
                for i in checklist.items
            ],
        )
    )


# ─── Campaigns: sequences sub-resource ────────────────────────────────────────────


@campaigns_router.get("/{campaign_id}/sequences", response_model=ApiResponse[list[SequenceResponse]])
async def list_campaign_sequences(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SequenceResponse]]:
    sequences = await SequenceService(db).list_for_campaign(campaign_id, user.organization_id)
    return ApiResponse(data=[serialize_sequence(s) for s in sequences])


@campaigns_router.post(
    "/{campaign_id}/sequences", response_model=ApiResponse[SequenceResponse], status_code=201
)
async def create_campaign_sequence(
    campaign_id: uuid.UUID,
    payload: SequenceCreateRequest,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SequenceResponse]:
    sequence = await SequenceService(db).create_sequence(campaign_id, user.organization_id, payload=payload, actor=user)
    return ApiResponse(data=serialize_sequence(sequence), message="Sequence created.")


# ─── Campaigns: enrollment ─────────────────────────────────────────────────────────


@campaigns_router.post("/{campaign_id}/enroll", response_model=ApiResponse[CampaignLeadResponse], status_code=201)
async def enroll_lead(
    campaign_id: uuid.UUID,
    payload: EnrollLeadRequest,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignLeadResponse]:
    campaign_lead = await EnrollmentService(db).enroll_lead(
        user.organization_id, campaign_id, payload.lead_id, sequence_id=payload.sequence_id, actor=user
    )
    return ApiResponse(data=serialize_campaign_lead(campaign_lead), message="Lead enrolled.")


@campaigns_router.post("/{campaign_id}/enroll/bulk", response_model=ApiResponse[BulkEnrollResponse])
async def enroll_bulk(
    campaign_id: uuid.UUID,
    payload: BulkEnrollRequest,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BulkEnrollResponse]:
    result = await EnrollmentService(db).enroll_bulk(
        user.organization_id, campaign_id, payload.lead_ids, sequence_id=payload.sequence_id, actor=user
    )
    return ApiResponse(data=result, message=f"{result.enrolled_count} of {result.requested_count} leads enrolled.")


@campaigns_router.post("/{campaign_id}/enroll/by-filter", response_model=ApiResponse[BulkEnrollResponse])
async def enroll_by_filter(
    campaign_id: uuid.UUID,
    payload: EnrollByFilterRequest,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BulkEnrollResponse]:
    result = await EnrollmentService(db).enroll_by_filter(user.organization_id, campaign_id, payload, actor=user)
    return ApiResponse(data=result, message=f"{result.enrolled_count} of {result.requested_count} leads enrolled.")


@campaigns_router.post("/{campaign_id}/enroll/preflight", response_model=ApiResponse[PreflightResponse])
async def enroll_preflight(
    campaign_id: uuid.UUID,
    payload: AudienceSourceRequest,
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PreflightResponse]:
    """Read-only report: how many of the selected leads are ready to email,
    and why each of the others would be left out."""
    report = await EnrollmentService(db).preflight(user.organization_id, campaign_id, payload, actor=user)
    return ApiResponse(data=report)


@campaigns_router.post("/{campaign_id}/enroll/audience", response_model=ApiResponse[EnrollAudienceResponse])
async def enroll_audience(
    campaign_id: uuid.UUID,
    payload: EnrollAudienceRequest,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[EnrollAudienceResponse]:
    """Enroll from a list, a segment, a lead filter or chosen leads: runs the
    pre-flight and enrolls only the ready leads."""
    result = await EnrollmentService(db).enroll_audience(user.organization_id, campaign_id, payload, actor=user)
    return ApiResponse(
        data=result,
        message=f"{result.enrolled_count} of {result.requested_count} enrolled; {result.skipped_count} left out.",
    )


@campaigns_router.post("/{campaign_id}/leads/resume-held", response_model=ApiResponse[ResumeHeldResponse])
async def resume_held_leads(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ResumeHeldResponse]:
    """Re-check leads held by the verification gate; resume those that pass now."""
    result = await EnrollmentService(db).resume_held(user.organization_id, campaign_id, actor=user)
    return ApiResponse(data=result, message=f"{result.resumed_count} lead(s) resumed.")


@campaigns_router.get("/{campaign_id}/leads", response_model=ApiResponse[list[CampaignLeadResponse]])
async def list_campaign_leads(
    campaign_id: uuid.UUID,
    status_filter: list[str] | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[CampaignLeadResponse]]:
    campaign_leads, total = await CampaignLeadRepository(db).list_for_campaign(
        campaign_id, user.organization_id, status=status_filter, page=page, page_size=page_size
    )
    return ApiResponse(
        data=[serialize_campaign_lead(cl) for cl in campaign_leads],
        meta={"page": page, "page_size": page_size, "total": total},
    )


# ─── Campaigns: dashboard ──────────────────────────────────────────────────────────


@campaigns_router.get("/{campaign_id}/dashboard", response_model=ApiResponse[CampaignDashboardResponse])
async def get_campaign_dashboard(
    campaign_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignDashboardResponse]:
    service = CampaignService(db)
    campaign = await service.require_campaign(campaign_id, user.organization_id)
    funnel_counts = await service.campaigns.funnel_counts(campaign_id)
    total_enrolled = sum(funnel_counts.values())
    emails_sent = await EmailRepository(db).count_sent_today_for_campaign(campaign_id)

    funnel = CampaignFunnelCounts(
        enrolled=funnel_counts.get("enrolled", 0), in_progress=funnel_counts.get("in_progress", 0),
        replied=funnel_counts.get("replied", 0), meeting_booked=funnel_counts.get("meeting_booked", 0),
        completed=funnel_counts.get("completed", 0), opted_out=funnel_counts.get("opted_out", 0),
        bounced=funnel_counts.get("bounced", 0),
    )
    open_rate = 0.0
    reply_rate = (funnel.replied / total_enrolled * 100) if total_enrolled else 0.0
    meeting_rate = (funnel.meeting_booked / total_enrolled * 100) if total_enrolled else 0.0

    runs = CampaignStepRunRepository(db)
    run_counts = step_run_counts(await runs.status_counts(campaign_id))
    health = CampaignHealthService(db)
    next_action_at = await CampaignLeadRepository(db).next_action_at_for_campaign(campaign_id)

    return ApiResponse(
        data=CampaignDashboardResponse(
            campaign_id=str(campaign.id), status=campaign.status, funnel=funnel,
            total_enrolled=total_enrolled, emails_sent=emails_sent,
            open_rate=round(open_rate, 1), reply_rate=round(reply_rate, 1), meeting_rate=round(meeting_rate, 1),
            step_runs=run_counts,
            scheduled_start_at=campaign.scheduled_start_at,
            next_action_at=next_action_at,
            last_activity_at=await runs.last_activity_at(campaign_id),
            # "Running" means work is actually in flight right now, which is
            # narrower than status == active: an active campaign whose next
            # step is three days out is scheduled, not running.
            is_running=bool(
                run_counts.processing or run_counts.ai_processing or run_counts.sending
            ),
            by_mailbox=[CampaignMailboxFunnelRow(**row) for row in await health.funnel_by_mailbox(campaign)],
            by_step=[CampaignStepFunnelRow(**row) for row in await health.funnel_by_step(campaign)],
            auto_paused=CampaignAutoPause(**auto_pause) if (auto_pause := auto_pause_info(campaign)) else None,
        )
    )


@campaigns_router.get("/{campaign_id}/activity", response_model=ApiResponse[list[CampaignStepRunResponse]])
async def get_campaign_activity(
    campaign_id: uuid.UUID,
    status_filter: list[str] | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[CampaignStepRunResponse]]:
    """The campaign monitor's feed: every (lead, sequence step) execution with
    its scheduled/processing/sent instants, AI status, retry count and error."""
    await CampaignService(db).require_campaign(campaign_id, user.organization_id)
    runs, total = await CampaignStepRunRepository(db).list_for_campaign(
        campaign_id, user.organization_id, status=status_filter, page=page, page_size=page_size
    )
    return ApiResponse(
        data=[serialize_step_run(run) for run in runs],
        meta={"page": page, "page_size": page_size, "total": total},
    )


# ─── Sequences ──────────────────────────────────────────────────────────────────


@sequences_router.patch("/{sequence_id}", response_model=ApiResponse[SequenceResponse])
async def update_sequence(
    sequence_id: uuid.UUID,
    payload: SequenceUpdateRequest,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SequenceResponse]:
    service = SequenceService(db)
    sequence = await service.require_sequence(sequence_id, user.organization_id)
    sequence = await service.update_sequence(sequence, payload=payload, actor=user)
    return ApiResponse(data=serialize_sequence(sequence), message="Sequence updated.")


@sequences_router.get("/{sequence_id}/steps", response_model=ApiResponse[list[SequenceStepResponse]])
async def list_sequence_steps(
    sequence_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SequenceStepResponse]]:
    service = SequenceService(db)
    await service.require_sequence(sequence_id, user.organization_id)
    steps = await service.sequences.list_steps(sequence_id, user.organization_id)
    return ApiResponse(data=[serialize_sequence_step(s) for s in steps])


@sequences_router.post(
    "/{sequence_id}/steps", response_model=ApiResponse[SequenceStepResponse], status_code=201
)
async def create_sequence_step(
    sequence_id: uuid.UUID,
    payload: SequenceStepCreateRequest,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SequenceStepResponse]:
    step = await SequenceService(db).create_step(sequence_id, user.organization_id, payload=payload, actor=user)
    return ApiResponse(data=serialize_sequence_step(step), message="Step added.")


# ─── Sequence steps ────────────────────────────────────────────────────────────────


@sequence_steps_router.patch("/{step_id}", response_model=ApiResponse[SequenceStepResponse])
async def update_sequence_step(
    step_id: uuid.UUID,
    payload: SequenceStepUpdateRequest,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SequenceStepResponse]:
    service = SequenceService(db)
    step = await service.require_step(step_id, user.organization_id)
    step = await service.update_step(step, payload=payload, actor=user)
    return ApiResponse(data=serialize_sequence_step(step), message="Step updated.")


@sequence_steps_router.delete("/{step_id}", response_model=ApiResponse[None])
async def delete_sequence_step(
    step_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    service = SequenceService(db)
    step = await service.require_step(step_id, user.organization_id)
    await service.delete_step(step, actor=user)
    return ApiResponse(message="Step deleted.")


@sequence_steps_router.post("/{step_id}/move", response_model=ApiResponse[list[SequenceStepResponse]])
async def move_sequence_step(
    step_id: uuid.UUID,
    direction: str = Query(pattern="^(up|down)$"),
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SequenceStepResponse]]:
    service = SequenceService(db)
    step = await service.require_step(step_id, user.organization_id)
    steps = await service.move_step(step, direction=direction, actor=user)  # type: ignore[arg-type]
    return ApiResponse(data=[serialize_sequence_step(s) for s in steps], message="Step reordered.")


# ─── Campaign leads ─────────────────────────────────────────────────────────────────


@campaign_leads_router.delete("/{campaign_lead_id}", response_model=ApiResponse[CampaignLeadResponse])
async def unenroll_campaign_lead(
    campaign_lead_id: uuid.UUID,
    reason: str | None = Query(default=None, max_length=500),
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignLeadResponse]:
    campaign_lead = await EnrollmentService(db).unenroll(
        user.organization_id, campaign_lead_id, reason=reason, actor=user
    )
    return ApiResponse(data=serialize_campaign_lead(campaign_lead), message="Lead unenrolled.")


@campaign_leads_router.post("/{campaign_lead_id}/resume", response_model=ApiResponse[CampaignLeadResponse])
async def resume_campaign_lead(
    campaign_lead_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignLeadResponse]:
    campaign_lead = await EnrollmentService(db).resume(user.organization_id, campaign_lead_id, actor=user)
    return ApiResponse(data=serialize_campaign_lead(campaign_lead), message="Sequence resumed.")


@campaign_leads_router.get("/{campaign_lead_id}", response_model=ApiResponse[CampaignLeadResponse])
async def get_campaign_lead(
    campaign_lead_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignLeadResponse]:
    campaign_lead = await CampaignLeadRepository(db).get_by_id(campaign_lead_id, user.organization_id)
    if campaign_lead is None:
        raise NotFoundError("Enrollment not found.")
    return ApiResponse(data=serialize_campaign_lead(campaign_lead))


# ─── Campaign step runs ──────────────────────────────────────────────────────────


@campaign_step_runs_router.post("/{run_id}/retry", response_model=ApiResponse[CampaignStepRunResponse])
async def retry_campaign_step_run(
    run_id: uuid.UUID,
    user: User = Depends(require_permission("campaigns", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CampaignStepRunResponse]:
    """Re-arm a step whose automatic retries were exhausted. The run goes back
    to SCHEDULED and the enrollment is pointed at that step again, so the
    ordinary beat -> claim -> execute path runs it — no separate retry
    pipeline to keep in sync."""
    repo = CampaignStepRunRepository(db)
    run = await repo.get_by_id(run_id, user.organization_id)
    if run is None:
        raise NotFoundError("Step run not found.")
    if run.status not in ("failed", "cancelled"):
        raise ValidationError("Only a failed or cancelled step can be retried.")
    run = await CampaignSchedulerService(db).retry_step_run(run)
    refreshed = await repo.get_by_id(run.id, user.organization_id)
    return ApiResponse(data=serialize_step_run(refreshed or run), message="Step queued for retry.")
