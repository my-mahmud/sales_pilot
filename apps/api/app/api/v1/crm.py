"""CRM Phase 4 routes that don't belong to one resource router: duplicate
review, merge recovery, relationship edits, company contacts and company
timeline posts, and CRM job status."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_permission
from app.database.session import get_db
from app.exceptions.errors import ValidationError
from app.models.identity.models import User
from app.schemas.common import ApiResponse
from app.schemas.crm import (
    ActivityCreateRequest,
    CrmJobResponse,
    DuplicateCandidateResponse,
    MergeResponse,
    RelationshipCreateRequest,
    RelationshipResponse,
    RelationshipUpdateRequest,
    TimelineActivityResponse,
)
from app.services.company_service import CompanyService
from app.services.crm.activity_service import ActivityService
from app.services.crm.crm_jobs import CrmJobService, serialize_job
from app.services.crm.duplicate_service import DuplicateService
from app.services.crm.merge_service import MergeService
from app.services.crm.relationship_service import RelationshipService, serialize_relationship
from app.api.v1.contacts import serialize_merge

router = APIRouter(tags=["crm"])


# ─── Duplicates (DQ-04, DQ-07) ───────────────────────────────────────────────


@router.get("/duplicates", response_model=ApiResponse[list[DuplicateCandidateResponse]])
async def list_duplicates(
    status_filter: str = Query(default="open", alias="status", pattern="^(open|merged|dismissed)$"),
    contact_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    user: User = Depends(require_permission("duplicates", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[DuplicateCandidateResponse]]:
    rows, total = await DuplicateService(db).list(
        user.organization_id, status=status_filter, contact_id=contact_id, page=page, page_size=page_size,
    )
    return ApiResponse(data=rows, meta={"page": page, "page_size": page_size, "total": total})


@router.post("/duplicates/scan", response_model=ApiResponse[CrmJobResponse], status_code=status.HTTP_202_ACCEPTED)
async def scan_duplicates(
    idempotency_key: str | None = Query(default=None, max_length=100),
    user: User = Depends(require_permission("duplicates", "resolve")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CrmJobResponse]:
    job = await CrmJobService(db).create(
        user.organization_id, "duplicate_scan", params={}, actor=user, idempotency_key=idempotency_key,
    )
    return ApiResponse(data=serialize_job(job), message="Looking for possible duplicates.")


@router.get("/duplicates/{candidate_id}", response_model=ApiResponse[DuplicateCandidateResponse])
async def get_duplicate(
    candidate_id: uuid.UUID,
    user: User = Depends(require_permission("duplicates", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[DuplicateCandidateResponse]:
    return ApiResponse(data=await DuplicateService(db).get_response(user.organization_id, candidate_id))


@router.post("/duplicates/{candidate_id}/dismiss", response_model=ApiResponse[DuplicateCandidateResponse])
async def dismiss_duplicate(
    candidate_id: uuid.UUID,
    user: User = Depends(require_permission("duplicates", "resolve")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[DuplicateCandidateResponse]:
    row = await DuplicateService(db).dismiss(user.organization_id, candidate_id, actor=user)
    return ApiResponse(data=row, message="Marked as not a duplicate.")


# ─── Merge history and undo ──────────────────────────────────────────────────


@router.get("/contact-merges", response_model=ApiResponse[list[MergeResponse]])
async def list_merges(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    user: User = Depends(require_permission("duplicates", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[MergeResponse]]:
    rows, total = await MergeService(db).list(user.organization_id, page=page, page_size=page_size)
    names = await _user_names(db, {r.merged_by for r in rows if r.merged_by})
    return ApiResponse(
        data=[serialize_merge(r, merged_by_name=names.get(r.merged_by)) for r in rows],
        meta={"page": page, "page_size": page_size, "total": total},
    )


@router.post("/contact-merges/{merge_id}/revert", response_model=ApiResponse[MergeResponse])
async def revert_merge(
    merge_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "merge")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[MergeResponse]:
    record = await MergeService(db).revert(user.organization_id, merge_id, actor=user)
    return ApiResponse(data=serialize_merge(record), message="Merge undone. Both contacts are back.")


# ─── Relationships (CRM-04, CRM-05) ──────────────────────────────────────────


@router.get("/companies/{company_id}/contacts", response_model=ApiResponse[list[RelationshipResponse]])
async def list_company_contacts(
    company_id: uuid.UUID,
    include_ended: bool = Query(default=False),
    search: str | None = Query(default=None, max_length=255),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    user: User = Depends(require_permission("companies", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[RelationshipResponse]]:
    await CompanyService(db).require_company(company_id, user.organization_id)
    rows, total = await RelationshipService(db).list_for_company(
        user.organization_id, company_id, include_ended=include_ended, search=search, page=page, page_size=page_size,
    )
    return ApiResponse(
        data=[serialize_relationship(r, with_company=False, with_contact=True) for r in rows],
        meta={"page": page, "page_size": page_size, "total": total},
    )


@router.post(
    "/companies/{company_id}/contacts", response_model=ApiResponse[RelationshipResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_company_contact(
    company_id: uuid.UUID,
    payload: RelationshipCreateRequest,
    user: User = Depends(require_permission("contacts", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[RelationshipResponse]:
    if not payload.contact_id:
        raise ValidationError(errors={"contact_id": ["Pick a contact."]})
    try:
        contact_id = uuid.UUID(payload.contact_id)
    except ValueError:
        raise ValidationError(errors={"contact_id": ["Not a valid id."]}) from None
    rel = await RelationshipService(db).add(
        user.organization_id, contact_id=contact_id, company_id=company_id, payload=payload, actor=user,
    )
    return ApiResponse(data=serialize_relationship(rel, with_contact=True), message="Contact linked.")


@router.patch("/contact-company-relationships/{relationship_id}", response_model=ApiResponse[RelationshipResponse])
async def update_relationship(
    relationship_id: uuid.UUID,
    payload: RelationshipUpdateRequest,
    user: User = Depends(require_permission("contacts", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[RelationshipResponse]:
    rel = await RelationshipService(db).update(user.organization_id, relationship_id, payload=payload, actor=user)
    return ApiResponse(data=serialize_relationship(rel, with_contact=True), message="Relationship updated.")


@router.delete("/contact-company-relationships/{relationship_id}", response_model=ApiResponse[RelationshipResponse])
async def end_relationship(
    relationship_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[RelationshipResponse]:
    rel = await RelationshipService(db).end(user.organization_id, relationship_id, actor=user)
    return ApiResponse(data=serialize_relationship(rel, with_contact=True), message="Relationship ended. It stays in the history.")


# ─── Company timeline posts (ACT-02, ACT-03) ─────────────────────────────────


@router.post(
    "/companies/{company_id}/activities", response_model=ApiResponse[TimelineActivityResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_company_activity(
    company_id: uuid.UUID,
    payload: ActivityCreateRequest,
    user: User = Depends(require_permission("notes", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TimelineActivityResponse]:
    await CompanyService(db).require_company(company_id, user.organization_id)
    service = ActivityService(db)
    activity = await service.log_manual(organization_id=user.organization_id, payload=payload, actor=user, company_id=company_id)
    return ApiResponse(
        data=(await service.serialize([activity]))[0],
        message="Call logged." if payload.type == "call" else "Note added.",
    )


# ─── Jobs ────────────────────────────────────────────────────────────────────


@router.get("/crm-jobs/{job_id}", response_model=ApiResponse[CrmJobResponse])
async def get_crm_job(
    job_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CrmJobResponse]:
    return ApiResponse(data=serialize_job(await CrmJobService(db).get(user.organization_id, job_id)))


async def _user_names(db: AsyncSession, ids: set) -> dict:
    if not ids:
        return {}
    users = await db.scalars(select(User).where(User.id.in_(ids)))
    return {u.id: u.full_name for u in users}
