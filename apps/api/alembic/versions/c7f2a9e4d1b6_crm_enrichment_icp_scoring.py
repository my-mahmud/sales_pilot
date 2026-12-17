"""crm enrichment, multiple ICP profiles and hybrid ICP scoring

CRM Phase 3 (prompts/phases/phase-03-enrichment-icp.md): icp_settings,
icp_profiles, icp_scores, icp_decisions (AI answer cache + cost log),
enrichment_jobs/items, enrichment_results (field provenance),
research_sources, field_conflicts; seniority/department/primary ICP score/
enrichment state on leads and contacts; enrichment state on companies; and
`enrichment.run/bulk`, `icp.read/manage` permissions for system roles.

Revision ID: c7f2a9e4d1b6
Revises: b3e8d5f1a6c4
Create Date: 2026-12-17
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c7f2a9e4d1b6"
down_revision: Union[str, Sequence[str], None] = "b3e8d5f1a6c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_GRANTS: dict[str, list[tuple[str, str]]] = {
    "owner": [("enrichment", "run"), ("enrichment", "bulk"), ("icp", "read"), ("icp", "manage")],
    "admin": [("enrichment", "run"), ("enrichment", "bulk"), ("icp", "read"), ("icp", "manage")],
    "manager": [("enrichment", "run"), ("enrichment", "bulk"), ("icp", "read")],
    "sales": [("enrichment", "run"), ("icp", "read")],
}

_TABLES = (
    "research_sources", "icp_scores", "icp_decisions", "enrichment_job_items", "icp_settings", "icp_profiles",
    "field_conflicts", "enrichment_results", "enrichment_jobs",
)


def upgrade() -> None:
    op.create_table('enrichment_jobs',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('mode', sa.String(length=20), nullable=False, comment='enrich (then score), score'),
        sa.Column('source', sa.String(length=20), server_default='manual', nullable=False, comment='manual, profile_rescore, auto, retry'),
        sa.Column('target_type', sa.String(length=20), nullable=False, comment='lead, contact'),
        sa.Column('profile_ids', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('options', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False, comment='{force_research, include_ai}'),
        sa.Column('status', sa.String(length=20), server_default='queued', nullable=False, comment='queued, processing, completed, partial, failed, cancelled'),
        sa.Column('total', sa.Integer(), server_default='0', nullable=False),
        sa.Column('processed', sa.Integer(), server_default='0', nullable=False),
        sa.Column('counts', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('cost_usd', sa.Float(), server_default='0', nullable=False),
        sa.Column('requested_by', sa.UUID(), nullable=True),
        sa.Column('retry_of_job_id', sa.UUID(), nullable=True),
        sa.Column('attempt_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('heartbeat_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('error_message', sa.String(length=500), nullable=True),
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
        sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
        sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['requested_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
        )
    op.create_index(op.f('ix_enrichment_jobs_organization_id'), 'enrichment_jobs', ['organization_id'], unique=False)
    op.create_table('enrichment_results',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('record_type', sa.String(length=20), nullable=False, comment='lead, contact, company'),
        sa.Column('record_id', sa.UUID(), nullable=False),
        sa.Column('field', sa.String(length=60), nullable=False),
        sa.Column('value', postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment='{"v": <value>}'),
        sa.Column('source_type', sa.String(length=20), nullable=False, comment='manual_verified, provider, rule, ai_inferred'),
        sa.Column('provider', sa.String(length=60), nullable=True),
        sa.Column('source_url', sa.String(length=1024), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('retrieved_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('job_id', sa.UUID(), nullable=True),
        sa.Column('is_current', sa.Boolean(), server_default=sa.text('false'), nullable=False),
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
    op.create_index('ix_enrichment_results_org', 'enrichment_results', ['organization_id'], unique=False)
    op.create_index('ix_enrichment_results_record', 'enrichment_results', ['record_type', 'record_id', 'field'], unique=False)
    op.create_table('field_conflicts',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('record_type', sa.String(length=20), nullable=False),
        sa.Column('record_id', sa.UUID(), nullable=False),
        sa.Column('field', sa.String(length=60), nullable=False),
        sa.Column('current_value', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('current_source', sa.String(length=20), nullable=False),
        sa.Column('incoming_value', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('incoming_source', sa.String(length=20), nullable=False),
        sa.Column('incoming_provider', sa.String(length=60), nullable=True),
        sa.Column('status', sa.String(length=20), server_default='open', nullable=False, comment='open, accepted, rejected'),
        sa.Column('job_id', sa.UUID(), nullable=True),
        sa.Column('resolved_by', sa.UUID(), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
        sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
        sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['resolved_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
        )
    op.create_index('ix_field_conflicts_org_status', 'field_conflicts', ['organization_id', 'status'], unique=False)
    op.create_index('ix_field_conflicts_record', 'field_conflicts', ['record_type', 'record_id'], unique=False)
    op.create_table('icp_profiles',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('ideal_text', sa.Text(), nullable=True, comment='Free-text ideal customer; context for AI-question criteria'),
        sa.Column('criteria', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False, comment='[{id, type, label, weight, must_have, rule}]'),
        sa.Column('bands', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text('\'{"A": 80, "B": 60, "C": 40}\'::jsonb'), nullable=False),
        sa.Column('is_default', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='active', nullable=False, comment='active, archived'),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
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
    op.create_index(op.f('ix_icp_profiles_organization_id'), 'icp_profiles', ['organization_id'], unique=False)
    op.create_index('uq_icp_profiles_org_default', 'icp_profiles', ['organization_id'], unique=True, postgresql_where=sa.text("is_default AND status = 'active'"))
    op.create_table('icp_settings',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('auto_score_new', sa.Boolean(), server_default=sa.text('true'), nullable=False, comment='Score new leads/contacts against the default ICP automatically'),
        sa.Column('ai_on_new', sa.Boolean(), server_default=sa.text('false'), nullable=False, comment='Also ask AI-question criteria when auto-scoring new records (costs credits)'),
        sa.Column('model_order', sa.String(length=20), server_default='jev_then_llm', nullable=False, comment='jev_then_llm, llm_only, jev_only'),
        sa.Column('monthly_budget_usd', sa.Float(), nullable=True),
        sa.Column('jev_api_key_encrypted', sa.Text(), nullable=True),
        sa.Column('jev_base_url', sa.String(length=255), nullable=True),
        sa.Column('jev_model', sa.String(length=60), server_default='jev-latest', nullable=False),
        sa.Column('jev_last_test_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('jev_last_test_ok', sa.Boolean(), nullable=True),
        sa.Column('jev_last_test_error', sa.String(length=500), nullable=True),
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
    op.create_table('enrichment_job_items',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('job_id', sa.UUID(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('record_id', sa.UUID(), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False, comment='pending, completed, partial, failed, skipped'),
        sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('error_message', sa.String(length=500), nullable=True),
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
        sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
        sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['job_id'], ['enrichment_jobs.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('job_id', 'record_id', name='uq_enrichment_job_items_job_record')
        )
    op.create_index('ix_enrichment_job_items_job_position', 'enrichment_job_items', ['job_id', 'position'], unique=False)
    op.create_table('icp_decisions',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('cache_key', sa.String(length=64), nullable=False),
        sa.Column('purpose', sa.String(length=20), nullable=False, comment='criterion, title'),
        sa.Column('profile_id', sa.UUID(), nullable=True),
        sa.Column('criterion_id', sa.String(length=40), nullable=True),
        sa.Column('record_type', sa.String(length=20), nullable=True),
        sa.Column('record_id', sa.UUID(), nullable=True),
        sa.Column('model', sa.String(length=80), nullable=False, comment='jev:<version> or llm:<provider>/<model>'),
        sa.Column('answer', sa.String(length=40), nullable=True),
        sa.Column('probabilities', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('latency_ms', sa.Integer(), nullable=True),
        sa.Column('input_tokens', sa.Integer(), server_default='0', nullable=False),
        sa.Column('output_tokens', sa.Integer(), server_default='0', nullable=False),
        sa.Column('cost_usd', sa.Float(), server_default='0', nullable=False),
        sa.Column('error', sa.String(length=500), nullable=True),
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
        sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
        sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['profile_id'], ['icp_profiles.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
        )
    op.create_index('ix_icp_decisions_org_cache', 'icp_decisions', ['organization_id', 'cache_key'], unique=False)
    op.create_index('ix_icp_decisions_org_created', 'icp_decisions', ['organization_id', 'created_at'], unique=False)
    op.create_table('icp_scores',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('record_type', sa.String(length=20), nullable=False, comment='lead, contact'),
        sa.Column('record_id', sa.UUID(), nullable=False),
        sa.Column('profile_id', sa.UUID(), nullable=False),
        sa.Column('profile_version', sa.Integer(), nullable=False),
        sa.Column('score', sa.Float(), nullable=True),
        sa.Column('band', sa.String(length=2), nullable=True),
        sa.Column('coverage', sa.Float(), server_default='0', nullable=False),
        sa.Column('disqualified', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False, comment='scored, partial, insufficient_data, error'),
        sa.Column('breakdown', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('models_used', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('cost_usd', sa.Float(), server_default='0', nullable=False),
        sa.Column('scored_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
        sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
        sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['profile_id'], ['icp_profiles.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('record_type', 'record_id', 'profile_id', name='uq_icp_scores_record_profile')
        )
    op.create_index('ix_icp_scores_org_profile_score', 'icp_scores', ['organization_id', 'profile_id', 'score'], unique=False)
    op.create_table('research_sources',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('url', sa.String(length=1024), nullable=False),
        sa.Column('kind', sa.String(length=30), nullable=False, comment='website, llm_knowledge'),
        sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_for', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('ai_job_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
        sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
        sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
        )
    op.create_index(op.f('ix_research_sources_company_id'), 'research_sources', ['company_id'], unique=False)
    op.add_column('companies', sa.Column('enrichment_status', sa.String(length=20), nullable=True))
    op.add_column('companies', sa.Column('enriched_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('contacts', sa.Column('seniority', sa.String(length=20), nullable=True, comment='Derived from job title: owner, c_level, vp, head, director, manager, senior, entry, intern'))
    op.add_column('contacts', sa.Column('icp_score', sa.Float(), nullable=True, comment='Primary ICP score 0-100 (default ICP, else best)'))
    op.add_column('contacts', sa.Column('icp_band', sa.String(length=2), nullable=True))
    op.add_column('contacts', sa.Column('icp_profile_id', sa.UUID(), nullable=True))
    op.add_column('contacts', sa.Column('enrichment_status', sa.String(length=20), nullable=True, comment='pending, queued, processing, completed, partial, failed'))
    op.add_column('contacts', sa.Column('enriched_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index('ix_contacts_org_icp_score', 'contacts', ['organization_id', 'icp_score'], unique=False)
    op.add_column('leads', sa.Column('seniority', sa.String(length=20), nullable=True, comment='Derived from job title: owner, c_level, vp, head, director, manager, senior, entry, intern'))
    op.add_column('leads', sa.Column('department', sa.String(length=100), nullable=True))
    op.add_column('leads', sa.Column('icp_score', sa.Float(), nullable=True, comment='Primary ICP score 0-100 (default ICP, else best)'))
    op.add_column('leads', sa.Column('icp_band', sa.String(length=2), nullable=True))
    op.add_column('leads', sa.Column('icp_profile_id', sa.UUID(), nullable=True))
    op.add_column('leads', sa.Column('enrichment_status', sa.String(length=20), nullable=True, comment='pending, queued, processing, completed, partial, failed'))
    op.add_column('leads', sa.Column('enriched_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index('ix_leads_org_icp_score', 'leads', ['organization_id', 'icp_score'], unique=False)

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
    op.drop_index("ix_leads_org_icp_score", table_name="leads")
    op.drop_index("ix_contacts_org_icp_score", table_name="contacts")
    for column in ("seniority", "department", "icp_score", "icp_band", "icp_profile_id", "enrichment_status", "enriched_at"):
        op.drop_column("leads", column)
    for column in ("seniority", "icp_score", "icp_band", "icp_profile_id", "enrichment_status", "enriched_at"):
        op.drop_column("contacts", column)
    for column in ("enrichment_status", "enriched_at"):
        op.drop_column("companies", column)
    for table in _TABLES:
        op.drop_table(table)
    # Permission rows stay on downgrade, like every earlier permission migration.
