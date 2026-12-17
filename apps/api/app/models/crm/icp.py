"""
Enrichment, ICP profiles and ICP scoring (CRM Phase 3,
prompts/phases/phase-03-enrichment-icp.md).

* An **ICP profile** holds weighted criteria; an organization can have many,
  one marked default. Editing criteria, ideal text or bands bumps `version`.
* An **ICP score** is the current score of one lead/contact against one
  profile, with a per-criterion breakdown. The primary score is cached on the
  lead/contact row (`icp_score`, `icp_band`, `icp_profile_id`).
* An **ICP decision** is one AI answer (Jev or LLM) to one AI-question
  criterion. Rows double as the answer cache (`cache_key`) and the cost log.
* An **enrichment job** enriches and/or scores a set of records; its items
  make it resumable and let "retry" pick only failed/partial records.
* **Enrichment results** keep field-level provenance; **field conflicts** are
  the review list for values enrichment was not allowed to overwrite.

The Jev API key is stored Fernet-encrypted on `icp_settings`, never returned
by the API and never logged.
"""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel

def _org_fk() -> ForeignKey:
    return ForeignKey("organizations.id", ondelete="CASCADE")


class IcpSettings(BaseModel):
    """One row per organization; created with defaults on first read."""

    __tablename__ = "icp_settings"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _org_fk(), nullable=False, unique=True)
    auto_score_new: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true"),
        comment="Score new leads/contacts against the default ICP automatically",
    )
    ai_on_new: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"),
        comment="Also ask AI-question criteria when auto-scoring new records (costs credits)",
    )
    model_order: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="jev_then_llm",
        comment="jev_then_llm, llm_only, jev_only",
    )
    monthly_budget_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    jev_api_key_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    jev_base_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    jev_model: Mapped[str] = mapped_column(String(60), nullable=False, server_default="jev-latest")
    jev_last_test_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    jev_last_test_ok: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    jev_last_test_error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)


class IcpProfile(BaseModel):
    __tablename__ = "icp_profiles"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _org_fk(), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ideal_text: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="Free-text ideal customer; context for AI-question criteria",
    )
    criteria: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"),
        comment="[{id, type, label, weight, must_have, rule}]",
    )
    bands: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{\"A\": 80, \"B\": 60, \"C\": 40}'::jsonb"),
    )
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active", comment="active, archived")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")

    __table_args__ = (
        Index(
            "uq_icp_profiles_org_default", "organization_id", unique=True,
            postgresql_where=text("is_default AND status = 'active'"),
        ),
    )


class IcpScore(BaseModel):
    """Current score of one record against one profile (replaced on rescore)."""

    __tablename__ = "icp_scores"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _org_fk(), nullable=False)
    record_type: Mapped[str] = mapped_column(String(20), nullable=False, comment="lead, contact")
    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("icp_profiles.id", ondelete="CASCADE"), nullable=False,
    )
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    band: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    coverage: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    disqualified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="scored, partial, insufficient_data, error",
    )
    breakdown: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    models_used: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("record_type", "record_id", "profile_id", name="uq_icp_scores_record_profile"),
        Index("ix_icp_scores_org_profile_score", "organization_id", "profile_id", "score"),
    )


class IcpDecision(BaseModel):
    """One AI answer to one AI-question criterion; cache + cost log."""

    __tablename__ = "icp_decisions"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _org_fk(), nullable=False)
    cache_key: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(String(20), nullable=False, comment="criterion, title")
    profile_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("icp_profiles.id", ondelete="SET NULL"), nullable=True,
    )
    criterion_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    record_type: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    record_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    model: Mapped[str] = mapped_column(String(80), nullable=False, comment="jev:<version> or llm:<provider>/<model>")
    answer: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    probabilities: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    __table_args__ = (
        Index("ix_icp_decisions_org_cache", "organization_id", "cache_key"),
        Index("ix_icp_decisions_org_created", "organization_id", "created_at"),
    )


class EnrichmentJob(BaseModel):
    __tablename__ = "enrichment_jobs"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _org_fk(), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(20), nullable=False, comment="enrich (then score), score")
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="manual", comment="manual, profile_rescore, auto, retry",
    )
    target_type: Mapped[str] = mapped_column(String(20), nullable=False, comment="lead, contact")
    profile_ids: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    options: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), comment="{force_research, include_ai}",
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="queued",
        comment="queued, processing, completed, partial, failed, cancelled",
    )
    total: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    processed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    counts: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    requested_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    retry_of_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)


class EnrichmentJobItem(BaseModel):
    __tablename__ = "enrichment_job_items"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _org_fk(), nullable=False)
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("enrichment_jobs.id", ondelete="CASCADE"), nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="pending",
        comment="pending, completed, partial, failed, skipped",
    )
    detail: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    __table_args__ = (
        UniqueConstraint("job_id", "record_id", name="uq_enrichment_job_items_job_record"),
        Index("ix_enrichment_job_items_job_position", "job_id", "position"),
    )


class EnrichmentResult(BaseModel):
    """One value for one field with its provenance. `is_current` marks the value
    the record column holds."""

    __tablename__ = "enrichment_results"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _org_fk(), nullable=False)
    record_type: Mapped[str] = mapped_column(String(20), nullable=False, comment="lead, contact, company")
    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    field: Mapped[str] = mapped_column(String(60), nullable=False)
    value: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True, comment='{"v": <value>}')
    source_type: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="manual_verified, provider, rule, ai_inferred",
    )
    provider: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    source_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    __table_args__ = (
        Index("ix_enrichment_results_record", "record_type", "record_id", "field"),
        Index("ix_enrichment_results_org", "organization_id"),
    )


class ResearchSource(BaseModel):
    __tablename__ = "research_sources"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _org_fk(), nullable=False)
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False, comment="website, llm_knowledge")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_for: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True)
    ai_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)


class FieldConflict(BaseModel):
    __tablename__ = "field_conflicts"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _org_fk(), nullable=False)
    record_type: Mapped[str] = mapped_column(String(20), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    field: Mapped[str] = mapped_column(String(60), nullable=False)
    current_value: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    current_source: Mapped[str] = mapped_column(String(20), nullable=False)
    incoming_value: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    incoming_source: Mapped[str] = mapped_column(String(20), nullable=False)
    incoming_provider: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="open", comment="open, accepted, rejected")
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    resolved_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_field_conflicts_org_status", "organization_id", "status"),
        Index("ix_field_conflicts_record", "record_type", "record_id"),
    )
