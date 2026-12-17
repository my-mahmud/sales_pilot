"""
CRM Domain — Company, Contact, Lead, LeadScore, Tag, Note, Activity, Attachment.

Architecture decisions:
- Company and Contact are separate from Lead.
  A Company can have many Contacts; a Lead is a *sales opportunity* that
  links a Contact (the prospect) to a Company. This mirrors how HubSpot,
  Salesforce, and Apollo model their CRM data. It avoids denormalization
  (storing company info on every lead row) and allows re-use of company
  research across multiple leads at the same company.

- LeadScore is a separate table (not a column on Lead) because:
  1. The score is computed by an AI agent and changes over time.
  2. We keep a history of scores for trend analysis.
  3. The score has multiple sub-dimensions (intent, fit, urgency) that
     would pollute the Lead table.

- Activity is an append-only event log. We never update activities.
  This makes the timeline auditable and easy to stream in real time.

- Tags use a Tag + LeadTag junction pattern instead of a JSONB array
  because tags need to be filterable, countable, and renameable efficiently.

- Attachment references S3 object keys, not binary data. We never store
  files in PostgreSQL — that would destroy I/O performance at scale.
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer,
    String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.models.base import Base, BaseModel
from app.models.enums import ActivityTypeEnum, CompanySizeEnum, CompanyStatusEnum, LeadStatusEnum

if TYPE_CHECKING:
    from app.models.identity.models import User, Organization
    from app.models.campaigns.models import CampaignLead
    from app.models.communication.models import Email, Meeting
    from app.models.ai.models import AIJob, AIOutput


# ─── Association Tables ───────────────────────────────────────────────────────

class LeadTag(Base):
    """M:M between Lead and Tag."""
    __tablename__ = "lead_tags"
    __table_args__ = (
        Index("ix_lead_tags_lead", "lead_id"),
        Index("ix_lead_tags_tag", "tag_id"),
    )

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True
    )
    tagged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    tagged_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class CompanyTag(Base):
    """M:M between Company and Tag — reuses the same `tags` table as leads
    (Tag is organization-scoped, not lead-specific), so a tag created for a
    lead can be reused on a company and vice versa without duplication."""
    __tablename__ = "company_tags"
    __table_args__ = (
        Index("ix_company_tags_company", "company_id"),
        Index("ix_company_tags_tag", "tag_id"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True
    )
    tagged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    tagged_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


# ─── Core Tables ─────────────────────────────────────────────────────────────

class Company(BaseModel):
    """
    Represents a real-world business entity.

    company_research is stored in CompanyResearch (AI domain) to keep AI artifacts
    separate from CRM facts. This table stores what we *know* about the company
    from the user's input; CompanyResearch stores what the AI *discovered*.

    Why not store research here?
    Because AI research can be re-run, has versioning, and contains embeddings.
    Mixing that with CRM data creates a wide table that's hard to maintain.
    """
    __tablename__ = "companies"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    # Indexed by ix_companies_org_owner (organization_id, owner_id).
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    legal_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    logo_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    website: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    domain: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, index=True,
        comment="Normalized domain (no www) for deduplication"
    )
    linkedin_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    twitter_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    facebook_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    instagram_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    industry: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    sub_industry: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    country: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    state: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    postal_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    address: Mapped[Optional[dict]] = mapped_column(
        JSONB, nullable=True,
        comment="Structured street address: {line1, line2}. City/state/country/postal_code are separate columns."
    )
    employee_count: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="Self-reported/researched real-world headcount — distinct from contact_count (CRM records on file)"
    )
    size_range: Mapped[Optional[CompanySizeEnum]] = mapped_column(String(20), nullable=True)
    annual_revenue: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False, comment="ISO 4217 code")
    founded_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    status: Mapped[CompanyStatusEnum] = mapped_column(
        String(20), default=CompanyStatusEnum.PROSPECT, nullable=False, index=True
    )
    # Indexed by ix_companies_org_archived (organization_id, archived_at).
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    technologies: Mapped[Optional[list]] = mapped_column(
        ARRAY(String), nullable=True,
        comment="Tech stack inferred from research (e.g. ['Salesforce', 'AWS'])"
    )
    enrichment_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    enriched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_: Mapped[Optional[dict]] = mapped_column("metadata", JSONB, nullable=True)

    # Relationships
    owner: Mapped[Optional["User"]] = relationship("User", foreign_keys=[owner_id])
    contacts: Mapped[List["Contact"]] = relationship(
        "Contact", back_populates="company", cascade="all, delete-orphan"
    )
    leads: Mapped[List["Lead"]] = relationship(
        "Lead", back_populates="company"
    )
    tags: Mapped[List["Tag"]] = relationship("Tag", secondary="company_tags", back_populates="companies")
    notes: Mapped[List["Note"]] = relationship(
        "Note", back_populates="company", cascade="all, delete-orphan"
    )
    activities: Mapped[List["Activity"]] = relationship(
        "Activity", back_populates="company", cascade="all, delete-orphan"
    )
    attachments: Mapped[List["Attachment"]] = relationship(
        "Attachment", back_populates="company", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("organization_id", "domain", name="uq_company_org_domain"),
        Index("ix_companies_org_name", "organization_id", "name"),
        Index("ix_companies_org_owner", "organization_id", "owner_id"),
        Index("ix_companies_org_archived", "organization_id", "archived_at"),
        # Segment filter fields (CRM Phase 5).
        Index("ix_companies_org_industry", "organization_id", "industry"),
        Index("ix_companies_org_country", "organization_id", "country"),
        Index("ix_companies_org_employee_count", "organization_id", "employee_count"),
    )

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None


class Contact(BaseModel):
    """
    A person at a Company. A Contact becomes a Lead when there is a sales
    opportunity — the Contact record persists beyond any single campaign.

    Design rationale: Separating Contact from Lead allows the same person
    to appear in multiple campaigns without data duplication.
    """
    __tablename__ = "contacts"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=True, index=True
    )
    # Names are optional: an ingested row only has to carry an email (CRM
    # Phase 1 decision), so a contact can be created from email alone.
    first_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    last_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    # Optional since the Contacts module: a contact needs an email, or a
    # first name plus a phone (CRM decision 7, ck_contacts_identity below).
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    email_normalized: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True,
        comment="lower(trim(email)) — the duplicate-match key (see services/crm/normalization.py)"
    )
    email_valid: Mapped[Optional[bool]] = mapped_column(
        Boolean, nullable=True,
        comment="Result of email validation check (None = not yet checked)"
    )
    # Latest email verification verdict (CRM Phase 2, models/crm/verification.py).
    # email_valid above is derived from it: valid -> true, invalid -> false.
    email_verification_status: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True,
        comment="valid, invalid, risky, catch_all, unknown, error (NULL = never verified)"
    )
    email_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    email_verified_by: Mapped[Optional[str]] = mapped_column(
        String(30), nullable=True, comment="Provider whose result set the verdict"
    )
    # CRM Phase 3: derived seniority, primary ICP score (cached from icp_scores),
    # enrichment state. See app/models/crm/icp.py.
    seniority: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, comment="Derived from job title: owner, c_level, vp, head, director, manager, senior, entry, intern"
    )
    icp_score: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, comment="Primary ICP score 0-100 (default ICP, else best)"
    )
    icp_band: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    icp_profile_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    enrichment_status: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, comment="pending, queued, processing, completed, partial, failed"
    )
    enriched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    normalized_phone: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, comment="E.164-style match key from services/crm/normalization.py"
    )
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    job_title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    department: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    linkedin_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    twitter_handle: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    country: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    timezone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    is_decision_maker: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="active", nullable=False,
        comment="Simple active/inactive flag for the Company > Employees display; full contact lifecycle management belongs to the future Contacts module"
    )
    # CRM lifecycle (docs/crm/target-erd.md). Kept separate from `status`
    # above and from every lead/verification/enrichment state.
    lifecycle_status: Mapped[str] = mapped_column(
        String(20), default="new", server_default="new", nullable=False,
        comment="new, active, qualified, disqualified, customer, archived"
    )
    source: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="manual, csv_import, google_sheet, api, lead_backfill"
    )
    source_ref: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, comment="Id in the source, e.g. lead source id or lead id"
    )
    import_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("import_jobs.id", ondelete="SET NULL"),
        nullable=True, index=True
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # CRM Phase 4: newest activity on this contact's timeline, kept by the
    # Activity insert hook below (list column, sort and segment field).
    last_activity_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_: Mapped[Optional[dict]] = mapped_column("metadata", JSONB, nullable=True)

    # Relationships
    company: Mapped[Optional["Company"]] = relationship("Company", back_populates="contacts")
    leads: Mapped[List["Lead"]] = relationship("Lead", back_populates="contact")

    __table_args__ = (
        # One live contact per normalized email per organization. Partial so a
        # soft-deleted contact never blocks re-creating the same person.
        Index(
            "uq_contacts_org_email_norm", "organization_id", "email_normalized",
            unique=True, postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_contacts_org_company", "organization_id", "company_id"),
        Index("ix_contacts_org_verification", "organization_id", "email_verification_status"),
        Index("ix_contacts_org_icp_score", "organization_id", "icp_score"),
        # CRM Phase 4/5: list sort/filter and segment fields.
        Index("ix_contacts_org_last_activity", "organization_id", "last_activity_at"),
        Index("ix_contacts_org_created", "organization_id", "created_at"),
        Index("ix_contacts_org_lifecycle", "organization_id", "lifecycle_status"),
        Index("ix_contacts_org_source", "organization_id", "source"),
        Index("ix_contacts_org_country", "organization_id", "country"),
        Index("ix_contacts_org_seniority", "organization_id", "seniority"),
        Index("ix_contacts_org_owner", "organization_id", "owner_id"),
        # Duplicate signals (services/crm/duplicate_service.py).
        Index(
            "ix_contacts_org_phone", "organization_id", "normalized_phone",
            postgresql_where=text("normalized_phone IS NOT NULL AND deleted_at IS NULL"),
        ),
        Index(
            "ix_contacts_org_lower_name", "organization_id", text("lower(first_name)"), text("lower(last_name)"),
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # Segment filter fields (CRM Phase 5).
        Index("ix_contacts_org_icp_band", "organization_id", "icp_band"),
        Index("ix_contacts_org_email_domain", "organization_id", text("split_part(email_normalized, '@', 2)")),
        CheckConstraint(
            "email_normalized IS NOT NULL OR (first_name IS NOT NULL AND normalized_phone IS NOT NULL)",
            name="ck_contacts_identity",
        ),
    )

    # Keep the match keys in step with the values, whichever code sets them.
    # (Bulk inserts that bypass the ORM, like the ingestion pipeline's
    # ON CONFLICT insert, set the keys themselves.)
    @validates("email")
    def _sync_email_normalized(self, _key: str, value: Optional[str]) -> Optional[str]:
        from app.services.crm.normalization import normalize_email

        self.email_normalized = normalize_email(value)
        return value

    @validates("phone")
    def _sync_normalized_phone(self, _key: str, value: Optional[str]) -> Optional[str]:
        from app.services.crm.normalization import normalize_phone

        self.normalized_phone = normalize_phone(value)
        return value

    @property
    def full_name(self) -> str:
        return " ".join(part for part in (self.first_name, self.last_name) if part) or self.email or ""


class Lead(BaseModel):
    """
    A sales opportunity. Links a Contact to a Company within a sales pipeline.

    Why does Lead reference both Contact and Company separately?
    Because a Contact might not always have a Company (indie freelancers),
    and a Company might exist before we identify the right Contact.
    Both FKs are nullable to support partial data imports.

    owner_id: The sales rep responsible for this lead.
    source: How the lead was acquired (CSV import, manual, API, etc.).
    status: Global pipeline stage (different from CampaignLead.status which
            is campaign-specific progress).
    """
    __tablename__ = "leads"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    contact_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="SET NULL"),
        nullable=True, index=True
    )
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=True, index=True
    )
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True
    )

    # Core fields
    status: Mapped[LeadStatusEnum] = mapped_column(
        String(30), default=LeadStatusEnum.NEW, nullable=False, index=True
    )
    source: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True,
        comment="Import source: csv, manual, api, linkedin, etc."
    )
    priority: Mapped[int] = mapped_column(
        Integer, default=0,
        comment="0-100 priority score; higher = more important"
    )

    # Denormalized convenience fields (synced from Contact/Company at import time)
    # These avoid joins on the hot path (list view, export, sequence builder).
    # They are refreshed whenever the linked Contact or Company is updated.
    first_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    last_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    # Latest email verification verdict for this email (see Contact).
    email_verification_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    email_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    email_verified_by: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    # CRM Phase 3: derived seniority, primary ICP score (cached from icp_scores),
    # enrichment state. See app/models/crm/icp.py.
    seniority: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, comment="Derived from job title: owner, c_level, vp, head, director, manager, senior, entry, intern"
    )
    department: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    icp_score: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, comment="Primary ICP score 0-100 (default ICP, else best)"
    )
    icp_band: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    icp_profile_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    enrichment_status: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, comment="pending, queued, processing, completed, partial, failed"
    )
    enriched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    company_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    job_title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    website: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    linkedin_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    twitter_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    industry: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    country: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    state: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    address: Mapped[Optional[dict]] = mapped_column(
        JSONB, nullable=True,
        comment="Structured street address: {line1, line2, postal_code}. City/state/country are separate columns."
    )
    phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    company_size: Mapped[Optional[CompanySizeEnum]] = mapped_column(
        String(20), nullable=True,
        comment="Denormalized from Company.size_range; free-standing when no linked Company"
    )
    revenue: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, comment="Denormalized from Company.annual_revenue"
    )
    employee_count: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="Denormalized from Company.employee_count"
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Simple, user-editable relevance score (0-100). Distinct from LeadScore
    # below, which is an append-only *history* of AI-computed multi-dimension
    # scores — this is the plain CRM-style single number shown in list/detail
    # views until an AI scoring job (future module) starts writing LeadScore
    # rows, at which point the UI can prefer the latest LeadScore instead.
    lead_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Indexed by ix_leads_org_favorite / ix_leads_org_archived (with organization_id).
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # AI-generated fields
    icp_match_score: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Ideal Customer Profile match score (0.0-1.0)"
    )
    buying_intent_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    custom_fields: Mapped[Optional[dict]] = mapped_column(
        JSONB, nullable=True,
        comment="Organization-defined custom fields (dynamic schema)"
    )
    notes_text: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
        comment="Quick inline note; structured notes go to the Note table"
    )

    # Timestamps
    contacted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    replied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    converted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    contact: Mapped[Optional["Contact"]] = relationship("Contact", back_populates="leads")
    company: Mapped[Optional["Company"]] = relationship("Company", back_populates="leads")
    owner: Mapped[Optional["User"]] = relationship("User", foreign_keys=[owner_id])
    tags: Mapped[List["Tag"]] = relationship("Tag", secondary="lead_tags", back_populates="leads")
    notes: Mapped[List["Note"]] = relationship(
        "Note", back_populates="lead", cascade="all, delete-orphan"
    )
    activities: Mapped[List["Activity"]] = relationship(
        "Activity", back_populates="lead", cascade="all, delete-orphan"
    )
    scores: Mapped[List["LeadScore"]] = relationship(
        "LeadScore", back_populates="lead", cascade="all, delete-orphan",
        order_by="LeadScore.scored_at.desc()"
    )
    campaign_leads: Mapped[List["CampaignLead"]] = relationship(
        "CampaignLead", back_populates="lead"
    )
    emails: Mapped[List["Email"]] = relationship("Email", back_populates="lead")
    meetings: Mapped[List["Meeting"]] = relationship("Meeting", back_populates="lead")
    attachments: Mapped[List["Attachment"]] = relationship(
        "Attachment", back_populates="lead", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_leads_org_status", "organization_id", "status"),
        Index("ix_leads_org_owner", "organization_id", "owner_id"),
        Index("ix_leads_created_at", "created_at"),
        Index("ix_leads_org_archived", "organization_id", "is_archived"),
        Index("ix_leads_org_favorite", "organization_id", "is_favorite"),
        Index("ix_leads_org_verification", "organization_id", "email_verification_status"),
        Index("ix_leads_org_icp_score", "organization_id", "icp_score"),
        # Duplicate check on every ingested row: `lower(email)` per org.
        Index("ix_leads_org_lower_email", "organization_id", text("lower(email)")),
    )

    @property
    def full_name(self) -> str:
        return " ".join(part for part in (self.first_name, self.last_name) if part) or "Unknown"


class LeadScore(BaseModel):
    """
    Historical AI-generated scores for a lead.
    We never update scores — we insert new rows. This gives a scoring history
    useful for training future models and understanding score drift.
    """
    __tablename__ = "lead_scores"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    ai_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_jobs.id", ondelete="SET NULL"),
        nullable=True
    )
    overall_score: Mapped[float] = mapped_column(Float, nullable=False)
    icp_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    buying_intent_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    urgency_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fit_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    reasoning: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    factors: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    scored_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    model_version: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    # Relationships
    lead: Mapped["Lead"] = relationship("Lead", back_populates="scores")

    __table_args__ = (
        Index("ix_lead_scores_lead_scored", "lead_id", "scored_at"),
    )


class Tag(BaseModel):
    """
    Organizational tags, shared across leads and companies. Tags are scoped
    to an organization, not to a single entity type.
    Using a proper Tag table (vs JSONB array) enables:
    - Fast filtering: WHERE EXISTS (SELECT 1 FROM lead_tags lt JOIN tags t ON ...)
    - Tag rename without touching every lead/company row
    - Tag analytics (most common tags, etc.)
    """
    __tablename__ = "tags"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    color: Mapped[Optional[str]] = mapped_column(
        String(7), nullable=True,
        comment="Hex color code e.g. #FF5733"
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    leads: Mapped[List["Lead"]] = relationship(
        "Lead", secondary="lead_tags", back_populates="tags"
    )
    companies: Mapped[List["Company"]] = relationship(
        "Company", secondary="company_tags", back_populates="tags"
    )

    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_tag_org_name"),
    )


class Note(BaseModel):
    """
    Structured notes on a Lead *or* a Company. Supports rich text (HTML
    stored as text). Notes are append-friendly but can be edited
    (updated_at tracks changes).

    lead_id/company_id are both nullable and mutually exclusive (exactly one
    is set) — this table started Lead-only; the Company module (CRM >
    Companies) reuses it instead of introducing a parallel CompanyNote table,
    per the "no duplicate logic" rule. Application code (NoteService) is
    responsible for setting exactly one anchor.
    """
    __tablename__ = "notes"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    lead_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=True, index=True
    )
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=True, index=True
    )
    # CRM Phase 4: notes on a contact (third anchor, same rule: exactly one set).
    contact_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="CASCADE"),
        nullable=True, index=True
    )
    author_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False)

    # Relationships
    lead: Mapped[Optional["Lead"]] = relationship("Lead", back_populates="notes")
    company: Mapped[Optional["Company"]] = relationship("Company", back_populates="notes")
    author: Mapped[Optional["User"]] = relationship("User", foreign_keys=[author_id])


class Activity(BaseModel):
    """
    Append-only timeline of events for a Lead *or* a Company (mutually
    exclusive anchors — see Note's docstring for the same pattern/rationale).

    Why append-only? Because updating a single status field destroys history.
    With append-only events we can reconstruct the full timeline, compute
    time-to-open, time-to-reply, and feed data into analytics/ML pipelines.

    entity_type / entity_id allow linking to any related object (Email, Meeting, etc.)
    without a FK to every possible table.
    """
    __tablename__ = "activities"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    lead_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=True, index=True
    )
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=True, index=True
    )
    # CRM Phase 4: the contact this happened to. Filled automatically from the
    # lead's contact when only lead_id is given (see the insert hook below), so
    # every existing email/reply/meeting event also reaches the contact timeline.
    contact_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="SET NULL"),
        nullable=True,
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True,
        comment="Same key in one org = same event; the second insert is dropped (ACT-07)",
    )
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        comment="NULL for system/AI-generated activities"
    )
    activity_type: Mapped[ActivityTypeEnum] = mapped_column(
        String(50), nullable=False, index=True
    )
    summary: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    entity_type: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True,
        comment="Polymorphic reference: 'email', 'meeting', 'note', etc."
    )
    entity_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), nullable=True,
        comment="ID of the referenced entity (no FK — polymorphic)"
    )
    metadata_: Mapped[Optional[dict]] = mapped_column("metadata", JSONB, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    lead: Mapped[Optional["Lead"]] = relationship("Lead", back_populates="activities")
    company: Mapped[Optional["Company"]] = relationship("Company", back_populates="activities")
    actor: Mapped[Optional["User"]] = relationship("User", foreign_keys=[actor_id])

    __table_args__ = (
        Index("ix_activities_org_lead", "organization_id", "lead_id"),
        Index("ix_activities_org_company", "organization_id", "company_id"),
        Index("ix_activities_type_occurred", "activity_type", "occurred_at"),
        Index("ix_activities_entity", "entity_type", "entity_id"),
        Index("ix_activities_org_contact_occurred", "organization_id", "contact_id", text("occurred_at DESC")),
        Index("ix_activities_org_company_occurred", "organization_id", "company_id", text("occurred_at DESC")),
        Index(
            "uq_activities_org_idempotency", "organization_id", "idempotency_key", unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )


class Attachment(BaseModel):
    """
    File attachments for leads *or* companies (call recordings, proposals,
    etc.). Files are stored on local disk via StorageService; this table
    stores the metadata. lead_id/company_id are mutually exclusive, mirroring
    Note/Activity's polymorphism.
    """
    __tablename__ = "attachments"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    lead_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=True, index=True
    )
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=True, index=True
    )
    uploaded_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    file_key: Mapped[str] = mapped_column(
        String(1024), nullable=False,
        comment="S3 object key"
    )
    file_size: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    mime_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    # Relationships
    lead: Mapped[Optional["Lead"]] = relationship("Lead", back_populates="attachments")
    company: Mapped[Optional["Company"]] = relationship("Company", back_populates="attachments")
    uploader: Mapped[Optional["User"]] = relationship("User", foreign_keys=[uploaded_by])


# ─── Activity insert hooks (CRM Phase 4) ───────────────────────────────────────
# Every code path that inserts an Activity through the ORM (ActivityRepository,
# services that add Activity(...) directly) goes through these, so contact
# timelines and `contacts.last_activity_at` stay right without touching each
# caller. Bulk inserts that bypass the ORM set contact_id themselves and call
# `touch_last_activity` (services/crm/activity_service.py).

from sqlalchemy import event as _event  # noqa: E402


@_event.listens_for(Activity, "before_insert")
def _activity_fill_contact(_mapper, connection, target: "Activity") -> None:
    if target.contact_id is None and target.lead_id is not None:
        target.contact_id = connection.execute(
            select_contact_for_lead(target.lead_id)
        ).scalar_one_or_none()
    if target.occurred_at is None:
        from datetime import timezone as _tz

        target.occurred_at = datetime.now(_tz.utc)


@_event.listens_for(Activity, "after_insert")
def _activity_touch_contact(_mapper, connection, target: "Activity") -> None:
    if target.contact_id is not None:
        connection.execute(touch_last_activity_statement([target.contact_id], target.occurred_at))


def select_contact_for_lead(lead_id: uuid.UUID):
    from sqlalchemy import select

    return select(Lead.contact_id).where(Lead.id == lead_id)


def touch_last_activity_statement(contact_ids: list, occurred_at: datetime):
    from sqlalchemy import update

    return (
        update(Contact.__table__)
        .where(
            Contact.__table__.c.id.in_(contact_ids),
            (Contact.__table__.c.last_activity_at.is_(None)) | (Contact.__table__.c.last_activity_at < occurred_at),
        )
        # Keep updated_at: a new timeline event is not an edit of the contact.
        .values(last_activity_at=occurred_at, updated_at=Contact.__table__.c.updated_at)
    )
