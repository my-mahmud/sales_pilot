"""crm email verification: runs, step results, jobs, provider configs, settings, verification permissions

CRM Phase 2 (prompts/phases/phase-02-email-verification.md). Adds the
verification tables, the cached verdict columns on contacts and leads, and the
`verification.run/bulk/manage` permissions for every organization's system roles.

Revision ID: b3e8d5f1a6c4
Revises: a7d3f9b2c5e8
Create Date: 2026-12-17 00:42:22.574951

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b3e8d5f1a6c4"
down_revision: Union[str, Sequence[str], None] = "a7d3f9b2c5e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# docs/crm/permissions.md: bulk and manage are owner/admin only (decision 14).
_GRANTS: dict[str, list[tuple[str, str]]] = {
    "owner": [("verification", "run"), ("verification", "bulk"), ("verification", "manage")],
    "admin": [("verification", "run"), ("verification", "bulk"), ("verification", "manage")],
    "manager": [("verification", "run")],
    "sales": [("verification", "run")],
}


def upgrade() -> None:
    op.create_table('email_verification_jobs',
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('target_type', sa.String(length=10), nullable=False, comment='lead or contact'),
    sa.Column('targets', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('pipeline', postgresql.JSONB(astext_type=sa.Text()), nullable=False, comment='Resolved pipeline snapshot'),
    sa.Column('status', sa.String(length=20), server_default='queued', nullable=False, comment='queued, processing, completed, cancelled, failed'),
    sa.Column('total', sa.Integer(), server_default='0', nullable=False),
    sa.Column('processed', sa.Integer(), server_default='0', nullable=False),
    sa.Column('skipped_no_email', sa.Integer(), server_default='0', nullable=False),
    sa.Column('counts', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False, comment='final status -> number of emails'),
    sa.Column('credits', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False, comment='provider -> credits used'),
    sa.Column('attempt_count', sa.Integer(), server_default='0', nullable=False),
    sa.Column('heartbeat_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('stop_reason', sa.String(length=50), nullable=True),
    sa.Column('error_message', sa.String(length=512), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
    sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
    sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_email_verification_jobs_organization_id'), 'email_verification_jobs', ['organization_id'], unique=False)
    op.create_index('ix_ev_jobs_org_created', 'email_verification_jobs', ['organization_id', 'created_at'], unique=False)
    op.create_index('ix_ev_jobs_status_heartbeat', 'email_verification_jobs', ['status', 'heartbeat_at'], unique=False)
    op.create_table('email_verification_provider_configs',
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('provider', sa.String(length=30), nullable=False),
    sa.Column('enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('api_key_encrypted', sa.Text(), nullable=True, comment='Fernet-encrypted API key (Reacher: shared secret header)'),
    sa.Column('base_url', sa.String(length=512), nullable=True, comment='Reacher server URL'),
    sa.Column('monthly_quota', sa.Integer(), nullable=True, comment='Max credits per calendar month (UTC); NULL = no limit'),
    sa.Column('cost_per_check', sa.Float(), nullable=True, comment='Estimated cost of one credit, for usage reports'),
    sa.Column('last_test_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_test_ok', sa.Boolean(), nullable=True),
    sa.Column('last_test_message', sa.String(length=512), nullable=True),
    sa.Column('last_credits', sa.Integer(), nullable=True, comment='Credits left at the provider, from the last test'),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
    sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
    sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'provider', name='uq_ev_provider_configs_org_provider')
    )
    op.create_index(op.f('ix_email_verification_provider_configs_organization_id'), 'email_verification_provider_configs', ['organization_id'], unique=False)
    op.create_table('email_verification_settings',
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('default_steps', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text('\'["reacher", "zerobounce", "neverbounce", "hunter"]\'::jsonb'), nullable=False, comment='Ordered external providers for the org default pipeline (internal always runs first)'),
    sa.Column('default_stop_rule', sa.String(length=30), server_default='stop_on_definitive', nullable=False, comment='stop_on_definitive, stop_on_fail, run_all'),
    sa.Column('freshness_days', sa.Integer(), server_default='90', nullable=False),
    sa.Column('allow_custom_pipeline', sa.Boolean(), server_default=sa.text('true'), nullable=False, comment='false = users can only run the org default pipeline'),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
    sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
    sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id')
    )
    op.create_table('email_verification_runs',
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('email', sa.String(length=255), nullable=False, comment='Normalized (lower/trim)'),
    sa.Column('contact_id', sa.UUID(), nullable=True),
    sa.Column('lead_id', sa.UUID(), nullable=True),
    sa.Column('job_id', sa.UUID(), nullable=True),
    sa.Column('source', sa.String(length=20), nullable=False, comment='single or bulk'),
    sa.Column('pipeline', postgresql.JSONB(astext_type=sa.Text()), nullable=False, comment='{mode, steps, stop_rule, force} as resolved when requested'),
    sa.Column('status', sa.String(length=20), server_default='queued', nullable=False, comment='queued, running, completed, failed'),
    sa.Column('final_status', sa.String(length=20), nullable=True),
    sa.Column('decided_by', sa.String(length=30), nullable=True),
    sa.Column('conflict', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('credits_total', sa.Integer(), server_default='0', nullable=False),
    sa.Column('attempt_count', sa.Integer(), server_default='0', nullable=False),
    sa.Column('heartbeat_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('error_message', sa.String(length=512), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
    sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
    sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
    sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['job_id'], ['email_verification_jobs.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['lead_id'], ['leads.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_ev_runs_org_contact', 'email_verification_runs', ['organization_id', 'contact_id', 'created_at'], unique=False)
    op.create_index('ix_ev_runs_org_email', 'email_verification_runs', ['organization_id', 'email', 'created_at'], unique=False)
    op.create_index('ix_ev_runs_org_lead', 'email_verification_runs', ['organization_id', 'lead_id', 'created_at'], unique=False)
    op.create_index('ix_ev_runs_status_heartbeat', 'email_verification_runs', ['status', 'heartbeat_at'], unique=False)
    op.create_index('uq_ev_runs_job_email', 'email_verification_runs', ['job_id', 'email'], unique=True, postgresql_where=sa.text('job_id IS NOT NULL'))
    op.create_table('email_verification_results',
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('step_index', sa.Integer(), nullable=False),
    sa.Column('provider', sa.String(length=30), nullable=False),
    sa.Column('outcome', sa.String(length=20), nullable=False, comment='pass, fail, warn, inconclusive, error, skipped'),
    sa.Column('status', sa.String(length=20), nullable=True, comment='Normalized status'),
    sa.Column('provider_status', sa.String(length=100), nullable=True, comment='Raw provider code'),
    sa.Column('sub_status', sa.String(length=100), nullable=True),
    sa.Column('flags', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('raw', postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment='Provider response (12 months)'),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('credits_used', sa.Integer(), server_default='0', nullable=False),
    sa.Column('cached_from_result_id', sa.UUID(), nullable=True),
    sa.Column('skip_reason', sa.String(length=50), nullable=True),
    sa.Column('error_message', sa.String(length=512), nullable=True),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
    sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
    sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
    sa.ForeignKeyConstraint(['cached_from_result_id'], ['email_verification_results.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['run_id'], ['email_verification_runs.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('run_id', 'step_index', name='uq_ev_results_run_step')
    )
    op.create_index('ix_ev_results_org_provider_checked', 'email_verification_results', ['organization_id', 'provider', 'checked_at'], unique=False)
    op.create_index('ix_ev_results_org_provider_email', 'email_verification_results', ['organization_id', 'provider', 'email', 'checked_at'], unique=False)

    for table in ("contacts", "leads"):
        op.add_column(table, sa.Column(
            "email_verification_status", sa.String(length=20), nullable=True,
            comment="valid, invalid, risky, catch_all, unknown, error (NULL = never verified)" if table == "contacts" else None,
        ))
        op.add_column(table, sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True))
        op.add_column(table, sa.Column(
            "email_verified_by", sa.String(length=30), nullable=True,
            comment="Provider whose result set the verdict" if table == "contacts" else None,
        ))
    op.create_index("ix_contacts_org_verification", "contacts", ["organization_id", "email_verification_status"])
    op.create_index("ix_leads_org_verification", "leads", ["organization_id", "email_verification_status"])

    connection = op.get_bind()
    for role_name, grants in _GRANTS.items():
        for resource, action in grants:
            permission_id = _get_or_create_permission(connection, resource, action)
            connection.execute(
                sa.text(
                    """
                    INSERT INTO role_permissions (role_id, permission_id)
                    SELECT r.id, :permission_id
                    FROM roles r
                    WHERE r.name = :role_name AND r.is_system = true
                    AND NOT EXISTS (
                        SELECT 1 FROM role_permissions rp
                        WHERE rp.role_id = r.id AND rp.permission_id = :permission_id
                    )
                    """
                ),
                {"role_name": role_name, "permission_id": permission_id},
            )


def _get_or_create_permission(connection, resource: str, action: str) -> str:
    existing = connection.execute(
        sa.text("SELECT id FROM permissions WHERE resource = :resource AND action = :action"),
        {"resource": resource, "action": action},
    ).scalar()
    if existing is not None:
        return str(existing)
    return str(
        connection.execute(
            sa.text(
                "INSERT INTO permissions (id, resource, action, created_at, updated_at) "
                "VALUES (gen_random_uuid(), :resource, :action, now(), now()) RETURNING id"
            ),
            {"resource": resource, "action": action},
        ).scalar()
    )


def downgrade() -> None:
    op.drop_index("ix_leads_org_verification", table_name="leads")
    op.drop_index("ix_contacts_org_verification", table_name="contacts")
    for table in ("leads", "contacts"):
        op.drop_column(table, "email_verified_by")
        op.drop_column(table, "email_verified_at")
        op.drop_column(table, "email_verification_status")

    op.drop_index("ix_ev_results_org_provider_email", table_name="email_verification_results")
    op.drop_index("ix_ev_results_org_provider_checked", table_name="email_verification_results")
    op.drop_table("email_verification_results")
    op.drop_index("uq_ev_runs_job_email", table_name="email_verification_runs", postgresql_where=sa.text("job_id IS NOT NULL"))
    op.drop_index("ix_ev_runs_status_heartbeat", table_name="email_verification_runs")
    op.drop_index("ix_ev_runs_org_lead", table_name="email_verification_runs")
    op.drop_index("ix_ev_runs_org_email", table_name="email_verification_runs")
    op.drop_index("ix_ev_runs_org_contact", table_name="email_verification_runs")
    op.drop_table("email_verification_runs")
    op.drop_table("email_verification_settings")
    op.drop_index(op.f("ix_email_verification_provider_configs_organization_id"), table_name="email_verification_provider_configs")
    op.drop_table("email_verification_provider_configs")
    op.drop_index("ix_ev_jobs_status_heartbeat", table_name="email_verification_jobs")
    op.drop_index("ix_ev_jobs_org_created", table_name="email_verification_jobs")
    op.drop_index(op.f("ix_email_verification_jobs_organization_id"), table_name="email_verification_jobs")
    op.drop_table("email_verification_jobs")
    # Permission rows stay on downgrade, like every earlier permission migration.
