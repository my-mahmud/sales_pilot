"""CRM Phase 4 schemas: timeline, notes/calls, company relationships,
duplicate review, merges and CRM jobs."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.models.crm.relationships import RELATIONSHIP_TYPES

RelationshipType = Literal["employee", "former_employee", "contractor", "advisor", "board_member", "partner", "other"]
assert set(RELATIONSHIP_TYPES) == set(RelationshipType.__args__)  # type: ignore[attr-defined]

# ─── Timeline ────────────────────────────────────────────────────────────────


class TimelineActivityResponse(BaseModel):
    id: str
    activity_type: str
    summary: str | None
    actor_id: str | None
    actor_name: str | None
    #: "user" when a person did it, otherwise "system" (ACT-05).
    source: Literal["user", "system"]
    lead_id: str | None
    company_id: str | None
    contact_id: str | None
    #: The email, meeting, campaign, job, note... this event links to (ACT-06).
    entity_type: str | None
    entity_id: str | None
    #: Note text for note events, call details for call events.
    body: str | None = None
    metadata: dict | None
    occurred_at: datetime


class CallDetails(BaseModel):
    direction: Literal["outbound", "inbound"] = "outbound"
    outcome: Literal["connected", "voicemail", "no_answer", "busy", "wrong_number", "other"] = "connected"
    duration_minutes: int | None = Field(default=None, ge=0, le=24 * 60)


class ActivityCreateRequest(BaseModel):
    """A manual note or call log (ACT-03)."""

    type: Literal["note", "call"]
    content: str = Field(min_length=1, max_length=20000)
    occurred_at: datetime | None = Field(default=None, description="When the call happened; defaults to now")
    call: CallDetails | None = None
    is_pinned: bool = False
    #: Retrying the same request with the same key creates one activity.
    idempotency_key: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _call_only_for_calls(self) -> "ActivityCreateRequest":
        if self.type == "call" and self.call is None:
            self.call = CallDetails()
        if self.type == "note" and self.call is not None:
            raise ValueError("Call details only apply to type 'call'.")
        content = self.content.strip()
        if not content:
            raise ValueError("Write something first.")
        self.content = content
        return self


# ─── Relationships ───────────────────────────────────────────────────────────


class RelationshipCreateRequest(BaseModel):
    contact_id: str | None = Field(default=None, description="Required on POST /companies/{id}/contacts")
    company_id: str | None = Field(default=None, description="Required on POST /contacts/{id}/companies")
    relationship_type: RelationshipType = "employee"
    title: str | None = Field(default=None, max_length=255)
    is_primary: bool | None = Field(default=None, description="Default: primary when the contact has none")
    started_at: datetime | None = None


class RelationshipUpdateRequest(BaseModel):
    relationship_type: RelationshipType | None = None
    title: str | None = Field(default=None, max_length=255)
    is_primary: bool | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None


class RelationshipCompanyRef(BaseModel):
    id: str
    name: str
    domain: str | None
    industry: str | None


class RelationshipContactRef(BaseModel):
    id: str
    full_name: str
    email: str | None
    job_title: str | None
    lifecycle_status: str
    email_verification_status: str | None
    archived_at: datetime | None


class RelationshipResponse(BaseModel):
    id: str
    contact_id: str
    company_id: str
    relationship_type: str
    title: str | None
    is_primary: bool
    is_current: bool
    started_at: datetime | None
    ended_at: datetime | None
    created_at: datetime
    company: RelationshipCompanyRef | None = None
    contact: RelationshipContactRef | None = None


# ─── Duplicates / merges ─────────────────────────────────────────────────────


class DuplicateContactSummary(BaseModel):
    id: str
    full_name: str
    first_name: str | None
    last_name: str | None
    email: str | None
    phone: str | None
    job_title: str | None
    company_name: str | None
    lifecycle_status: str
    source: str | None
    lead_count: int
    activity_count: int
    created_at: datetime
    archived_at: datetime | None
    fields: dict


class DuplicateCandidateResponse(BaseModel):
    id: str
    signal: str
    score: float
    evidence: dict | None
    status: str
    resolved_at: datetime | None
    created_at: datetime
    record_a: DuplicateContactSummary | None
    record_b: DuplicateContactSummary | None


class MergeRequest(BaseModel):
    merge_ids: list[str] = Field(min_length=1, max_length=10, description="Contacts merged into the survivor")
    #: field -> id of the contact whose value wins. Unlisted fields keep the
    #: survivor's value, or take the merged contact's when the survivor's is empty.
    field_choices: dict[str, str] = Field(default_factory=dict)
    duplicate_candidate_id: str | None = None


class MergeResponse(BaseModel):
    id: str
    survivor_id: str
    merged_id: str
    moved_counts: dict
    field_choices: dict | None
    merged_by: str | None
    merged_by_name: str | None = None
    merged_at: datetime
    reverted_at: datetime | None
    merged_name: str | None = None


class AuditEntryResponse(BaseModel):
    id: str
    action: str
    actor_id: str | None
    actor_email: str | None
    changes: dict | None
    created_at: datetime


class CrmJobResponse(BaseModel):
    id: str
    job_type: str
    status: str
    total: int
    processed: int
    result: dict | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
