"""crm relationships, contact timeline, duplicate review and merges

CRM Phase 4 (prompts/phases/phase-04-crm-experience.md):
contact_company_relationships (+ backfill from contacts.company_id),
activities.contact_id / idempotency_key (+ backfill from leads.contact_id),
notes.contact_id, contacts.last_activity_at (+ backfill), duplicate_candidates,
contact_merges, crm_jobs, and indexes for the contact list filters.

Both backfills are idempotent: they only touch rows not yet filled.

Revision ID: d9e3b5a7c1f4
Revises: c7f2a9e4d1b6
Create Date: 2026-12-17
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d9e3b5a7c1f4"
down_revision: Union[str, Sequence[str], None] = "c7f2a9e4d1b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("updated_by", sa.UUID(), nullable=True),
    ]


def _base_constraints() -> list:
    return [
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    ]


_CONTACT_INDEXES = (
    ("ix_contacts_org_last_activity", ["organization_id", "last_activity_at"], None),
    ("ix_contacts_org_created", ["organization_id", "created_at"], None),
    ("ix_contacts_org_lifecycle", ["organization_id", "lifecycle_status"], None),
    ("ix_contacts_org_source", ["organization_id", "source"], None),
    ("ix_contacts_org_country", ["organization_id", "country"], None),
    ("ix_contacts_org_seniority", ["organization_id", "seniority"], None),
    ("ix_contacts_org_owner", ["organization_id", "owner_id"], None),
    ("ix_contacts_org_phone", ["organization_id", "normalized_phone"],
     "normalized_phone IS NOT NULL AND deleted_at IS NULL"),
)


def upgrade() -> None:
    # ── contact_company_relationships ──────────────────────────────────────
    op.create_table(
        "contact_company_relationships",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("contact_id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("relationship_type", sa.String(length=30), server_default="employee", nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("is_primary", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        *_base_constraints(),
    )
    op.create_index(
        "uq_ccr_one_open_primary", "contact_company_relationships", ["contact_id"], unique=True,
        postgresql_where=sa.text("is_primary AND ended_at IS NULL AND deleted_at IS NULL"),
    )
    op.create_index(
        "uq_ccr_open_pair", "contact_company_relationships", ["contact_id", "company_id"], unique=True,
        postgresql_where=sa.text("ended_at IS NULL AND deleted_at IS NULL"),
    )
    op.create_index("ix_ccr_org_company", "contact_company_relationships", ["organization_id", "company_id"])
    op.create_index("ix_ccr_org_contact", "contact_company_relationships", ["organization_id", "contact_id"])

    # ── duplicate_candidates ───────────────────────────────────────────────
    op.create_table(
        "duplicate_candidates",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("entity_type", sa.String(length=20), server_default="contact", nullable=False),
        sa.Column("record_a_id", sa.UUID(), nullable=False),
        sa.Column("record_b_id", sa.UUID(), nullable=False),
        sa.Column("signal", sa.String(length=30), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="open", nullable=False),
        sa.Column("resolved_by", sa.UUID(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resolved_by"], ["users.id"], ondelete="SET NULL"),
        *_base_constraints(),
    )
    op.create_index(
        "uq_duplicate_candidates_pair", "duplicate_candidates",
        ["organization_id", "entity_type", "record_a_id", "record_b_id"], unique=True,
    )
    op.create_index("ix_duplicate_candidates_org_status", "duplicate_candidates", ["organization_id", "status", "score"])
    op.create_index("ix_duplicate_candidates_b", "duplicate_candidates", ["record_b_id"])

    # ── contact_merges ─────────────────────────────────────────────────────
    op.create_table(
        "contact_merges",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("survivor_id", sa.UUID(), nullable=False),
        sa.Column("merged_id", sa.UUID(), nullable=False),
        sa.Column("duplicate_candidate_id", sa.UUID(), nullable=True),
        sa.Column("merged_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("survivor_before", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("field_choices", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("moved_counts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("moved_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("merged_by", sa.UUID(), nullable=True),
        sa.Column("merged_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("reverted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reverted_by", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["merged_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reverted_by"], ["users.id"], ondelete="SET NULL"),
        *_base_constraints(),
    )
    op.create_index("ix_contact_merges_org_survivor", "contact_merges", ["organization_id", "survivor_id"])
    op.create_index("ix_contact_merges_org_merged", "contact_merges", ["organization_id", "merged_id"])
    op.create_index("ix_contact_merges_org_created", "contact_merges", ["organization_id", "created_at"])

    # ── crm_jobs ───────────────────────────────────────────────────────────
    op.create_table(
        "crm_jobs",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("job_type", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="queued", nullable=False),
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("total", sa.Integer(), server_default="0", nullable=False),
        sa.Column("processed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("requested_by", sa.UUID(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=100), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"], ondelete="SET NULL"),
        *_base_constraints(),
    )
    op.create_index("ix_crm_jobs_org_created", "crm_jobs", ["organization_id", "created_at"])
    op.create_index(
        "ix_crm_jobs_active", "crm_jobs", ["status", "heartbeat_at"],
        postgresql_where=sa.text("status IN ('queued', 'processing')"),
    )
    op.create_index(
        "uq_crm_jobs_org_idempotency", "crm_jobs", ["organization_id", "idempotency_key"], unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    # ── activities / notes / contacts columns ──────────────────────────────
    op.add_column("activities", sa.Column("contact_id", sa.UUID(), nullable=True))
    op.add_column("activities", sa.Column("idempotency_key", sa.String(length=200), nullable=True))
    op.create_foreign_key(
        "fk_activities_contact_id", "activities", "contacts", ["contact_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index(
        "ix_activities_org_contact_occurred", "activities",
        ["organization_id", "contact_id", sa.text("occurred_at DESC")],
    )
    op.create_index(
        "ix_activities_org_company_occurred", "activities",
        ["organization_id", "company_id", sa.text("occurred_at DESC")],
    )
    op.create_index(
        "uq_activities_org_idempotency", "activities", ["organization_id", "idempotency_key"], unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.add_column("notes", sa.Column("contact_id", sa.UUID(), nullable=True))
    op.create_foreign_key("fk_notes_contact_id", "notes", "contacts", ["contact_id"], ["id"], ondelete="CASCADE")
    op.create_index("ix_notes_contact_id", "notes", ["contact_id"])

    op.add_column("contacts", sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True))
    for name, columns, where in _CONTACT_INDEXES:
        op.create_index(name, "contacts", columns, postgresql_where=sa.text(where) if where else None)
    op.create_index(
        "ix_contacts_org_lower_name", "contacts",
        ["organization_id", sa.text("lower(first_name)"), sa.text("lower(last_name)")],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # ── backfills (idempotent) ─────────────────────────────────────────────
    # B2a: one primary, current relationship per contact that has a company.
    op.execute(
        """
        INSERT INTO contact_company_relationships
            (organization_id, contact_id, company_id, relationship_type, title, is_primary, started_at)
        SELECT c.organization_id, c.id, c.company_id, 'employee', c.job_title, true, c.created_at
        FROM contacts c
        JOIN companies co ON co.id = c.company_id AND co.organization_id = c.organization_id
        WHERE c.company_id IS NOT NULL
          AND c.deleted_at IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM contact_company_relationships r
              WHERE r.contact_id = c.id AND r.ended_at IS NULL AND r.deleted_at IS NULL
          )
        """
    )
    # B2b: activities written for a lead reach the lead's contact.
    op.execute(
        """
        UPDATE activities a
        SET contact_id = l.contact_id
        FROM leads l
        WHERE a.lead_id = l.id
          AND a.contact_id IS NULL
          AND l.contact_id IS NOT NULL
          AND l.organization_id = a.organization_id
        """
    )
    # B2c: newest activity per contact.
    op.execute(
        """
        UPDATE contacts c
        SET last_activity_at = x.last_at
        FROM (
            SELECT contact_id, max(occurred_at) AS last_at
            FROM activities
            WHERE contact_id IS NOT NULL
            GROUP BY contact_id
        ) x
        WHERE x.contact_id = c.id
          AND (c.last_activity_at IS NULL OR c.last_activity_at < x.last_at)
        """
    )


def downgrade() -> None:
    op.drop_index("ix_contacts_org_lower_name", table_name="contacts")
    for name, _columns, _where in reversed(_CONTACT_INDEXES):
        op.drop_index(name, table_name="contacts")
    op.drop_column("contacts", "last_activity_at")

    op.drop_index("ix_notes_contact_id", table_name="notes")
    op.drop_constraint("fk_notes_contact_id", "notes", type_="foreignkey")
    op.drop_column("notes", "contact_id")

    op.drop_index("uq_activities_org_idempotency", table_name="activities")
    op.drop_index("ix_activities_org_company_occurred", table_name="activities")
    op.drop_index("ix_activities_org_contact_occurred", table_name="activities")
    op.drop_constraint("fk_activities_contact_id", "activities", type_="foreignkey")
    op.drop_column("activities", "idempotency_key")
    op.drop_column("activities", "contact_id")

    op.drop_table("crm_jobs")
    op.drop_table("contact_merges")
    op.drop_table("duplicate_candidates")
    op.drop_table("contact_company_relationships")
