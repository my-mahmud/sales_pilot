"""Email verification API (phase-02 section 8).

Verify from a lead or a contact (single or bulk), choose the pipeline per
request, see every step's outcome, and manage providers/settings. Single
checks return 202 with the run; poll GET /verification/runs/{id} until its
status is `completed`. Bulk returns 202 with a job; poll GET /verification/jobs/{id}.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_permission
from app.database.session import get_db
from app.exceptions.errors import NotFoundError, ValidationError
from app.models.crm.models import Contact, Lead
from app.models.identity.models import User
from app.schemas.common import ApiResponse
from app.schemas.verification import (
    BulkVerifyRequest,
    EmailVerificationSummary,
    EstimateRequest,
    EstimateResponse,
    JobResponse,
    PipelineRequest,
    ProviderStatusResponse,
    ProviderTestResponse,
    ProviderUpdateRequest,
    RunResponse,
    SettingsResponse,
    SettingsUpdateRequest,
    UsageLine,
    serialize_job,
    serialize_pipeline,
    serialize_run,
)
from app.services.crm.normalization import normalize_email
from app.services.rbac_service import RBACService
from app.services.verification.service import Target, VerificationService

router = APIRouter(tags=["email-verification"])

ExternalProvider = Literal["reacher", "zerobounce", "neverbounce", "hunter"]


def _uuids(ids: list[str]) -> list[uuid.UUID]:
    try:
        return [uuid.UUID(value) for value in ids]
    except ValueError as exc:
        raise ValidationError("One of the ids is not valid.", errors={"ids": ["Invalid id."]}) from exc


async def _can_manage(db: AsyncSession, user: User) -> bool:
    return await RBACService(db).has_permission(user.id, user.organization_id, "verification", "manage")


def _settings_response(row) -> SettingsResponse:
    return SettingsResponse(
        default_steps=list(row.default_steps or []), default_stop_rule=row.default_stop_rule,
        freshness_days=row.freshness_days, allow_custom_pipeline=row.allow_custom_pipeline,
    )


# ─── Providers & settings ─────────────────────────────────────────────────────


@router.get("/verification/providers", response_model=ApiResponse[list[ProviderStatusResponse]])
async def list_providers(
    user: User = Depends(require_permission("verification", "run")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ProviderStatusResponse]]:
    return ApiResponse(data=await VerificationService(db).provider_statuses(user.organization_id))


@router.put("/verification/providers/{provider}", response_model=ApiResponse[ProviderStatusResponse])
async def update_provider(
    provider: ExternalProvider,
    payload: ProviderUpdateRequest,
    user: User = Depends(require_permission("verification", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ProviderStatusResponse]:
    data = await VerificationService(db).update_provider(user.organization_id, provider, payload, user)
    return ApiResponse(data=data, message="Provider saved.")


@router.post("/verification/providers/{provider}/test", response_model=ApiResponse[ProviderTestResponse])
async def test_provider(
    provider: ExternalProvider,
    user: User = Depends(require_permission("verification", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ProviderTestResponse]:
    data = await VerificationService(db).test_provider(user.organization_id, provider, user)
    return ApiResponse(data=data, message=data.message)


@router.get("/verification/settings", response_model=ApiResponse[SettingsResponse])
async def get_verification_settings(
    user: User = Depends(require_permission("verification", "run")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SettingsResponse]:
    service = VerificationService(db)
    row = await service.get_settings(user.organization_id)
    await db.commit()
    return ApiResponse(data=_settings_response(row))


@router.put("/verification/settings", response_model=ApiResponse[SettingsResponse])
async def update_verification_settings(
    payload: SettingsUpdateRequest,
    user: User = Depends(require_permission("verification", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SettingsResponse]:
    row = await VerificationService(db).update_settings(user.organization_id, payload, user)
    return ApiResponse(data=_settings_response(row), message="Verification settings saved.")


@router.get("/verification/usage", response_model=ApiResponse[list[UsageLine]])
async def verification_usage(
    months: int = Query(default=6, ge=1, le=24),
    user: User = Depends(require_permission("verification", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[UsageLine]]:
    return ApiResponse(data=await VerificationService(db).usage(user.organization_id, months))


# ─── Estimate ─────────────────────────────────────────────────────────────────


@router.post("/verification/estimate", response_model=ApiResponse[EstimateResponse])
async def estimate_verification(
    payload: EstimateRequest,
    user: User = Depends(require_permission("verification", "run")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[EstimateResponse]:
    service = VerificationService(db)
    pipeline = await service.resolve_pipeline(user.organization_id, payload, can_manage=await _can_manage(db, user))
    ids = _uuids(payload.ids)
    if payload.target_type == "lead":
        targets, no_email = await service.lead_targets(user.organization_id, ids)
    else:
        targets, no_email = await service.contact_targets(user.organization_id, ids)
    lines, emails = await service.estimate(user.organization_id, targets, no_email, pipeline)
    await db.commit()
    return ApiResponse(
        data=EstimateResponse(emails=emails, no_email=no_email, pipeline=serialize_pipeline(pipeline), providers=lines)
    )


# ─── Jobs & runs ──────────────────────────────────────────────────────────────


@router.get("/verification/jobs", response_model=ApiResponse[list[JobResponse]])
async def list_jobs(
    user: User = Depends(require_permission("verification", "bulk")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[JobResponse]]:
    jobs = await VerificationService(db).list_jobs(user.organization_id)
    return ApiResponse(data=[serialize_job(job) for job in jobs])


@router.get("/verification/jobs/{job_id}", response_model=ApiResponse[JobResponse])
async def get_job(
    job_id: uuid.UUID,
    user: User = Depends(require_permission("verification", "bulk")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    job = await VerificationService(db).require_job(user.organization_id, job_id)
    return ApiResponse(data=serialize_job(job))


@router.post("/verification/jobs/{job_id}/cancel", response_model=ApiResponse[JobResponse])
async def cancel_job(
    job_id: uuid.UUID,
    user: User = Depends(require_permission("verification", "bulk")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    service = VerificationService(db)
    job = await service.cancel_job(await service.require_job(user.organization_id, job_id))
    return ApiResponse(data=serialize_job(job), message="Verification job cancelled.")


@router.get("/verification/jobs/{job_id}/results", response_model=ApiResponse[list[RunResponse]])
async def job_results(
    job_id: uuid.UUID,
    final_status: list[str] | None = Query(default=None),
    decided_by: str | None = Query(default=None),
    conflict: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    user: User = Depends(require_permission("verification", "bulk")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[RunResponse]]:
    service = VerificationService(db)
    job = await service.require_job(user.organization_id, job_id)
    runs, total = await service.job_runs(
        job, final_status=final_status, decided_by=decided_by, conflict=conflict, page=page, page_size=page_size,
    )
    return ApiResponse(
        data=[serialize_run(run) for run in runs], meta={"page": page, "page_size": page_size, "total": total}
    )


@router.get("/verification/runs/{run_id}", response_model=ApiResponse[RunResponse])
async def get_run(
    run_id: uuid.UUID,
    user: User = Depends(require_permission("verification", "run")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[RunResponse]:
    run = await VerificationService(db).require_run(user.organization_id, run_id)
    return ApiResponse(data=serialize_run(run))


# ─── Leads ────────────────────────────────────────────────────────────────────


async def _lead(db: AsyncSession, user: User, lead_id: uuid.UUID) -> Lead:
    lead = await db.get(Lead, lead_id)
    if lead is None or lead.organization_id != user.organization_id or lead.deleted_at is not None:
        raise NotFoundError("Lead not found.")
    return lead


@router.post("/leads/bulk/verify-email", response_model=ApiResponse[JobResponse], status_code=status.HTTP_202_ACCEPTED)
async def bulk_verify_leads(
    payload: BulkVerifyRequest,
    user: User = Depends(require_permission("verification", "bulk")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    service = VerificationService(db)
    pipeline = await service.resolve_pipeline(user.organization_id, payload, can_manage=await _can_manage(db, user))
    targets, no_email = await service.lead_targets(user.organization_id, _uuids(payload.ids))
    job = await service.queue_bulk(user.organization_id, "lead", targets, no_email, pipeline, user)
    return ApiResponse(data=serialize_job(job), message=f"Verifying {job.total} email(s).")


@router.post("/leads/{lead_id}/verify-email", response_model=ApiResponse[RunResponse], status_code=status.HTTP_202_ACCEPTED)
async def verify_lead_email(
    lead_id: uuid.UUID,
    payload: PipelineRequest,
    user: User = Depends(require_permission("verification", "run")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[RunResponse]:
    lead = await _lead(db, user, lead_id)
    email = normalize_email(lead.email)
    if not email:
        raise ValidationError("This lead has no email address to verify.")
    service = VerificationService(db)
    pipeline = await service.resolve_pipeline(user.organization_id, payload, can_manage=await _can_manage(db, user))
    run = await service.request_single(user.organization_id, Target(email, lead.contact_id, lead.id), pipeline, user)
    return ApiResponse(data=serialize_run(run), message="Verification started.")


@router.get("/leads/{lead_id}/email-verification", response_model=ApiResponse[EmailVerificationSummary])
async def lead_email_verification(
    lead_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[EmailVerificationSummary]:
    lead = await _lead(db, user, lead_id)
    return ApiResponse(data=await _summary(db, user, normalize_email(lead.email), lead))


# ─── Contacts ─────────────────────────────────────────────────────────────────


async def _contact(db: AsyncSession, user: User, contact_id: uuid.UUID) -> Contact:
    contact = await db.get(Contact, contact_id)
    if contact is None or contact.organization_id != user.organization_id or contact.deleted_at is not None:
        raise NotFoundError("Contact not found.")
    return contact


@router.post("/contacts/bulk/verify-email", response_model=ApiResponse[JobResponse], status_code=status.HTTP_202_ACCEPTED)
async def bulk_verify_contacts(
    payload: BulkVerifyRequest,
    user: User = Depends(require_permission("verification", "bulk")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    service = VerificationService(db)
    pipeline = await service.resolve_pipeline(user.organization_id, payload, can_manage=await _can_manage(db, user))
    targets, no_email = await service.contact_targets(user.organization_id, _uuids(payload.ids))
    job = await service.queue_bulk(user.organization_id, "contact", targets, no_email, pipeline, user)
    return ApiResponse(data=serialize_job(job), message=f"Verifying {job.total} email(s).")


@router.post(
    "/contacts/{contact_id}/verify-email", response_model=ApiResponse[RunResponse], status_code=status.HTTP_202_ACCEPTED
)
async def verify_contact_email(
    contact_id: uuid.UUID,
    payload: PipelineRequest,
    user: User = Depends(require_permission("verification", "run")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[RunResponse]:
    contact = await _contact(db, user, contact_id)
    if not contact.email_normalized:
        raise ValidationError("This contact has no email address to verify.")
    service = VerificationService(db)
    pipeline = await service.resolve_pipeline(user.organization_id, payload, can_manage=await _can_manage(db, user))
    run = await service.request_single(
        user.organization_id, Target(contact.email_normalized, contact.id, None), pipeline, user
    )
    return ApiResponse(data=serialize_run(run), message="Verification started.")


@router.get("/contacts/{contact_id}/email-verification", response_model=ApiResponse[EmailVerificationSummary])
async def contact_email_verification(
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[EmailVerificationSummary]:
    contact = await _contact(db, user, contact_id)
    return ApiResponse(data=await _summary(db, user, contact.email_normalized, contact))


async def _summary(db: AsyncSession, user: User, email: str | None, record) -> EmailVerificationSummary:
    runs = await VerificationService(db).history_for_email(user.organization_id, email)
    serialized = [serialize_run(run) for run in runs]
    return EmailVerificationSummary(
        email=email, status=record.email_verification_status, verified_at=record.email_verified_at,
        verified_by=record.email_verified_by, latest_run=serialized[0] if serialized else None, history=serialized,
    )
