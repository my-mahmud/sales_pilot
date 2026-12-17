"""Lists and segments (CRM Phase 5, docs/crm/api-contract.md and audience-contract.md)."""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_permission
from app.database.session import get_db
from app.exceptions.errors import ValidationError
from app.models.identity.models import User
from app.schemas.audiences import (
    ContactListCreateRequest,
    ContactListMembershipResponse,
    ContactListResponse,
    ContactListUpdateRequest,
    ListAddContactsRequest,
    ListAddResult,
    SegmentCreateRequest,
    SegmentFieldResponse,
    SegmentMatchResponse,
    SegmentPreviewRequest,
    SegmentPreviewResponse,
    SegmentResponse,
    SegmentUpdateRequest,
)
from app.schemas.common import ApiResponse
from app.schemas.contacts import serialize_contact
from app.schemas.crm import CrmJobResponse
from app.services.crm.contact_service import ContactService
from app.services.crm.crm_jobs import serialize_job
from app.services.segments.evaluator import PreviewResult
from app.services.segments.fields import describe_fields
from app.services.segments.lists import ContactListService
from app.services.segments.segment_service import SegmentService

router = APIRouter(tags=["audiences"])


def _uuid(value: str, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise ValidationError(errors={field: ["Not a valid id."]}) from None


async def _preview_response(
    db: AsyncSession, result: PreviewResult, summary: str, page: int, page_size: int,
) -> SegmentPreviewResponse:
    contacts = ContactService(db)
    counts = await contacts.lead_counts([c.id for c in result.contacts])
    owners = await contacts.owners(result.contacts)
    return SegmentPreviewResponse(
        count=result.count, capped=result.capped, cap=result.cap, summary=summary, page=page, page_size=page_size,
        contacts=[serialize_contact(c, lead_count=counts.get(c.id, 0), owner=owners.get(c.owner_id)) for c in result.contacts],
        duration_ms=result.duration_ms,
    )


# ─── Lists (SEG-01, SEG-02) ──────────────────────────────────────────────────


@router.get("/lists", response_model=ApiResponse[list[ContactListResponse]])
async def list_lists(
    search: str | None = Query(default=None, max_length=150),
    include_archived: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    user: User = Depends(require_permission("lists", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ContactListResponse]]:
    rows, total = await ContactListService(db).list(
        user.organization_id, search=search, include_archived=include_archived, page=page, page_size=page_size,
    )
    return ApiResponse(data=rows, meta={"page": page, "page_size": page_size, "total": total})


@router.post("/lists", response_model=ApiResponse[ContactListResponse], status_code=status.HTTP_201_CREATED)
async def create_list(
    payload: ContactListCreateRequest,
    user: User = Depends(require_permission("lists", "create")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContactListResponse]:
    service = ContactListService(db)
    row = await service.create(user.organization_id, name=payload.name, description=payload.description, actor=user)
    return ApiResponse(data=await service.serialize(row), message="List created.")


@router.get("/lists/{list_id}", response_model=ApiResponse[ContactListResponse])
async def get_list(
    list_id: uuid.UUID,
    user: User = Depends(require_permission("lists", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContactListResponse]:
    service = ContactListService(db)
    return ApiResponse(data=await service.serialize(await service.get(user.organization_id, list_id)))


@router.patch("/lists/{list_id}", response_model=ApiResponse[ContactListResponse])
async def update_list(
    list_id: uuid.UUID,
    payload: ContactListUpdateRequest,
    user: User = Depends(require_permission("lists", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContactListResponse]:
    service = ContactListService(db)
    row = await service.get(user.organization_id, list_id)
    row = await service.update(row, values=payload.model_dump(exclude_unset=True), actor=user)
    return ApiResponse(data=await service.serialize(row), message="List updated.")


@router.delete("/lists/{list_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_list(
    list_id: uuid.UUID,
    user: User = Depends(require_permission("lists", "delete")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    service = ContactListService(db)
    await service.delete(await service.get(user.organization_id, list_id), actor=user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/lists/{list_id}/contacts",
    response_model=ApiResponse[ListAddResult | CrmJobResponse],
    responses={202: {"description": "segment_id given: a job adds the segment's contacts"}},
)
async def add_list_contacts(
    list_id: uuid.UUID,
    payload: ListAddContactsRequest,
    response: Response,
    user: User = Depends(require_permission("lists", "update")),
    db: AsyncSession = Depends(get_db),
):
    service = ContactListService(db)
    row = await service.get(user.organization_id, list_id)
    if row.archived_at is not None:
        raise ValidationError("Restore this list before adding contacts.", errors={"list": ["The list is archived."]})
    if payload.segment_id:
        segment = await SegmentService(db).get(user.organization_id, _uuid(payload.segment_id, "segment_id"))
        job = await service.start_add_segment(row, segment, actor=user, idempotency_key=payload.idempotency_key)
        response.status_code = status.HTTP_202_ACCEPTED
        return ApiResponse(data=serialize_job(job), message="Adding the segment's contacts to the list.")
    ids = [_uuid(i, "contact_ids") for i in payload.contact_ids or []]
    result = await service.add_contacts(row, ids, actor=user)
    response.status_code = status.HTTP_200_OK
    return ApiResponse(data=result, message=f"Added {result.added} contacts.")


@router.delete("/lists/{list_id}/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_list_contact(
    list_id: uuid.UUID,
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("lists", "update")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    service = ContactListService(db)
    await service.remove_contact(await service.get(user.organization_id, list_id), contact_id, actor=user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/contacts/{contact_id}/lists", response_model=ApiResponse[list[ContactListMembershipResponse]])
async def contact_lists(
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("lists", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ContactListMembershipResponse]]:
    await ContactService(db).get(contact_id, user.organization_id)
    return ApiResponse(data=await ContactListService(db).lists_for_contact(user.organization_id, contact_id))


@router.get("/contacts/{contact_id}/segments", response_model=ApiResponse[list[SegmentMatchResponse]])
async def contact_segments(
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("segments", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SegmentMatchResponse]]:
    return ApiResponse(data=await SegmentService(db).segments_for_contact(user, contact_id))


# ─── Segments (SEG-03..08) ───────────────────────────────────────────────────


@router.get("/segments/fields", response_model=ApiResponse[list[SegmentFieldResponse]])
async def segment_fields(
    _user: User = Depends(require_permission("segments", "read")),
) -> ApiResponse[list[SegmentFieldResponse]]:
    return ApiResponse(data=[SegmentFieldResponse(**f) for f in describe_fields()])


@router.post("/segments/preview", response_model=ApiResponse[SegmentPreviewResponse])
async def preview_unsaved(
    payload: SegmentPreviewRequest,
    user: User = Depends(require_permission("segments", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SegmentPreviewResponse]:
    result, summary = await SegmentService(db).preview_rules(
        user.organization_id, payload.rules or {"op": "and", "conditions": []}, user,
        page=payload.page, page_size=payload.page_size,
    )
    return ApiResponse(data=await _preview_response(db, result, summary, payload.page, payload.page_size))


@router.get("/segments", response_model=ApiResponse[list[SegmentResponse]])
async def list_segments(
    search: str | None = Query(default=None, max_length=150),
    include_archived: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    user: User = Depends(require_permission("segments", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SegmentResponse]]:
    rows, total = await SegmentService(db).list(
        user.organization_id, search=search, include_archived=include_archived, page=page, page_size=page_size,
    )
    return ApiResponse(data=rows, meta={"page": page, "page_size": page_size, "total": total})


@router.post("/segments", response_model=ApiResponse[SegmentResponse], status_code=status.HTTP_201_CREATED)
async def create_segment(
    payload: SegmentCreateRequest,
    user: User = Depends(require_permission("segments", "create")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SegmentResponse]:
    service = SegmentService(db)
    row = await service.create(
        user.organization_id, name=payload.name, description=payload.description, rules=payload.rules, actor=user,
    )
    return ApiResponse(data=await service.serialize(row), message="Segment saved.")


@router.get("/segments/{segment_id}", response_model=ApiResponse[SegmentResponse])
async def get_segment(
    segment_id: uuid.UUID,
    user: User = Depends(require_permission("segments", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SegmentResponse]:
    service = SegmentService(db)
    return ApiResponse(data=await service.serialize(await service.get(user.organization_id, segment_id)))


@router.patch("/segments/{segment_id}", response_model=ApiResponse[SegmentResponse])
async def update_segment(
    segment_id: uuid.UUID,
    payload: SegmentUpdateRequest,
    user: User = Depends(require_permission("segments", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SegmentResponse]:
    service = SegmentService(db)
    row = await service.get(user.organization_id, segment_id)
    row = await service.update(row, values=payload.model_dump(exclude_unset=True), actor=user)
    return ApiResponse(data=await service.serialize(row), message="Segment updated.")


@router.delete("/segments/{segment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_segment(
    segment_id: uuid.UUID,
    user: User = Depends(require_permission("segments", "delete")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    service = SegmentService(db)
    await service.delete(await service.get(user.organization_id, segment_id), actor=user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/segments/{segment_id}/preview", response_model=ApiResponse[SegmentPreviewResponse])
async def preview_saved(
    segment_id: uuid.UUID,
    payload: SegmentPreviewRequest | None = None,
    user: User = Depends(require_permission("segments", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SegmentPreviewResponse]:
    payload = payload or SegmentPreviewRequest()
    service = SegmentService(db)
    row = await service.get(user.organization_id, segment_id)
    result, summary = await service.preview_saved(row, user, page=payload.page, page_size=payload.page_size)
    return ApiResponse(data=await _preview_response(db, result, summary, payload.page, payload.page_size))


@router.get("/segments/{segment_id}/explain/{contact_id}", response_model=ApiResponse[dict])
async def explain_segment(
    segment_id: uuid.UUID,
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("segments", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict]:
    service = SegmentService(db)
    return ApiResponse(data=await service.explain(await service.get(user.organization_id, segment_id), user, contact_id))
