"""Enrichment + ICP scoring API (phase-03 section 8).

Enrich or score from a lead or contact (single or bulk); both return 202 with
a job; poll GET /enrichment/jobs/{id}. ICP profiles, preview, rescore, scoring
settings (incl. the encrypted Jev key) and usage live under /icp.
"""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_permission
from app.database.session import get_db
from app.exceptions.errors import ValidationError
from app.models.crm.icp import IcpDecision, IcpScore
from app.models.identity.models import User
from app.schemas.common import ApiResponse
from app.schemas.icp import (
    BulkEnrichRequest,
    ConflictResolveRequest,
    ConflictResponse,
    EnrichmentEstimateRequest,
    EnrichmentViewResponse,
    EnrichOptions,
    FieldProvenance,
    IcpSettingsResponse,
    IcpSettingsUpdateRequest,
    JobItemResponse,
    JobResponse,
    PreviewRequest,
    ProfileCreateRequest,
    ProfileResponse,
    ProfileSaveResponse,
    ProfileUpdateRequest,
    ResearchSourceResponse,
    ScoreResponse,
    UsageLine,
    serialize_conflict,
    serialize_item,
    serialize_job,
    serialize_profile,
    serialize_score,
    serialize_settings,
)
from app.services.enrichment.review import enrichment_view, list_conflicts, resolve_conflict
from app.services.enrichment.service import EnrichmentService
from app.services.icp.engine import month_start
from app.services.icp.service import IcpService
from app.services.rbac_service import RBACService

router = APIRouter(tags=["enrichment-icp"])


def _uuids(ids: list[str], field: str = "ids") -> list[uuid.UUID]:
    try:
        return [uuid.UUID(value) for value in ids]
    except ValueError as exc:
        raise ValidationError("One of the ids is not valid.", errors={field: ["Invalid id."]}) from exc


async def _check_bulk(db: AsyncSession, user: User, count: int) -> None:
    if count > 1 and not await RBACService(db).has_permission(user.id, user.organization_id, "enrichment", "bulk"):
        from app.exceptions.errors import PermissionDeniedError

        raise PermissionDeniedError("Enriching or scoring several records needs the enrichment.bulk permission.")


async def _settings_response(db: AsyncSession, user: User) -> IcpSettingsResponse:
    service = IcpService(db)
    row = await service.get_settings(user.organization_id)
    spent = float(await db.scalar(select(func.coalesce(func.sum(IcpDecision.cost_usd), 0.0)).where(
        IcpDecision.organization_id == user.organization_id, IcpDecision.created_at >= month_start(),
    )) or 0.0)
    return serialize_settings(
        row, configured=service.jev_configured(row), key_source=service.jev_key_source(row), spent=spent,
        llm_model=await service.llm_model_label(user.organization_id),
    )


# ─── Settings ────────────────────────────────────────────────────────────────


