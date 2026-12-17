"""
Contact/lead email verification (CRM Phase 2, prompts/phases/phase-02-email-verification.md).

A *run* verifies one email address through an ordered pipeline of providers
(Internal, Reacher, ZeroBounce, NeverBounce, Hunter). Every pipeline step gets
one *result* row, including steps that were skipped, so the UI can show where
each check passed or failed. A *job* is a bulk request that fans out into runs.

The verdict belongs to the email address: when a run finishes, the cached
columns on every contact and lead in the organization with that address are
updated (`email_verification_status`, `email_verified_at`, `email_verified_by`).

Provider API keys are stored Fernet-encrypted (app/security/crypto.py) on
`email_verification_provider_configs`, never returned by the API and never logged.
"""

import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import BaseModel


class EmailVerificationSettings(BaseModel):
    """One row per organization; created with defaults on first read."""

    __tablename__ = "email_verification_settings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, unique=True,
    )
    default_steps: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[\"reacher\", \"zerobounce\", \"neverbounce\", \"hunter\"]'::jsonb"),
        comment="Ordered external providers for the org default pipeline (internal always runs first)",
    )
    default_stop_rule: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default="stop_on_definitive",
        comment="stop_on_definitive, stop_on_fail, run_all",
    )
    freshness_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default="90")
    allow_custom_pipeline: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true"),
        comment="false = users can only run the org default pipeline",
    )


class EmailVerificationProviderConfig(BaseModel):
    """Per-organization provider credentials and limits. Without a row, a
    provider still works when platform keys are set in the environment."""

    __tablename__ = "email_verification_provider_configs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    api_key_encrypted: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="Fernet-encrypted API key (Reacher: shared secret header)",
    )
    base_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True, comment="Reacher server URL")
    monthly_quota: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="Max credits per calendar month (UTC); NULL = no limit",
    )
    cost_per_check: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, comment="Estimated cost of one credit, for usage reports",
    )
    last_test_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_ok: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    last_test_message: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    last_credits: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="Credits left at the provider, from the last test",
    )

    __table_args__ = (
        UniqueConstraint("organization_id", "provider", name="uq_ev_provider_configs_org_provider"),
    )


class EmailVerificationJob(BaseModel):
    """Bulk verification. `targets` holds one entry per unique email:
    {"email", "contact_id", "lead_id"}; `processed` is the resume point."""

    __tablename__ = "email_verification_jobs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    target_type: Mapped[str] = mapped_column(String(10), nullable=False, comment="lead or contact")
    targets: Mapped[list] = mapped_column(JSONB, nullable=False)
    pipeline: Mapped[dict] = mapped_column(JSONB, nullable=False, comment="Resolved pipeline snapshot")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="queued",
        comment="queued, processing, completed, cancelled, failed",
    )
    total: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    processed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    skipped_no_email: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    counts: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), comment="final status -> number of emails",
    )
    credits: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), comment="provider -> credits used",
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    stop_reason: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)

    __table_args__ = (
        Index("ix_ev_jobs_org_created", "organization_id", "created_at"),
        Index("ix_ev_jobs_status_heartbeat", "status", "heartbeat_at"),
    )


class EmailVerificationRun(BaseModel):
    """One verification of one email address through one pipeline."""

    __tablename__ = "email_verification_runs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, comment="Normalized (lower/trim)")
    contact_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True,
    )
    lead_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="SET NULL"), nullable=True,
    )
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("email_verification_jobs.id", ondelete="SET NULL"), nullable=True,
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False, comment="single or bulk")
    pipeline: Mapped[dict] = mapped_column(
        JSONB, nullable=False, comment="{mode, steps, stop_rule, force} as resolved when requested",
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="queued", comment="queued, running, completed, failed",
    )
    final_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    decided_by: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    conflict: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    credits_total: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)

    results: Mapped[List["EmailVerificationResult"]] = relationship(
        "EmailVerificationResult", back_populates="run", cascade="all, delete-orphan",
        order_by="EmailVerificationResult.step_index",
    )

    __table_args__ = (
        Index("ix_ev_runs_org_contact", "organization_id", "contact_id", "created_at"),
        Index("ix_ev_runs_org_lead", "organization_id", "lead_id", "created_at"),
        Index("ix_ev_runs_org_email", "organization_id", "email", "created_at"),
        Index("ix_ev_runs_status_heartbeat", "status", "heartbeat_at"),
        # A bulk job verifies each email once, even if a task is delivered twice.
        Index(
            "uq_ev_runs_job_email", "job_id", "email",
            unique=True, postgresql_where=text("job_id IS NOT NULL"),
        ),
    )


class EmailVerificationResult(BaseModel):
    """One pipeline step of one run (executed, reused from cache, or skipped)."""

    __tablename__ = "email_verification_results"

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("email_verification_runs.id", ondelete="CASCADE"), nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    outcome: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="pass, fail, warn, inconclusive, error, skipped",
    )
    status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, comment="Normalized status")
    provider_status: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="Raw provider code")
    sub_status: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    flags: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    raw: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True, comment="Provider response (12 months)")
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    credits_used: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    cached_from_result_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("email_verification_results.id", ondelete="SET NULL"), nullable=True,
    )
    skip_reason: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    run: Mapped["EmailVerificationRun"] = relationship("EmailVerificationRun", back_populates="results")

    __table_args__ = (
        UniqueConstraint("run_id", "step_index", name="uq_ev_results_run_step"),
        # Freshness lookup: latest result for (org, provider, email).
        Index("ix_ev_results_org_provider_email", "organization_id", "provider", "email", "checked_at"),
        # Usage/quota: credits per provider per month.
        Index("ix_ev_results_org_provider_checked", "organization_id", "provider", "checked_at"),
    )
