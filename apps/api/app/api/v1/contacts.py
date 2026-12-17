"""CRM contacts (PRD ACQ-01, CRM-01..12). DELETE archives; POST /{id}/restore undoes it.

CRM Phase 4 adds: richer list filters and export, company relationships,
the contact timeline (notes, calls, system events), audit history and merge.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_permission
from app.database.session import get_db
from app.models.crm.models import Contact
from app.models.identity.models import User
from app.schemas.common import ApiResponse
from app.schemas.contacts import (
    ContactCreateRequest,
    ContactResponse,
    ContactUpdateRequest,
    serialize_contact,
)
from app.schemas.crm import (
    ActivityCreateRequest,
    AuditEntryResponse,
    MergeRequest,
    MergeResponse,
    RelationshipCreateRequest,
    RelationshipResponse,
    TimelineActivityResponse,
)
from app.services.crm.activity_service import ActivityService
from app.services.crm.contact_service import ContactService, ContactSort
from app.services.crm.merge_service import MergeService
from app.services.crm.relationship_service import RelationshipService, serialize_relationship
from app.services.note_service import NoteService

router = APIRouter(prefix="/contacts", tags=["contacts"])


@dataclass
class ContactFilters:
    """Query parameters shared by the list and the export (CRM-07)."""

    search: str | None = Query(default=None, max_length=255)
    lifecycle_status: list[str] | None = Query(default=None)
    company_id: uuid.UUID | None = Query(default=None)
    owner_id: uuid.UUID | None = Query(default=None)
    source: list[str] | None = Query(default=None)
    verification_status: list[str] | None = Query(
        default=None, description="valid, invalid, risky, catch_all, unknown, error, unverified"
    )
    icp_profile_id: uuid.UUID | None = Query(default=None)
    icp_score_min: float | None = Query(default=None, ge=0, le=100)
    icp_score_max: float | None = Query(default=None, ge=0, le=100)
    icp_band: list[str] | None = Query(default=None)
    seniority: list[str] | None = Query(default=None)
    department: list[str] | None = Query(default=None)
    enrichment_status: list[str] | None = Query(default=None)
    job_title: str | None = Query(default=None, max_length=255, description="Job title contains")
    has_company: bool | None = Query(default=None, description="false = B2C contacts without a company")
    created_after: datetime | None = Query(default=None)
    created_before: datetime | None = Query(default=None)
    last_activity_after: datetime | None = Query(default=None)
    last_activity_before: datetime | None = Query(default=None)
    ids: list[uuid.UUID] | None = Query(default=None, description="Only these contacts (selection)")
    list_id: uuid.UUID | None = Query(default=None, description="Only members of this list")
    archived: bool = Query(default=False, description="true lists archived contacts only")

    def as_kwargs(self) -> dict:
        return dict(self.__dict__)


async def _response(service: ContactService, contact: Contact) -> ContactResponse:
    counts = await service.lead_counts([contact.id])
    owners = await service.owners([contact])
    return serialize_contact(contact, lead_count=counts.get(contact.id, 0), owner=owners.get(contact.owner_id))


@router.get("", response_model=ApiResponse[list[ContactResponse]])
async def list_contacts(
    filters: ContactFilters = Depends(),
    sort_by: Literal[
        "created_at", "updated_at", "first_name", "last_name", "email", "lifecycle_status", "icp_score", "last_activity_at",
    ] = Query(default="created_at"),
    sort_desc: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    user: User = Depends(require_permission("contacts", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ContactResponse]]:
    service = ContactService(db)
    sort: ContactSort = sort_by
    contacts, total = await service.list_contacts(
        user.organization_id, **filters.as_kwargs(), sort_by=sort, sort_desc=sort_desc, page=page, page_size=page_size,
    )
    counts = await service.lead_counts([c.id for c in contacts])
    owners = await service.owners(contacts)
    return ApiResponse(
        data=[
            serialize_contact(c, lead_count=counts.get(c.id, 0), owner=owners.get(c.owner_id)) for c in contacts
        ],
        meta={"page": page, "page_size": page_size, "total": total},
    )


@router.get("/export")
async def export_contacts(
    filters: ContactFilters = Depends(),
    user: User = Depends(require_permission("contacts", "export")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    service = ContactService(db)
    csv_text = await service.export_csv(service.filtered_query(user.organization_id, **filters.as_kwargs()), actor=user)
    return Response(
        content=csv_text, media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="contacts.csv"'},
    )


@router.post("", response_model=ApiResponse[ContactResponse], status_code=status.HTTP_201_CREATED)
async def create_contact(
    payload: ContactCreateRequest,
    user: User = Depends(require_permission("contacts", "create")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContactResponse]:
    service = ContactService(db)
    contact = await service.create(organization_id=user.organization_id, payload=payload, actor=user)
    return ApiResponse(data=await _response(service, contact), message="Contact created.")


@router.get("/{contact_id}", response_model=ApiResponse[ContactResponse])
async def get_contact(
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContactResponse]:
    service = ContactService(db)
    contact = await service.get(contact_id, user.organization_id)
    return ApiResponse(data=await _response(service, contact))


@router.patch("/{contact_id}", response_model=ApiResponse[ContactResponse])
async def update_contact(
    contact_id: uuid.UUID,
    payload: ContactUpdateRequest,
    user: User = Depends(require_permission("contacts", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContactResponse]:
    service = ContactService(db)
    contact = await service.get(contact_id, user.organization_id)
    contact = await service.update(contact, payload=payload, actor=user)
    return ApiResponse(data=await _response(service, contact), message="Contact updated.")


@router.delete("/{contact_id}", response_model=ApiResponse[ContactResponse])
async def archive_contact(
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "delete")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContactResponse]:
    service = ContactService(db)
    contact = await service.get(contact_id, user.organization_id)
    contact = await service.archive(contact, actor=user)
    return ApiResponse(data=await _response(service, contact), message="Contact archived.")


@router.post("/{contact_id}/restore", response_model=ApiResponse[ContactResponse])
async def restore_contact(
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "delete")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContactResponse]:
    service = ContactService(db)
    contact = await service.get(contact_id, user.organization_id)
    contact = await service.restore(contact, actor=user)
    return ApiResponse(data=await _response(service, contact), message="Contact restored.")


# ─── Company relationships (CRM-04, CRM-06) ──────────────────────────────────


@router.get("/{contact_id}/companies", response_model=ApiResponse[list[RelationshipResponse]])
async def list_contact_companies(
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[RelationshipResponse]]:
    contact = await ContactService(db).get(contact_id, user.organization_id)
    rels = await RelationshipService(db).list_for_contact(user.organization_id, contact)
    return ApiResponse(data=[serialize_relationship(r) for r in rels])


@router.post(
    "/{contact_id}/companies", response_model=ApiResponse[RelationshipResponse], status_code=status.HTTP_201_CREATED,
)
async def add_contact_company(
    contact_id: uuid.UUID,
    payload: RelationshipCreateRequest,
    user: User = Depends(require_permission("contacts", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[RelationshipResponse]:
    from app.exceptions.errors import ValidationError

    if not payload.company_id:
        raise ValidationError(errors={"company_id": ["Pick a company."]})
    try:
        company_id = uuid.UUID(payload.company_id)
    except ValueError:
        raise ValidationError(errors={"company_id": ["Not a valid id."]}) from None
    rel = await RelationshipService(db).add(
        user.organization_id, contact_id=contact_id, company_id=company_id, payload=payload, actor=user,
    )
    return ApiResponse(data=serialize_relationship(rel), message="Company linked.")


# ─── Timeline (ACT-01, ACT-03) ───────────────────────────────────────────────


@router.get("/{contact_id}/activities", response_model=ApiResponse[list[TimelineActivityResponse]])
async def list_contact_activities(
    contact_id: uuid.UUID,
    types: list[str] | None = Query(default=None, alias="type", description="Only these activity types"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    user: User = Depends(require_permission("contacts", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[TimelineActivityResponse]]:
    await ContactService(db).get(contact_id, user.organization_id)
    rows, total = await ActivityService(db).contact_timeline(
        user.organization_id, contact_id, page=page, page_size=page_size, types=types,
    )
    return ApiResponse(data=rows, meta={"page": page, "page_size": page_size, "total": total})


@router.post(
    "/{contact_id}/activities", response_model=ApiResponse[TimelineActivityResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_contact_activity(
    contact_id: uuid.UUID,
    payload: ActivityCreateRequest,
    user: User = Depends(require_permission("notes", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TimelineActivityResponse]:
    contact = await ContactService(db).get(contact_id, user.organization_id)
    service = ActivityService(db)
    activity = await service.log_manual(
        organization_id=user.organization_id, payload=payload, actor=user,
        contact_id=contact.id, company_id=contact.company_id,
    )
    return ApiResponse(
        data=(await service.serialize([activity]))[0],
        message="Call logged." if payload.type == "call" else "Note added.",
    )


@router.patch("/{contact_id}/notes/{note_id}", response_model=ApiResponse[None])
async def update_contact_note(
    contact_id: uuid.UUID,
    note_id: uuid.UUID,
    payload: dict,
    user: User = Depends(require_permission("notes", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    from app.exceptions.errors import ValidationError

    await ContactService(db).get(contact_id, user.organization_id)
    content = payload.get("content")
    if content is not None and (not isinstance(content, str) or not content.strip()):
        raise ValidationError(errors={"content": ["Write something first."]})
    await NoteService(db).update(
        note_id=note_id, content=content.strip() if content else None, is_pinned=payload.get("is_pinned"),
        actor=user, contact_id=contact_id,
    )
    return ApiResponse(message="Note updated.")


@router.delete("/{contact_id}/notes/{note_id}", response_model=ApiResponse[None])
async def delete_contact_note(
    contact_id: uuid.UUID,
    note_id: uuid.UUID,
    user: User = Depends(require_permission("notes", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    await ContactService(db).get(contact_id, user.organization_id)
    await NoteService(db).delete(note_id=note_id, actor=user, contact_id=contact_id)
    return ApiResponse(message="Note deleted.")


# ─── Audit history (CRM-10, PRD 10 item 8) ───────────────────────────────────


@router.get("/{contact_id}/audit", response_model=ApiResponse[list[AuditEntryResponse]])
async def contact_audit(
    contact_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    user: User = Depends(require_permission("contacts", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[AuditEntryResponse]]:
    service = ContactService(db)
    contact = await service.get(contact_id, user.organization_id)
    rows, total = await service.audit_history(contact, page=page, page_size=page_size)
    return ApiResponse(
        data=[
            AuditEntryResponse(
                id=str(r.id), action=str(r.action), actor_id=str(r.actor_id) if r.actor_id else None,
                actor_email=r.actor_email, changes=r.changes, created_at=r.created_at,
            )
            for r in rows
        ],
        meta={"page": page, "page_size": page_size, "total": total},
    )


# ─── Merge (CRM-11, DQ-07, DQ-08) ────────────────────────────────────────────


@router.post("/{contact_id}/merge", response_model=ApiResponse[list[MergeResponse]])
async def merge_contacts(
    contact_id: uuid.UUID,
    payload: MergeRequest,
    user: User = Depends(require_permission("contacts", "merge")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[MergeResponse]]:
    from app.exceptions.errors import ValidationError

    try:
        merge_ids = [uuid.UUID(i) for i in payload.merge_ids]
        candidate_id = uuid.UUID(payload.duplicate_candidate_id) if payload.duplicate_candidate_id else None
    except ValueError:
        raise ValidationError(errors={"merge_ids": ["Not a valid contact id."]}) from None
    records = await MergeService(db).merge(
        user.organization_id, contact_id, merge_ids=merge_ids, field_choices=payload.field_choices,
        actor=user, duplicate_candidate_id=candidate_id,
    )
    return ApiResponse(data=[serialize_merge(r) for r in records], message="Contacts merged.")


@router.get("/{contact_id}/merges", response_model=ApiResponse[list[MergeResponse]])
async def contact_merges(
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("contacts", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[MergeResponse]]:
    rows, total = await MergeService(db).list(user.organization_id, contact_id=contact_id, page=1, page_size=50)
    return ApiResponse(data=[serialize_merge(r) for r in rows], meta={"total": total})


def serialize_merge(record, *, merged_by_name: str | None = None) -> MergeResponse:
    snapshot = record.merged_snapshot or {}
    name = " ".join(p for p in (snapshot.get("first_name"), snapshot.get("last_name")) if p) or snapshot.get("email")
    return MergeResponse(
        id=str(record.id), survivor_id=str(record.survivor_id), merged_id=str(record.merged_id),
        moved_counts=record.moved_counts or {}, field_choices=record.field_choices,
        merged_by=str(record.merged_by) if record.merged_by else None, merged_by_name=merged_by_name,
        merged_at=record.merged_at, reverted_at=record.reverted_at, merged_name=name,
    )
