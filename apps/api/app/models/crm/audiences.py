"""
CRM Phase 5 — audiences: static contact lists and dynamic segments.

- `ContactList`: a named, hand-curated set of contacts (SEG-01). Contacts
  only in v1 (CRM decision 12).
- `ContactListMembership`: one contact in one list (SEG-02). Unique per
  list+contact; `source` says how it got there (manual, segment, merge).
- `Segment`: saved AND/OR rules evaluated live against current CRM data
  (SEG-03..07, decision 11). `last_count` / `last_evaluated_at` are only a
  cache for list views; membership is always computed when asked.
"""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, BaseModel

MEMBERSHIP_SOURCES: tuple[str, ...] = ("manual", "segment", "merge", "import")


class ContactList(BaseModel):
    __tablename__ = "contact_lists"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index(
            "uq_contact_lists_org_name", "organization_id", text("lower(name)"), unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_contact_lists_org_created", "organization_id", "created_at"),
    )


class ContactListMembership(Base):
    """Junction row; lightweight (no soft delete): removing a contact deletes the row."""

    __tablename__ = "contact_list_memberships"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    list_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contact_lists.id", ondelete="CASCADE"), nullable=False
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False
    )
    added_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="manual", server_default="manual", comment="manual, segment, merge, import"
    )
    source_ref: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="Segment id when added from a segment")

    __table_args__ = (
        Index("uq_clm_list_contact", "list_id", "contact_id", unique=True),
        Index("ix_clm_org_contact", "organization_id", "contact_id"),
        Index("ix_clm_list_added", "list_id", "added_at"),
    )


class Segment(BaseModel):
    __tablename__ = "segments"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rules: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{\"op\": \"and\", \"conditions\": []}'::jsonb"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="Bumped on every rules change")
    last_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="Cached size from the last evaluation")
    last_evaluated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index(
            "uq_segments_org_name", "organization_id", text("lower(name)"), unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_segments_org_created", "organization_id", "created_at"),
    )
