"""CRM contacts (PRD ACQ-01). DELETE archives; POST /{id}/restore undoes it."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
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
from app.services.crm.contact_service import ContactService

router = APIRouter(prefix="/contacts", tags=["contacts"])


async def _response(service: ContactService, contact: Contact) -> ContactResponse:
    counts = await service.lead_counts([contact.id])
    owners = await service.owners([contact])
    return serialize_contact(contact, lead_count=counts.get(contact.id, 0), owner=owners.get(contact.owner_id))


@router.get("", response_model=ApiResponse[list[ContactResponse]])
async def list_contacts(
    search: str | None = Query(default=None, max_length=255),
    lifecycle_status: list[str] | None = Query(default=None),
    company_id: uuid.UUID | None = Query(default=None),
    owner_id: uuid.UUID | None = Query(default=None),
    source: list[str] | None = Query(default=None),
    verification_status: list[str] | None = Query(
        default=None, description="valid, invalid, risky, catch_all, unknown, error, unverified"
    ),
    icp_profile_id: uuid.UUID | None = Query(default=None),
    icp_score_min: float | None = Query(default=None, ge=0, le=100),
    icp_score_max: float | None = Query(default=None, ge=0, le=100),
    icp_band: list[str] | None = Query(default=None),
    seniority: list[str] | None = Query(default=None),
    department: list[str] | None = Query(default=None),
    enrichment_status: list[str] | None = Query(default=None),
    archived: bool = Query(default=False, description="true lists archived contacts only"),
    sort_by: Literal["created_at", "updated_at", "first_name", "last_name", "email", "lifecycle_status", "icp_score"] = Query(
        default="created_at"
    ),
    sort_desc: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    user: User = Depends(require_permission("contacts", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ContactResponse]]:
    service = ContactService(db)
    contacts, total = await service.list_contacts(
        user.organization_id,
        search=search,
        lifecycle_status=lifecycle_status,
        company_id=company_id,
        owner_id=owner_id,
        source=source,
        verification_status=verification_status,
        icp_profile_id=icp_profile_id,
        icp_score_min=icp_score_min,
        icp_score_max=icp_score_max,
        icp_band=icp_band,
        seniority=seniority,
        department=department,
        enrichment_status=enrichment_status,
        archived=archived,
        sort_by=sort_by,
        sort_desc=sort_desc,
        page=page,
        page_size=page_size,
    )
    counts = await service.lead_counts([c.id for c in contacts])
    owners = await service.owners(contacts)
    return ApiResponse(
        data=[
            serialize_contact(c, lead_count=counts.get(c.id, 0), owner=owners.get(c.owner_id)) for c in contacts
        ],
        meta={"page": page, "page_size": page_size, "total": total},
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
