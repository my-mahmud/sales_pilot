from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.crm.models import Contact

# "archived" is not set by hand: DELETE /contacts/{id} archives, /restore undoes it.
LifecycleStatus = Literal["new", "active", "qualified", "disqualified", "customer"]
LIFECYCLE_STATUSES: tuple[str, ...] = ("new", "active", "qualified", "disqualified", "customer")


class _ContactFields(BaseModel):
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    job_title: str | None = Field(default=None, max_length=255)
    department: str | None = Field(default=None, max_length=100)
    seniority: Literal["owner", "c_level", "vp", "head", "director", "manager", "senior", "entry", "intern"] | None = None
    linkedin_url: str | None = Field(default=None, max_length=512)
    twitter_handle: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    timezone: str | None = Field(default=None, max_length=50)
    is_decision_maker: bool | None = None
    company_id: str | None = None
    owner_id: str | None = None


class ContactCreateRequest(_ContactFields):
    lifecycle_status: LifecycleStatus = "new"


class ContactUpdateRequest(_ContactFields):
    """Only the fields sent are changed; send null to clear one."""

    lifecycle_status: LifecycleStatus | None = None


class ContactCompanyRef(BaseModel):
    id: str
    name: str


class ContactOwnerRef(BaseModel):
    id: str
    full_name: str
    email: str


class ContactResponse(BaseModel):
    id: str
    first_name: str | None
    last_name: str | None
    full_name: str
    email: str | None
    email_verification_status: str | None = None
    email_verified_at: datetime | None = None
    email_verified_by: str | None = None
    phone: str | None
    job_title: str | None
    seniority: str | None = None
    icp_score: float | None = None
    icp_band: str | None = None
    icp_profile_id: str | None = None
    enrichment_status: str | None = None
    enriched_at: datetime | None = None
    department: str | None
    linkedin_url: str | None
    twitter_handle: str | None
    country: str | None
    timezone: str | None
    is_decision_maker: bool | None
    lifecycle_status: str
    company: ContactCompanyRef | None
    owner: ContactOwnerRef | None
    source: str | None
    source_ref: str | None
    import_job_id: str | None
    lead_count: int
    last_activity_at: datetime | None = None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


def serialize_contact(contact: Contact, *, lead_count: int = 0, owner=None) -> ContactResponse:
    company = contact.company
    return ContactResponse(
        id=str(contact.id),
        first_name=contact.first_name,
        last_name=contact.last_name,
        full_name=contact.full_name,
        email=contact.email,
        email_verification_status=contact.email_verification_status,
        email_verified_at=contact.email_verified_at,
        email_verified_by=contact.email_verified_by,
        phone=contact.phone,
        job_title=contact.job_title,
        department=contact.department,
        seniority=contact.seniority,
        icp_score=contact.icp_score,
        icp_band=contact.icp_band,
        icp_profile_id=str(contact.icp_profile_id) if contact.icp_profile_id else None,
        enrichment_status=contact.enrichment_status,
        enriched_at=contact.enriched_at,
        linkedin_url=contact.linkedin_url,
        twitter_handle=contact.twitter_handle,
        country=contact.country,
        timezone=contact.timezone,
        is_decision_maker=contact.is_decision_maker,
        lifecycle_status=contact.lifecycle_status,
        company=ContactCompanyRef(id=str(company.id), name=company.name) if company is not None else None,
        owner=(
            ContactOwnerRef(id=str(owner.id), full_name=owner.full_name, email=owner.email)
            if owner is not None else None
        ),
        source=contact.source,
        source_ref=contact.source_ref,
        import_job_id=str(contact.import_job_id) if contact.import_job_id else None,
        lead_count=lead_count,
        last_activity_at=contact.last_activity_at,
        archived_at=contact.archived_at,
        created_at=contact.created_at,
        updated_at=contact.updated_at,
    )
