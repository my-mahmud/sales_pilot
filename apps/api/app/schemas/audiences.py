"""Request/response shapes for lists and segments (CRM Phase 5)."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.contacts import ContactResponse

MAX_SYNC_IDS = 5000


def _strip(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    return value or None


class ContactListCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter a name.")
        return value

    @field_validator("description")
    @classmethod
    def _description(cls, value: Optional[str]) -> Optional[str]:
        return _strip(value)


class ContactListUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    description: Optional[str] = Field(default=None, max_length=2000)
    archived: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Enter a name.")
        return value


class UserRef(BaseModel):
    id: str
    full_name: str


class ContactListResponse(BaseModel):
    id: str
    name: str
    description: Optional[str]
    owner: Optional[UserRef]
    member_count: int
    archived_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


class ListAddContactsRequest(BaseModel):
    """Exactly one of contact_ids (added now) or segment_id (202 + job)."""

    contact_ids: Optional[list[str]] = Field(default=None, max_length=MAX_SYNC_IDS)
    segment_id: Optional[str] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _one_source(self) -> "ListAddContactsRequest":
        if bool(self.contact_ids) == bool(self.segment_id):
            raise ValueError("Send contact_ids or segment_id, not both.")
        return self


class ListAddResult(BaseModel):
    added: int
    already_members: int
    skipped: int = Field(description="Ids that are not visible contacts in this organization")


class ContactListMembershipResponse(BaseModel):
    list_id: str
    list_name: str
    archived: bool
    added_at: datetime
    source: str
    added_by: Optional[UserRef]


class SegmentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: Optional[str] = Field(default=None, max_length=2000)
    rules: dict[str, Any] = Field(default_factory=lambda: {"op": "and", "conditions": []})

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter a name.")
        return value


class SegmentUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    description: Optional[str] = Field(default=None, max_length=2000)
    rules: Optional[dict[str, Any]] = None
    archived: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Enter a name.")
        return value


class SegmentResponse(BaseModel):
    id: str
    name: str
    description: Optional[str]
    rules: dict[str, Any]
    summary: str
    version: int
    last_count: Optional[int]
    last_evaluated_at: Optional[datetime]
    owner: Optional[UserRef]
    archived_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


class SegmentPreviewRequest(BaseModel):
    rules: Optional[dict[str, Any]] = Field(default=None, description="Required for /segments/preview")
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)


class SegmentPreviewResponse(BaseModel):
    count: int
    capped: bool = Field(description="True when more contacts match than the row cap; count is the cap")
    cap: int
    summary: str
    page: int
    page_size: int
    contacts: list[ContactResponse]
    duration_ms: float


class SegmentMatchResponse(BaseModel):
    id: str
    name: str
    summary: str


class SegmentFieldResponse(BaseModel):
    key: str
    label: str
    type: str
    group: str
    operators: list[dict[str, str]]
    choices: list[dict[str, str]]
    description: Optional[str] = None
    min: Optional[float] = None
    max: Optional[float] = None
