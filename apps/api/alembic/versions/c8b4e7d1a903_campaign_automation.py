"""campaign automation: exact-start scheduling, sub-hour step delays, per-campaign
mailbox + retry policy, and the campaign_step_runs job-state table

Revision ID: c8b4e7d1a903
Revises: f2a6c9d3b8e1
Create Date: 2026-08-08 10:00:00.000000

All added columns are NOT NULL with a server_default so the migration is safe
on a table with existing rows; the defaults reproduce today's behaviour exactly
(send window respected, no sub-hour delays, 3 retries) so already-running
campaigns are unaffected.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c8b4e7d1a903'
down_revision: Union[str, Sequence[str], None] = 'f2a6c9d3b8e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ─── campaigns: scheduling, mailbox routing, retry policy ────────────────
    op.add_column(
        "campaigns",
        sa.Column(
            "respect_send_window", sa.Boolean(), nullable=False, server_default=sa.true(),
            comment=(
                "False for a precisely-timed autonomous campaign: send_days/send_start_hour/"
                "send_end_hour are ignored so a step scheduled at 22:41:07 fires at 22:41:07 "
                "instead of being rolled forward to the next business-hours slot."
            ),
        ),
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "scheduled_start_at", sa.DateTime(timezone=True), nullable=True,
            comment=(
                "Exact campaign start instant (second precision), stored UTC. Supplied by the "
                "user as a wall-clock date/time in `timezone` and converted at the API boundary. "
                "Activation primes every enrolled lead's first step to fire at this instant."
            ),
        ),
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "sender_mailbox_id", postgresql.UUID(as_uuid=True), nullable=True,
            comment=(
                "Sender mailbox (Integration, integration_type='smtp') every email in this "
                "campaign is sent through. NULL falls back to the organization's default mailbox."
            ),
        ),
    )
    op.create_foreign_key(
        "fk_campaigns_sender_mailbox_id", "campaigns", "integrations",
        ["sender_mailbox_id"], ["id"], ondelete="SET NULL",
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "max_retries", sa.Integer(), nullable=False, server_default="3",
            comment=(
                "Retry policy: how many times a failed AI generation / send attempt for a single "
                "step is retried before the step is abandoned and the sequence moves on."
            ),
        ),
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "retry_delay_seconds", sa.Integer(), nullable=False, server_default="300",
            comment="Base backoff between retries of a failed step (exponential per attempt).",
        ),
    )

    # ─── sequence_steps: sub-hour configurable interval ──────────────────────
    op.add_column(
        "sequence_steps",
        sa.Column(
            "delay_minutes", sa.Integer(), nullable=False, server_default="0",
            comment=(
                "Minutes component of this step's configurable interval, added to "
                "delay_days/delay_hours/delay_seconds."
            ),
        ),
    )
    op.add_column(
        "sequence_steps",
        sa.Column(
            "delay_seconds", sa.Integer(), nullable=False, server_default="0",
            comment=(
                "Seconds component of this step's configurable interval — makes minute-scale "
                "autonomous sequences (e.g. 'step 2 fires 2m30s after step 1') expressible."
            ),
        ),
    )

    # ─── campaign_leads: monitoring fields ───────────────────────────────────
    op.add_column(
        "campaign_leads",
        sa.Column(
            "last_processed_at", sa.DateTime(timezone=True), nullable=True,
            comment=(
                "When the scheduler last picked this enrollment up — powers the campaign "
                "monitor's 'is anything actually happening' read without joining step runs."
            ),
        ),
    )
    op.add_column(
        "campaign_leads",
        sa.Column(
            "last_error", sa.Text(), nullable=True,
            comment="Most recent failure reason for this enrollment (cleared on the next success).",
        ),
    )

    # ─── campaign_step_runs: persistent per-step job state ───────────────────
    op.create_table(
        "campaign_step_runs",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()"),
            comment="Primary key — UUIDv4 generated at application or DB level",
        ),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campaign_lead_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sequence_step_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("step_type", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="scheduled"),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True, comment="Actual processing start time"),
        sa.Column(
            "generated_at", sa.DateTime(timezone=True), nullable=True,
            comment="When AI generation produced sendable content",
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ai_job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "ai_status", sa.String(length=20), nullable=True,
            comment="Mirror of the AIJob status at the time this step ran",
        ),
        sa.Column("email_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("sender_mailbox_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        # The BaseModel audit columns, comments included, so autogenerate sees
        # no drift between this table and the model.
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"),
            comment="Row creation timestamp (UTC)",
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"),
            comment="Last modification timestamp, auto-updated by SQLAlchemy",
        ),
        sa.Column(
            "deleted_at", sa.DateTime(timezone=True), nullable=True,
            comment="Soft-delete timestamp. NULL means the row is active.",
        ),
        sa.Column(
            "created_by", postgresql.UUID(as_uuid=True), nullable=True,
            comment="User who created this row (nullable for system-generated rows)",
        ),
        sa.Column(
            "updated_by", postgresql.UUID(as_uuid=True), nullable=True,
            comment="User who last modified this row",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["campaign_lead_id"], ["campaign_leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sequence_step_id"], ["sequence_steps.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ai_job_id"], ["ai_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["email_id"], ["emails.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sender_mailbox_id"], ["integrations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        # The exactly-once guarantee: a lead can never receive the same
        # sequence step twice, however the step was dispatched.
        sa.UniqueConstraint("campaign_lead_id", "sequence_step_id", name="uq_campaign_step_run"),
    )
    op.create_index("ix_campaign_step_runs_organization_id", "campaign_step_runs", ["organization_id"])
    op.create_index("ix_campaign_step_runs_campaign_id", "campaign_step_runs", ["campaign_id"])
    op.create_index("ix_campaign_step_runs_campaign_lead_id", "campaign_step_runs", ["campaign_lead_id"])
    op.create_index("ix_campaign_step_runs_lead_id", "campaign_step_runs", ["lead_id"])
    op.create_index("ix_campaign_step_runs_sequence_step_id", "campaign_step_runs", ["sequence_step_id"])
    op.create_index("ix_campaign_step_runs_status", "campaign_step_runs", ["status"])
    op.create_index("ix_campaign_step_runs_campaign_status", "campaign_step_runs", ["campaign_id", "status"])
    op.create_index("ix_campaign_step_runs_org_created", "campaign_step_runs", ["organization_id", "created_at"])

    # Mailbox-scoped daily-activity counting reads
    # `emails.personalization_data->>'sender_mailbox_id'`; without this index
    # every mailbox activity card is a full scan of the org's emails.
    op.create_index(
        "ix_emails_sender_mailbox",
        "emails",
        [sa.text("(personalization_data ->> 'sender_mailbox_id')")],
        postgresql_where=sa.text("personalization_data IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_emails_sender_mailbox", table_name="emails")

    op.drop_index("ix_campaign_step_runs_org_created", table_name="campaign_step_runs")
    op.drop_index("ix_campaign_step_runs_campaign_status", table_name="campaign_step_runs")
    op.drop_index("ix_campaign_step_runs_status", table_name="campaign_step_runs")
    op.drop_index("ix_campaign_step_runs_sequence_step_id", table_name="campaign_step_runs")
    op.drop_index("ix_campaign_step_runs_lead_id", table_name="campaign_step_runs")
    op.drop_index("ix_campaign_step_runs_campaign_lead_id", table_name="campaign_step_runs")
    op.drop_index("ix_campaign_step_runs_campaign_id", table_name="campaign_step_runs")
    op.drop_index("ix_campaign_step_runs_organization_id", table_name="campaign_step_runs")
    op.drop_table("campaign_step_runs")

    op.drop_column("campaign_leads", "last_error")
    op.drop_column("campaign_leads", "last_processed_at")

    op.drop_column("sequence_steps", "delay_seconds")
    op.drop_column("sequence_steps", "delay_minutes")

    op.drop_column("campaigns", "retry_delay_seconds")
    op.drop_column("campaigns", "max_retries")
    op.drop_constraint("fk_campaigns_sender_mailbox_id", "campaigns", type_="foreignkey")
    op.drop_column("campaigns", "sender_mailbox_id")
    op.drop_column("campaigns", "scheduled_start_at")
    op.drop_column("campaigns", "respect_send_window")
