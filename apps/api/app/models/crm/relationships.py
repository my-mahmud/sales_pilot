"""
CRM Phase 4 — contact/company relationships, duplicate review, merges and
small CRM background jobs.

- `ContactCompanyRelationship`: a contact can work with many companies over
  time (CRM decision 3). At most one *open* relationship is primary; the
  database enforces it with a partial unique index. `contacts.company_id`
  stays as the current-primary pointer so existing code keeps working
  (services/crm/relationship_service.py keeps both in step).
- `DuplicateCandidate`: a possible duplicate pair waiting for review
  (DQ-04). Pairs are stored with `record_a_id < record_b_id` so a pair can
  only be queued once.
- `ContactMerge`: who merged which contact into which, with a snapshot of the
  merged-away contact and the ids of every row moved, so a merge can be
  undone (DQ-07, DQ-08).
- `CrmJob`: tracking row for small CRM background jobs (duplicate scan,
  adding a segment to a list). Bulk endpoints return its id with 202.
"""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import BaseModel

RELATIONSHIP_TYPES: tuple[str, ...] = ("employee", "former_employee", "contractor", "advisor", "board_member", "partner", "other")


class ContactCompanyRelationship(BaseModel):
    __tablename__ = "contact_company_relationships"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    relationship_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="employee", server_default="employee",
        comment="employee, former_employee, contractor, advisor, board_member, partner, other",
    )
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="Job title at this company")
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="NULL = current relationship"
    )

    company = relationship("Company", foreign_keys=[company_id], lazy="raise")
    contact = relationship("Contact", foreign_keys=[contact_id], lazy="raise")

    __table_args__ = (
        # At most one current primary company per contact.
        Index(
            "uq_ccr_one_open_primary", "contact_id", unique=True,
            postgresql_where=text("is_primary AND ended_at IS NULL AND deleted_at IS NULL"),
        ),
        # One current relationship per contact/company pair (ended ones are history).
        Index(
            "uq_ccr_open_pair", "contact_id", "company_id", unique=True,
            postgresql_where=text("ended_at IS NULL AND deleted_at IS NULL"),
        ),
        Index("ix_ccr_org_company", "organization_id", "company_id"),
        Index("ix_ccr_org_contact", "organization_id", "contact_id"),
    )


class DuplicateCandidate(BaseModel):
    __tablename__ = "duplicate_candidates"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(20), nullable=False, default="contact", server_default="contact")
    record_a_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    record_b_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    signal: Mapped[str] = mapped_column(
        String(30), nullable=False, comment="phone, name_company, name_email_domain"
    )
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    evidence: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open", server_default="open", comment="open, merged, dismissed"
    )
    resolved_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("uq_duplicate_candidates_pair", "organization_id", "entity_type", "record_a_id", "record_b_id", unique=True),
        Index("ix_duplicate_candidates_org_status", "organization_id", "status", "score"),
        Index("ix_duplicate_candidates_b", "record_b_id"),
    )


class ContactMerge(BaseModel):
    __tablename__ = "contact_merges"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    survivor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    merged_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    duplicate_candidate_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    merged_snapshot: Mapped[dict] = mapped_column(
        JSONB, nullable=False, comment="Every column of the merged-away contact, as it was"
    )
    survivor_before: Mapped[dict] = mapped_column(
        JSONB, nullable=False, comment="Survivor fields the merge changed, with their old values"
    )
    field_choices: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    moved_counts: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    moved_ids: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, comment="table -> ids moved to the survivor (used to undo)"
    )
    merged_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    merged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    reverted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reverted_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        Index("ix_contact_merges_org_survivor", "organization_id", "survivor_id"),
        Index("ix_contact_merges_org_merged", "organization_id", "merged_id"),
        Index("ix_contact_merges_org_created", "organization_id", "created_at"),
    )


class CrmJob(BaseModel):
    __tablename__ = "crm_jobs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    job_type: Mapped[str] = mapped_column(String(40), nullable=False, comment="duplicate_scan, list_add_segment")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued", server_default="queued",
        comment="queued, processing, completed, failed",
    )
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    result: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    requested_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_crm_jobs_org_created", "organization_id", "created_at"),
        Index("ix_crm_jobs_active", "status", "heartbeat_at", postgresql_where=text("status IN ('queued', 'processing')")),
        Index(
            "uq_crm_jobs_org_idempotency", "organization_id", "idempotency_key", unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )
