"""schema comments and defaults match the models

Revision ID: f2b7c4d9e1a3
Revises: e1a4c7b9d2f6
Create Date: 2026-12-17 14:51:03.018465

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f2b7c4d9e1a3'
down_revision: Union[str, Sequence[str], None] = 'e1a4c7b9d2f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Comment-only: column comments the models declare but earlier migrations
    # never set (so `alembic check` reports no drift). No data or type changes.
    op.alter_column('activities', 'idempotency_key',
               existing_type=sa.VARCHAR(length=200),
               comment='Same key in one org = same event; the second insert is dropped (ACT-07)',
               existing_nullable=True)
    op.alter_column('ai_outputs', 'content_json',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment="Object for single-result outputs (research, analysis); array for multi-variant outputs (email generation's 2-3 subject/body variants).",
               existing_nullable=True)
    op.alter_column('companies', 'employee_count',
               existing_type=sa.INTEGER(),
               comment='Self-reported/researched real-world headcount — distinct from contact_count (CRM records on file)',
               existing_nullable=True)
    op.alter_column('contact_company_relationships', 'relationship_type',
               existing_type=sa.VARCHAR(length=30),
               comment='employee, former_employee, contractor, advisor, board_member, partner, other',
               existing_nullable=False,
               existing_server_default=sa.text("'employee'::character varying"))
    op.alter_column('contact_company_relationships', 'title',
               existing_type=sa.VARCHAR(length=255),
               comment='Job title at this company',
               existing_nullable=True)
    op.alter_column('contact_company_relationships', 'ended_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='NULL = current relationship',
               existing_nullable=True)
    op.alter_column('contact_company_relationships', 'id',
               existing_type=sa.UUID(),
               comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('contact_company_relationships', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_company_relationships', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_company_relationships', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('contact_company_relationships', 'created_by',
               existing_type=sa.UUID(),
               comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('contact_company_relationships', 'updated_by',
               existing_type=sa.UUID(),
               comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('contact_lists', 'id',
               existing_type=sa.UUID(),
               comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('contact_lists', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_lists', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_lists', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('contact_lists', 'created_by',
               existing_type=sa.UUID(),
               comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('contact_lists', 'updated_by',
               existing_type=sa.UUID(),
               comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('contact_merges', 'merged_snapshot',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment='Every column of the merged-away contact, as it was',
               existing_nullable=False)
    op.alter_column('contact_merges', 'survivor_before',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment='Survivor fields the merge changed, with their old values',
               existing_nullable=False)
    op.alter_column('contact_merges', 'moved_ids',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment='table -> ids moved to the survivor (used to undo)',
               existing_nullable=False)
    op.alter_column('contact_merges', 'id',
               existing_type=sa.UUID(),
               comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('contact_merges', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_merges', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_merges', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('contact_merges', 'created_by',
               existing_type=sa.UUID(),
               comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('contact_merges', 'updated_by',
               existing_type=sa.UUID(),
               comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('contacts', 'email_normalized',
               existing_type=sa.VARCHAR(length=255),
               comment='lower(trim(email)) — the duplicate-match key (see services/crm/normalization.py)',
               existing_nullable=True)
    op.alter_column('contacts', 'status',
               existing_type=sa.VARCHAR(length=20),
               comment='Simple active/inactive flag for the Company > Employees display; full contact lifecycle management belongs to the future Contacts module',
               existing_nullable=False)
    op.alter_column('contacts', 'lifecycle_status',
               existing_type=sa.VARCHAR(length=20),
               comment='new, active, qualified, disqualified, customer, archived',
               existing_nullable=False,
               existing_server_default=sa.text("'new'::character varying"))
    op.alter_column('contacts', 'source',
               existing_type=sa.VARCHAR(length=50),
               comment='manual, csv_import, google_sheet, api, lead_backfill',
               existing_nullable=True)
    op.alter_column('contacts', 'source_ref',
               existing_type=sa.VARCHAR(length=255),
               comment='Id in the source, e.g. lead source id or lead id',
               existing_nullable=True)
    op.alter_column('crm_jobs', 'job_type',
               existing_type=sa.VARCHAR(length=40),
               comment='duplicate_scan, list_add_segment',
               existing_nullable=False)
    op.alter_column('crm_jobs', 'status',
               existing_type=sa.VARCHAR(length=20),
               comment='queued, processing, completed, failed',
               existing_nullable=False,
               existing_server_default=sa.text("'queued'::character varying"))
    op.alter_column('crm_jobs', 'id',
               existing_type=sa.UUID(),
               comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('crm_jobs', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('crm_jobs', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('crm_jobs', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('crm_jobs', 'created_by',
               existing_type=sa.UUID(),
               comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('crm_jobs', 'updated_by',
               existing_type=sa.UUID(),
               comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('duplicate_candidates', 'signal',
               existing_type=sa.VARCHAR(length=30),
               comment='phone, name_company, name_email_domain',
               existing_nullable=False)
    op.alter_column('duplicate_candidates', 'status',
               existing_type=sa.VARCHAR(length=20),
               comment='open, merged, dismissed',
               existing_nullable=False,
               existing_server_default=sa.text("'open'::character varying"))
    op.alter_column('duplicate_candidates', 'id',
               existing_type=sa.UUID(),
               comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('duplicate_candidates', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('duplicate_candidates', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('duplicate_candidates', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('duplicate_candidates', 'created_by',
               existing_type=sa.UUID(),
               comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('duplicate_candidates', 'updated_by',
               existing_type=sa.UUID(),
               comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('emails', 'email_template_id',
               existing_type=sa.UUID(),
               comment='Set when this Email was created from (or saved as) an EmailTemplate — drives EmailTemplate.total_sent/total_opened/total_replied analytics.',
               existing_nullable=True)
    op.alter_column('import_jobs', 'job_type',
               existing_type=sa.VARCHAR(length=30),
               comment='csv_import, google_sheet_sync',
               existing_nullable=False)
    op.alter_column('import_jobs', 'trigger',
               existing_type=sa.VARCHAR(length=20),
               comment='manual, schedule, run_now',
               existing_nullable=False,
               existing_server_default=sa.text("'manual'::character varying"))
    op.alter_column('import_jobs', 'status',
               existing_type=sa.VARCHAR(length=20),
               comment='queued, processing, completed, failed',
               existing_nullable=False,
               existing_server_default=sa.text("'queued'::character varying"))
    op.alter_column('import_jobs', 'id',
               existing_type=sa.UUID(),
               comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('import_jobs', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('import_jobs', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('import_jobs', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('import_jobs', 'created_by',
               existing_type=sa.UUID(),
               comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('import_jobs', 'updated_by',
               existing_type=sa.UUID(),
               comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('import_rows', 'outcome',
               existing_type=sa.VARCHAR(length=20),
               comment='created, skipped_duplicate, failed',
               existing_nullable=False)
    op.alter_column('import_rows', 'id',
               existing_type=sa.UUID(),
               comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('import_rows', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('import_rows', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('import_rows', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('import_rows', 'created_by',
               existing_type=sa.UUID(),
               comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('import_rows', 'updated_by',
               existing_type=sa.UUID(),
               comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('lead_sources', 'source_type',
               existing_type=sa.VARCHAR(length=30),
               comment='google_sheet',
               existing_nullable=False,
               existing_server_default=sa.text("'google_sheet'::character varying"))
    op.alter_column('lead_sources', 'column_mapping',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment='sheet header -> lead field; empty means auto-detect each run',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::jsonb"))
    op.alter_column('lead_sources', 'schedule_time',
               existing_type=sa.VARCHAR(length=5),
               comment='HH:MM, local to `timezone`',
               existing_nullable=False,
               existing_server_default=sa.text("'09:00'::character varying"))
    op.alter_column('lead_sources', 'id',
               existing_type=sa.UUID(),
               comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('lead_sources', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('lead_sources', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('lead_sources', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('lead_sources', 'created_by',
               existing_type=sa.UUID(),
               comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('lead_sources', 'updated_by',
               existing_type=sa.UUID(),
               comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('leads', 'address',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment='Structured street address: {line1, line2, postal_code}. City/state/country are separate columns.',
               existing_nullable=True)
    op.alter_column('leads', 'company_size',
               existing_type=sa.VARCHAR(length=20),
               comment='Denormalized from Company.size_range; free-standing when no linked Company',
               existing_nullable=True)
    op.alter_column('leads', 'revenue',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               comment='Denormalized from Company.annual_revenue',
               existing_nullable=True)
    op.alter_column('leads', 'employee_count',
               existing_type=sa.INTEGER(),
               comment='Denormalized from Company.employee_count',
               existing_nullable=True)
    op.alter_column('organizations', 'email',
               existing_type=sa.VARCHAR(length=255),
               comment="Public/contact email, distinct from any user's login email",
               existing_nullable=True)
    op.alter_column('organizations', 'company_size',
               existing_type=sa.VARCHAR(length=20),
               comment="Bucketed headcount, e.g. '1-10', '11-50', '51-200'",
               existing_nullable=True)
    op.alter_column('organizations', 'currency',
               existing_type=sa.VARCHAR(length=3),
               comment='ISO 4217 code',
               existing_nullable=False)
    op.alter_column('organizations', 'brand_color',
               existing_type=sa.VARCHAR(length=7),
               comment='Hex color, e.g. #16A34A',
               existing_nullable=True)
    op.alter_column('organizations', 'address',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment='Structured mailing address: {line1, line2, city, state, postal_code}. Country uses the existing `country` column, not duplicated here.',
               existing_nullable=True)
    op.alter_column('segments', 'id',
               existing_type=sa.UUID(),
               comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('segments', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('segments', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('segments', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('segments', 'created_by',
               existing_type=sa.UUID(),
               comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('segments', 'updated_by',
               existing_type=sa.UUID(),
               comment='User who last modified this row',
               existing_nullable=True)


def downgrade() -> None:
    """Downgrade schema."""
    # Comment-only: column comments the models declare but earlier migrations
    # never set (so `alembic check` reports no drift). No data or type changes.
    op.alter_column('segments', 'updated_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('segments', 'created_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('segments', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('segments', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('segments', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('segments', 'id',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('organizations', 'address',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment=None,
               existing_comment='Structured mailing address: {line1, line2, city, state, postal_code}. Country uses the existing `country` column, not duplicated here.',
               existing_nullable=True)
    op.alter_column('organizations', 'brand_color',
               existing_type=sa.VARCHAR(length=7),
               comment=None,
               existing_comment='Hex color, e.g. #16A34A',
               existing_nullable=True)
    op.alter_column('organizations', 'currency',
               existing_type=sa.VARCHAR(length=3),
               comment=None,
               existing_comment='ISO 4217 code',
               existing_nullable=False)
    op.alter_column('organizations', 'company_size',
               existing_type=sa.VARCHAR(length=20),
               comment=None,
               existing_comment="Bucketed headcount, e.g. '1-10', '11-50', '51-200'",
               existing_nullable=True)
    op.alter_column('organizations', 'email',
               existing_type=sa.VARCHAR(length=255),
               comment=None,
               existing_comment="Public/contact email, distinct from any user's login email",
               existing_nullable=True)
    op.alter_column('leads', 'employee_count',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Denormalized from Company.employee_count',
               existing_nullable=True)
    op.alter_column('leads', 'revenue',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               comment=None,
               existing_comment='Denormalized from Company.annual_revenue',
               existing_nullable=True)
    op.alter_column('leads', 'company_size',
               existing_type=sa.VARCHAR(length=20),
               comment=None,
               existing_comment='Denormalized from Company.size_range; free-standing when no linked Company',
               existing_nullable=True)
    op.alter_column('leads', 'address',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment=None,
               existing_comment='Structured street address: {line1, line2, postal_code}. City/state/country are separate columns.',
               existing_nullable=True)
    op.alter_column('lead_sources', 'updated_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('lead_sources', 'created_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('lead_sources', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('lead_sources', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('lead_sources', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('lead_sources', 'id',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('lead_sources', 'schedule_time',
               existing_type=sa.VARCHAR(length=5),
               comment=None,
               existing_comment='HH:MM, local to `timezone`',
               existing_nullable=False,
               existing_server_default=sa.text("'09:00'::character varying"))
    op.alter_column('lead_sources', 'column_mapping',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment=None,
               existing_comment='sheet header -> lead field; empty means auto-detect each run',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::jsonb"))
    op.alter_column('lead_sources', 'source_type',
               existing_type=sa.VARCHAR(length=30),
               comment=None,
               existing_comment='google_sheet',
               existing_nullable=False,
               existing_server_default=sa.text("'google_sheet'::character varying"))
    op.alter_column('import_rows', 'updated_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('import_rows', 'created_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('import_rows', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('import_rows', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('import_rows', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('import_rows', 'id',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('import_rows', 'outcome',
               existing_type=sa.VARCHAR(length=20),
               comment=None,
               existing_comment='created, skipped_duplicate, failed',
               existing_nullable=False)
    op.alter_column('import_jobs', 'updated_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('import_jobs', 'created_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('import_jobs', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('import_jobs', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('import_jobs', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('import_jobs', 'id',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('import_jobs', 'status',
               existing_type=sa.VARCHAR(length=20),
               comment=None,
               existing_comment='queued, processing, completed, failed',
               existing_nullable=False,
               existing_server_default=sa.text("'queued'::character varying"))
    op.alter_column('import_jobs', 'trigger',
               existing_type=sa.VARCHAR(length=20),
               comment=None,
               existing_comment='manual, schedule, run_now',
               existing_nullable=False,
               existing_server_default=sa.text("'manual'::character varying"))
    op.alter_column('import_jobs', 'job_type',
               existing_type=sa.VARCHAR(length=30),
               comment=None,
               existing_comment='csv_import, google_sheet_sync',
               existing_nullable=False)
    op.alter_column('emails', 'email_template_id',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='Set when this Email was created from (or saved as) an EmailTemplate — drives EmailTemplate.total_sent/total_opened/total_replied analytics.',
               existing_nullable=True)
    op.alter_column('duplicate_candidates', 'updated_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('duplicate_candidates', 'created_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('duplicate_candidates', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('duplicate_candidates', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('duplicate_candidates', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('duplicate_candidates', 'id',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('duplicate_candidates', 'status',
               existing_type=sa.VARCHAR(length=20),
               comment=None,
               existing_comment='open, merged, dismissed',
               existing_nullable=False,
               existing_server_default=sa.text("'open'::character varying"))
    op.alter_column('duplicate_candidates', 'signal',
               existing_type=sa.VARCHAR(length=30),
               comment=None,
               existing_comment='phone, name_company, name_email_domain',
               existing_nullable=False)
    op.alter_column('crm_jobs', 'updated_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('crm_jobs', 'created_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('crm_jobs', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('crm_jobs', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('crm_jobs', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('crm_jobs', 'id',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('crm_jobs', 'status',
               existing_type=sa.VARCHAR(length=20),
               comment=None,
               existing_comment='queued, processing, completed, failed',
               existing_nullable=False,
               existing_server_default=sa.text("'queued'::character varying"))
    op.alter_column('crm_jobs', 'job_type',
               existing_type=sa.VARCHAR(length=40),
               comment=None,
               existing_comment='duplicate_scan, list_add_segment',
               existing_nullable=False)
    op.alter_column('contacts', 'source_ref',
               existing_type=sa.VARCHAR(length=255),
               comment=None,
               existing_comment='Id in the source, e.g. lead source id or lead id',
               existing_nullable=True)
    op.alter_column('contacts', 'source',
               existing_type=sa.VARCHAR(length=50),
               comment=None,
               existing_comment='manual, csv_import, google_sheet, api, lead_backfill',
               existing_nullable=True)
    op.alter_column('contacts', 'lifecycle_status',
               existing_type=sa.VARCHAR(length=20),
               comment=None,
               existing_comment='new, active, qualified, disqualified, customer, archived',
               existing_nullable=False,
               existing_server_default=sa.text("'new'::character varying"))
    op.alter_column('contacts', 'status',
               existing_type=sa.VARCHAR(length=20),
               comment=None,
               existing_comment='Simple active/inactive flag for the Company > Employees display; full contact lifecycle management belongs to the future Contacts module',
               existing_nullable=False)
    op.alter_column('contacts', 'email_normalized',
               existing_type=sa.VARCHAR(length=255),
               comment=None,
               existing_comment='lower(trim(email)) — the duplicate-match key (see services/crm/normalization.py)',
               existing_nullable=True)
    op.alter_column('contact_merges', 'updated_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('contact_merges', 'created_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('contact_merges', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('contact_merges', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_merges', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_merges', 'id',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('contact_merges', 'moved_ids',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment=None,
               existing_comment='table -> ids moved to the survivor (used to undo)',
               existing_nullable=False)
    op.alter_column('contact_merges', 'survivor_before',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment=None,
               existing_comment='Survivor fields the merge changed, with their old values',
               existing_nullable=False)
    op.alter_column('contact_merges', 'merged_snapshot',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment=None,
               existing_comment='Every column of the merged-away contact, as it was',
               existing_nullable=False)
    op.alter_column('contact_lists', 'updated_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('contact_lists', 'created_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('contact_lists', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('contact_lists', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_lists', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_lists', 'id',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('contact_company_relationships', 'updated_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who last modified this row',
               existing_nullable=True)
    op.alter_column('contact_company_relationships', 'created_by',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='User who created this row (nullable for system-generated rows)',
               existing_nullable=True)
    op.alter_column('contact_company_relationships', 'deleted_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Soft-delete timestamp. NULL means the row is active.',
               existing_nullable=True)
    op.alter_column('contact_company_relationships', 'updated_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Last modification timestamp, auto-updated by SQLAlchemy',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_company_relationships', 'created_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Row creation timestamp (UTC)',
               existing_nullable=False,
               existing_server_default=sa.text('now()'))
    op.alter_column('contact_company_relationships', 'id',
               existing_type=sa.UUID(),
               comment=None,
               existing_comment='Primary key — UUIDv4 generated at application or DB level',
               existing_nullable=False,
               existing_server_default=sa.text('gen_random_uuid()'))
    op.alter_column('contact_company_relationships', 'ended_at',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='NULL = current relationship',
               existing_nullable=True)
    op.alter_column('contact_company_relationships', 'title',
               existing_type=sa.VARCHAR(length=255),
               comment=None,
               existing_comment='Job title at this company',
               existing_nullable=True)
    op.alter_column('contact_company_relationships', 'relationship_type',
               existing_type=sa.VARCHAR(length=30),
               comment=None,
               existing_comment='employee, former_employee, contractor, advisor, board_member, partner, other',
               existing_nullable=False,
               existing_server_default=sa.text("'employee'::character varying"))
    op.alter_column('companies', 'employee_count',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Self-reported/researched real-world headcount — distinct from contact_count (CRM records on file)',
               existing_nullable=True)
    op.alter_column('ai_outputs', 'content_json',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment=None,
               existing_comment="Object for single-result outputs (research, analysis); array for multi-variant outputs (email generation's 2-3 subject/body variants).",
               existing_nullable=True)
    op.alter_column('activities', 'idempotency_key',
               existing_type=sa.VARCHAR(length=200),
               comment=None,
               existing_comment='Same key in one org = same event; the second insert is dropped (ACT-07)',
               existing_nullable=True)