@router.get("/icp/settings", response_model=ApiResponse[IcpSettingsResponse])
async def get_icp_settings(
    user: User = Depends(require_permission("icp", "read")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[IcpSettingsResponse]:
    response = await _settings_response(db, user)
    await db.commit()
    return ApiResponse(data=response)


@router.put("/icp/settings", response_model=ApiResponse[IcpSettingsResponse])
async def update_icp_settings(
    payload: IcpSettingsUpdateRequest,
    user: User = Depends(require_permission("icp", "manage")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[IcpSettingsResponse]:
    await IcpService(db).update_settings(user.organization_id, payload.model_dump(exclude_unset=True))
    await db.commit()
    return ApiResponse(data=await _settings_response(db, user))


@router.post("/icp/settings/test-jev", response_model=ApiResponse[IcpSettingsResponse])
async def test_jev(
    user: User = Depends(require_permission("icp", "manage")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[IcpSettingsResponse]:
    await IcpService(db).test_jev(user.organization_id)
    await db.commit()
    return ApiResponse(data=await _settings_response(db, user))


@router.get("/icp/usage", response_model=ApiResponse[list[UsageLine]])
async def icp_usage(
    months: int = Query(default=6, ge=1, le=24),
    user: User = Depends(require_permission("icp", "manage")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[UsageLine]]:
    return ApiResponse(data=[UsageLine(**line) for line in await IcpService(db).usage(user.organization_id, months=months)])


# ─── Profiles ────────────────────────────────────────────────────────────────


@router.get("/icp-profiles", response_model=ApiResponse[list[ProfileResponse]])
async def list_profiles(
    include_archived: bool = Query(default=False),
    user: User = Depends(require_permission("icp", "read")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ProfileResponse]]:
    service = IcpService(db)
    stats = await service.profile_stats(user.organization_id)
    profiles = await service.list_profiles(user.organization_id, include_archived=include_archived)
    return ApiResponse(data=[serialize_profile(p, stats.get(p.id)) for p in profiles])


@router.post("/icp-profiles", response_model=ApiResponse[ProfileResponse], status_code=status.HTTP_201_CREATED)
async def create_profile(
    payload: ProfileCreateRequest,
    user: User = Depends(require_permission("icp", "manage")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[ProfileResponse]:
    data = payload.model_dump()
    profile = await IcpService(db).create_profile(user.organization_id, data, user)
    await db.commit()
    await db.refresh(profile)
    return ApiResponse(data=serialize_profile(profile))


@router.get("/icp-profiles/{profile_id}", response_model=ApiResponse[ProfileResponse])
async def get_profile(
    profile_id: uuid.UUID,
    user: User = Depends(require_permission("icp", "read")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[ProfileResponse]:
    service = IcpService(db)
    profile = await service.require_profile(user.organization_id, profile_id)
    stats = await service.profile_stats(user.organization_id)
    return ApiResponse(data=serialize_profile(profile, stats.get(profile.id)))


@router.put("/icp-profiles/{profile_id}", response_model=ApiResponse[ProfileSaveResponse])
async def update_profile(
    profile_id: uuid.UUID, payload: ProfileUpdateRequest,
    user: User = Depends(require_permission("icp", "manage")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[ProfileSaveResponse]:
    service = IcpService(db)
    profile = await service.require_profile(user.organization_id, profile_id)
    profile, changed = await service.update_profile(profile, payload.model_dump(exclude_unset=True))
    await db.commit()
    await db.refresh(profile)
    to_rescore = await db.scalar(select(func.count()).select_from(IcpScore).where(IcpScore.profile_id == profile.id)) or 0
    stats = await service.profile_stats(user.organization_id)
    return ApiResponse(data=ProfileSaveResponse(
        profile=serialize_profile(profile, stats.get(profile.id)), version_changed=changed,
        records_to_rescore=to_rescore if changed else 0,
    ))


@router.delete("/icp-profiles/{profile_id}", response_model=ApiResponse[ProfileResponse])
async def archive_profile(
    profile_id: uuid.UUID,
    user: User = Depends(require_permission("icp", "manage")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[ProfileResponse]:
    service = IcpService(db)
    profile = await service.archive_profile(await service.require_profile(user.organization_id, profile_id))
    await db.commit()
    await db.refresh(profile)
    return ApiResponse(data=serialize_profile(profile))


@router.post("/icp-profiles/{profile_id}/restore", response_model=ApiResponse[ProfileResponse])
async def restore_profile(
    profile_id: uuid.UUID,
    user: User = Depends(require_permission("icp", "manage")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[ProfileResponse]:
    service = IcpService(db)
    profile = await service.restore_profile(await service.require_profile(user.organization_id, profile_id))
    await db.commit()
    await db.refresh(profile)
    return ApiResponse(data=serialize_profile(profile))


@router.post("/icp-profiles/preview", response_model=ApiResponse[list[dict]])
async def preview_draft(
    payload: PreviewRequest, profile_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_permission("icp", "manage")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[dict]]:
    service = IcpService(db)
    saved = await service.require_profile(user.organization_id, profile_id) if profile_id else None
    draft = payload.model_dump()
    draft["criteria"] = [c for c in draft["criteria"]]
    rows = await service.preview(
        user.organization_id, draft, record_type=payload.record_type,
        record_ids=_uuids(payload.record_ids, "record_ids") if payload.record_ids else None, saved=saved,
    )
    await db.rollback()
    return ApiResponse(data=rows)


@router.post("/icp-profiles/{profile_id}/rescore", response_model=ApiResponse[list[JobResponse]],
             status_code=status.HTTP_202_ACCEPTED)
async def rescore_profile(
    profile_id: uuid.UUID, include_ai: bool = Query(default=True),
    user: User = Depends(require_permission("icp", "manage")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[JobResponse]]:
    profile = await IcpService(db).require_profile(user.organization_id, profile_id)
    service = EnrichmentService(db)
    jobs = []
    for record_type in ("lead", "contact"):
        ids = list(await db.scalars(select(IcpScore.record_id).where(
            IcpScore.profile_id == profile.id, IcpScore.record_type == record_type,
        )))
        if ids:
            jobs.append(await service.queue(
                user.organization_id, actor=user, target_type=record_type, ids=ids, profile_ids=[profile.id],
                mode="score", include_ai=include_ai, source="profile_rescore",
            ))
    return ApiResponse(data=[serialize_job(j) for j in jobs])


# ─── Enrich / score ──────────────────────────────────────────────────────────


@router.post("/enrichment/estimate", response_model=ApiResponse[dict])
async def estimate(
    payload: EnrichmentEstimateRequest,
    user: User = Depends(require_permission("enrichment", "run")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict]:
    service = IcpService(db)
    profile_ids = _uuids(payload.profile_ids, "profile_ids")
    if not profile_ids:
        default = await service.default_profile(user.organization_id)
        profile_ids = [default.id] if default else []
    result = await service.estimate(
        user.organization_id, target_type=payload.target_type, ids=_uuids(payload.ids), profile_ids=profile_ids,
        mode=payload.mode, include_ai=payload.include_ai, force_research=payload.force_research,
    )
    await db.commit()
    return ApiResponse(data=result)


async def _start(db: AsyncSession, user: User, target_type: str, ids: list[uuid.UUID], options: EnrichOptions):
    job = await EnrichmentService(db).queue(
        user.organization_id, actor=user, target_type=target_type, ids=ids,
        profile_ids=_uuids(options.profile_ids, "profile_ids"), mode=options.mode,
        force_research=options.force_research, include_ai=options.include_ai,
    )
    return ApiResponse(data=serialize_job(job))


@router.post("/leads/bulk/enrich", response_model=ApiResponse[JobResponse], status_code=status.HTTP_202_ACCEPTED)
async def bulk_enrich_leads(
    payload: BulkEnrichRequest,
    user: User = Depends(require_permission("enrichment", "run")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    ids = _uuids(payload.ids)
    await _check_bulk(db, user, len(set(ids)))
    return await _start(db, user, "lead", ids, payload)


@router.post("/contacts/bulk/enrich", response_model=ApiResponse[JobResponse], status_code=status.HTTP_202_ACCEPTED)
async def bulk_enrich_contacts(
    payload: BulkEnrichRequest,
    user: User = Depends(require_permission("enrichment", "run")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    ids = _uuids(payload.ids)
    await _check_bulk(db, user, len(set(ids)))
    return await _start(db, user, "contact", ids, payload)


@router.post("/leads/{lead_id}/enrich", response_model=ApiResponse[JobResponse], status_code=status.HTTP_202_ACCEPTED)
async def enrich_lead(
    lead_id: uuid.UUID, payload: EnrichOptions,
    user: User = Depends(require_permission("enrichment", "run")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    return await _start(db, user, "lead", [lead_id], payload)


@router.post("/contacts/{contact_id}/enrich", response_model=ApiResponse[JobResponse],
             status_code=status.HTTP_202_ACCEPTED)
async def enrich_contact(
    contact_id: uuid.UUID, payload: EnrichOptions,
    user: User = Depends(require_permission("enrichment", "run")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    return await _start(db, user, "contact", [contact_id], payload)


@router.get("/enrichment/jobs", response_model=ApiResponse[list[JobResponse]])
async def list_jobs(
    user: User = Depends(require_permission("enrichment", "run")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[JobResponse]]:
    return ApiResponse(data=[serialize_job(j) for j in await EnrichmentService(db).list_jobs(user.organization_id)])


@router.get("/enrichment/jobs/{job_id}", response_model=ApiResponse[JobResponse])
async def get_job(
    job_id: uuid.UUID,
    user: User = Depends(require_permission("enrichment", "run")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    return ApiResponse(data=serialize_job(await EnrichmentService(db).require_job(user.organization_id, job_id)))


@router.get("/enrichment/jobs/{job_id}/results", response_model=ApiResponse[list[JobItemResponse]])
async def job_results(
    job_id: uuid.UUID, item_status: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=200),
    user: User = Depends(require_permission("enrichment", "run")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[JobItemResponse]]:
    service = EnrichmentService(db)
    job = await service.require_job(user.organization_id, job_id)
    items, total = await service.job_items(job, status=item_status, page=page, page_size=page_size)
    return ApiResponse(data=[serialize_item(i) for i in items], meta={"page": page, "page_size": page_size, "total": total})


@router.post("/enrichment/jobs/{job_id}/cancel", response_model=ApiResponse[JobResponse])
async def cancel_job(
    job_id: uuid.UUID,
    user: User = Depends(require_permission("enrichment", "bulk")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    service = EnrichmentService(db)
    job = await service.cancel(await service.require_job(user.organization_id, job_id))
    return ApiResponse(data=serialize_job(job))


@router.post("/enrichment/jobs/{job_id}/retry", response_model=ApiResponse[JobResponse],
             status_code=status.HTTP_202_ACCEPTED)
async def retry_job(
    job_id: uuid.UUID,
    user: User = Depends(require_permission("enrichment", "bulk")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[JobResponse]:
    service = EnrichmentService(db)
    job = await service.retry(await service.require_job(user.organization_id, job_id), user)
    return ApiResponse(data=serialize_job(job))


# ─── Record views ────────────────────────────────────────────────────────────


def _provenance(rows) -> list[FieldProvenance]:
    return [
        FieldProvenance(field=r.field, value=(r.value or {}).get("v"), source_type=r.source_type, provider=r.provider,
                        source_url=r.source_url, confidence=r.confidence, retrieved_at=r.retrieved_at)
        for r in rows
    ]


async def _view(db: AsyncSession, user: User, record_type: str, record_id: uuid.UUID) -> EnrichmentViewResponse:
    view = await enrichment_view(db, user.organization_id, record_type, record_id)
    record, company = view["record"], view["company"]
    return EnrichmentViewResponse(
        record_type=record_type, record_id=str(record.id), enrichment_status=record.enrichment_status,
        enriched_at=record.enriched_at, company_id=str(company.id) if company else None,
        company_name=company.name if company else None, fields=_provenance(view["fields"]),
        company_fields=_provenance(view["company_fields"]), research=view["research"],
        sources=[ResearchSourceResponse(url=s.url, kind=s.kind, fetched_at=s.fetched_at, used_for=s.used_for)
                 for s in view["sources"]],
        open_conflicts=view["open_conflicts"],
    )


@router.get("/leads/{lead_id}/enrichment", response_model=ApiResponse[EnrichmentViewResponse])
async def lead_enrichment(
    lead_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "read")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[EnrichmentViewResponse]:
    return ApiResponse(data=await _view(db, user, "lead", lead_id))


@router.get("/contacts/{contact_id}/enrichment", response_model=ApiResponse[EnrichmentViewResponse])
async def contact_enrichment(
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "read")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[EnrichmentViewResponse]:
    return ApiResponse(data=await _view(db, user, "contact", contact_id))


@router.get("/companies/{company_id}/enrichment", response_model=ApiResponse[EnrichmentViewResponse])
async def company_enrichment(
    company_id: uuid.UUID,
    user: User = Depends(require_permission("companies", "read")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[EnrichmentViewResponse]:
    return ApiResponse(data=await _view(db, user, "company", company_id))


@router.get("/leads/{lead_id}/icp-scores", response_model=ApiResponse[list[ScoreResponse]])
async def lead_scores(
    lead_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "read")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ScoreResponse]]:
    rows = await IcpService(db).scores_for(user.organization_id, "lead", lead_id)
    return ApiResponse(data=[serialize_score(s, p) for s, p in rows])


@router.get("/contacts/{contact_id}/icp-scores", response_model=ApiResponse[list[ScoreResponse]])
async def contact_scores(
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "read")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ScoreResponse]]:
    rows = await IcpService(db).scores_for(user.organization_id, "contact", contact_id)
    return ApiResponse(data=[serialize_score(s, p) for s, p in rows])


# ─── Conflicts ───────────────────────────────────────────────────────────────


@router.get("/enrichment/conflicts", response_model=ApiResponse[list[ConflictResponse]])
async def conflicts(
    conflict_status: str = Query(default="open", alias="status", pattern="^(open|accepted|rejected)$"),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=200),
    user: User = Depends(require_permission("enrichment", "run")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ConflictResponse]]:
    rows, total = await list_conflicts(db, user.organization_id, status=conflict_status, page=page, page_size=page_size)
    return ApiResponse(data=[serialize_conflict(c, label) for c, label in rows],
                       meta={"page": page, "page_size": page_size, "total": total})


@router.put("/enrichment/conflicts/{conflict_id}", response_model=ApiResponse[ConflictResponse])
async def resolve(
    conflict_id: uuid.UUID, payload: ConflictResolveRequest,
    user: User = Depends(require_permission("enrichment", "run")), db: AsyncSession = Depends(get_db),
) -> ApiResponse[ConflictResponse]:
    conflict = await resolve_conflict(db, user.organization_id, conflict_id, payload.action, user.id)
    await db.commit()
    from app.services.icp.triggers import records_changed

    if payload.action == "accept":
        await records_changed(db, user.organization_id, conflict.record_type, [conflict.record_id], {conflict.field})
    await db.refresh(conflict)
    return ApiResponse(data=serialize_conflict(conflict))
