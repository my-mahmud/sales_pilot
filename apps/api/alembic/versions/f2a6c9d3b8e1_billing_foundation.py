"""billing foundation: payment_methods, billing_events, plan_features + seed data + billing.read permission

Revision ID: f2a6c9d3b8e1
Revises: b1d5e8f3a7c2
Create Date: 2026-08-03 09:00:00.000000

"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'f2a6c9d3b8e1'
down_revision: Union[str, Sequence[str], None] = 'b1d5e8f3a7c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# ─── Seed data (Billing Foundation §STEP 2) ─────────────────────────────────
# price_annual = price_monthly * 10 (2 months free). stripe_price_id_* are
# left NULL — populated once real Stripe Price objects exist.
_PLANS = [
    {"name": "Free", "slug": "free", "price_monthly": 0, "sort_order": 0},
    {"name": "Pro", "slug": "pro", "price_monthly": 19, "sort_order": 1},
    {"name": "Team", "slug": "team", "price_monthly": 49, "sort_order": 2},
    {"name": "Business", "slug": "business", "price_monthly": 99, "sort_order": 3},
]

# feature_key -> (free, pro, team, business). Each cell is one of:
#   int                    -> limit_value=int, is_unlimited=False, is_enabled=True
#   "unlimited"            -> is_unlimited=True, limit_value=None, is_enabled=True
#   "enabled" / "disabled" -> is_enabled=True/False, limit_value=None, is_unlimited=False
_PLAN_FEATURES: dict[str, tuple] = {
    "workspaces": (1, 1, 1, 1),
    "users": (1, 1, 10, "unlimited"),
    "mailboxes": (1, 3, 3, "unlimited"),
    "leads": (100, "unlimited", "unlimited", "unlimited"),
    "campaigns": (1, "unlimited", "unlimited", "unlimited"),
    "ai_emails_per_day": (5, "unlimited", "unlimited", "unlimited"),
    "ai_research": ("disabled", "enabled", "enabled", "enabled"),
    "ai_personalization": ("disabled", "enabled", "enabled", "enabled"),
    "ai_followups": ("disabled", "enabled", "enabled", "enabled"),
    "calendar_integration": ("disabled", "enabled", "enabled", "enabled"),
    "shared_inbox": ("disabled", "disabled", "enabled", "enabled"),
    "api_access": ("disabled", "disabled", "enabled", "enabled"),
    "webhooks": ("disabled", "disabled", "enabled", "enabled"),
    "white_label": ("disabled", "disabled", "disabled", "enabled"),
    "audit_logs": ("disabled", "disabled", "disabled", "enabled"),
    "sso": ("disabled", "disabled", "disabled", "enabled"),
    "priority_support": ("disabled", "enabled", "enabled", "enabled"),
}

_PLAN_SLUGS_IN_ORDER = ["free", "pro", "team", "business"]

# Existing organizations' system roles were seeded before "billing.read"
# existed — mirrors the backfill pattern from
# b7f3e91a2c4d/c4a8e2f19b3d/d3f8a2c91e5b/e7c2a4f6b8d1/b1d5e8f3a7c2. New
# organizations pick this up automatically via
# OrganizationService.seed_system_roles + DEFAULT_ROLE_PERMISSIONS.
_BILLING_READ_GRANT_ROLES = ["owner", "admin", "manager"]


def upgrade() -> None:
    """Upgrade schema."""
    # ── payment_methods ─────────────────────────────────────────────────────
    op.create_table('payment_methods',
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('stripe_payment_method_id', sa.String(length=255), nullable=False),
    sa.Column('type', sa.String(length=20), nullable=False, comment="'card'"),
    sa.Column('brand', sa.String(length=30), nullable=True),
    sa.Column('last4', sa.String(length=4), nullable=True),
    sa.Column('exp_month', sa.Integer(), nullable=True),
    sa.Column('exp_year', sa.Integer(), nullable=True),
    sa.Column('is_default', sa.Boolean(), nullable=False),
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
    sa.UniqueConstraint('stripe_payment_method_id')
    )
    op.create_index(op.f('ix_payment_methods_organization_id'), 'payment_methods', ['organization_id'], unique=False)

    # ── billing_events ──────────────────────────────────────────────────────
    op.create_table('billing_events',
    sa.Column('provider', sa.String(length=20), nullable=False, comment="'stripe'"),
    sa.Column('provider_event_id', sa.String(length=255), nullable=False),
    sa.Column('event_type', sa.String(length=100), nullable=False, comment="e.g. 'invoice.payment_failed'"),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False, comment='Raw event body, for replay/debugging'),
    sa.Column('status', sa.String(length=20), nullable=False, comment="'pending' | 'processed' | 'failed'"),
    sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
    sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
    sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('provider', 'provider_event_id', name='uq_billing_event_provider_event_id')
    )
    op.create_index(op.f('ix_billing_events_event_type'), 'billing_events', ['event_type'], unique=False)
    op.create_index(op.f('ix_billing_events_status'), 'billing_events', ['status'], unique=False)
    op.create_index('ix_billing_events_status_created', 'billing_events', ['status', 'created_at'], unique=False)

    # ── plan_features ────────────────────────────────────────────────────────
    op.create_table('plan_features',
    sa.Column('plan_id', sa.UUID(), nullable=False),
    sa.Column('feature_key', sa.String(length=100), nullable=False),
    sa.Column('limit_value', sa.Integer(), nullable=True),
    sa.Column('is_unlimited', sa.Boolean(), nullable=False),
    sa.Column('is_enabled', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
    sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
    sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['plan_id'], ['plans.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('plan_id', 'feature_key', name='uq_plan_feature_plan_key')
    )
    op.create_index(op.f('ix_plan_features_plan_id'), 'plan_features', ['plan_id'], unique=False)
    op.create_index(op.f('ix_plan_features_feature_key'), 'plan_features', ['feature_key'], unique=False)

    # ── invoices.line_items ─────────────────────────────────────────────────
    op.add_column(
        'invoices',
        sa.Column(
            'line_items', postgresql.JSONB(astext_type=sa.Text()), nullable=True,
            comment="Stripe's line-item array verbatim, e.g. invoice.lines.data — a receipt, not a queryable entity.",
        ),
    )

    # ── plans.features -> plan_features (single source of truth) ───────────
    op.drop_column('plans', 'features')

    # ── Seed: plans + plan_features ─────────────────────────────────────────
    connection = op.get_bind()
    plan_ids = _seed_plans(connection)
    _seed_plan_features(connection, plan_ids)

    # ── Permission backfill: billing.read ───────────────────────────────────
    _grant_billing_read(connection)


def _grant_billing_read(connection) -> None:
    permission_id = _get_or_create_permission(connection, "billing", "read")
    for role_name in _BILLING_READ_GRANT_ROLES:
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


def _seed_plans(connection) -> dict[str, str]:
    """Idempotent: ON CONFLICT (slug) DO NOTHING, then re-select so re-running
    (e.g. `alembic upgrade head` twice) never duplicates rows or errors."""
    for plan in _PLANS:
        connection.execute(
            sa.text(
                """
                INSERT INTO plans (
                    id, name, slug, price_monthly, price_annual, currency,
                    is_active, sort_order, created_at, updated_at
                )
                VALUES (
                    :id, :name, :slug, :price_monthly, :price_annual, 'USD',
                    true, :sort_order, now(), now()
                )
                ON CONFLICT (slug) DO NOTHING
                """
            ),
            {
                "id": str(uuid.uuid4()),
                "name": plan["name"],
                "slug": plan["slug"],
                "price_monthly": plan["price_monthly"],
                "price_annual": plan["price_monthly"] * 10,
                "sort_order": plan["sort_order"],
            },
        )

    rows = connection.execute(
        sa.text("SELECT id, slug FROM plans WHERE slug = ANY(:slugs)"),
        {"slugs": _PLAN_SLUGS_IN_ORDER},
    ).all()
    return {row.slug: str(row.id) for row in rows}


def _seed_plan_features(connection, plan_ids: dict[str, str]) -> None:
    for feature_key, values_by_plan in _PLAN_FEATURES.items():
        for slug, value in zip(_PLAN_SLUGS_IN_ORDER, values_by_plan):
            limit_value, is_unlimited, is_enabled = _decode_feature_value(value)
            connection.execute(
                sa.text(
                    """
                    INSERT INTO plan_features (
                        id, plan_id, feature_key, limit_value, is_unlimited, is_enabled,
                        created_at, updated_at
                    )
                    VALUES (
                        :id, :plan_id, :feature_key, :limit_value, :is_unlimited, :is_enabled,
                        now(), now()
                    )
                    ON CONFLICT (plan_id, feature_key) DO NOTHING
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "plan_id": plan_ids[slug],
                    "feature_key": feature_key,
                    "limit_value": limit_value,
                    "is_unlimited": is_unlimited,
                    "is_enabled": is_enabled,
                },
            )


def _decode_feature_value(value) -> tuple[int | None, bool, bool]:
    if value == "unlimited":
        return None, True, True
    if value == "enabled":
        return None, False, True
    if value == "disabled":
        return None, False, False
    return int(value), False, True


def _get_or_create_permission(connection, resource: str, action: str) -> str:
    existing = connection.execute(
        sa.text("SELECT id FROM permissions WHERE resource = :resource AND action = :action"),
        {"resource": resource, "action": action},
    ).scalar()
    if existing is not None:
        return str(existing)
    created = connection.execute(
        sa.text(
            "INSERT INTO permissions (id, resource, action, created_at, updated_at) "
            "VALUES (gen_random_uuid(), :resource, :action, now(), now()) "
            "RETURNING id"
        ),
        {"resource": resource, "action": action},
    ).scalar()
    return str(created)


def downgrade() -> None:
    """Downgrade schema."""
    # Permission/role_permission rows and Plan/PlanFeature seed rows
    # intentionally left in place on downgrade — see d3f8a2c91e5b for the
    # same rationale (irreversible data seeds, not schema).
    op.add_column(
        'plans',
        sa.Column(
            'features', postgresql.JSONB(astext_type=sa.Text()), nullable=True,
            comment="Feature flags and limits: {'leads_limit': 10000, 'ai_jobs_limit': 500}",
        ),
    )
    op.drop_column('invoices', 'line_items')

    op.drop_index(op.f('ix_plan_features_feature_key'), table_name='plan_features')
    op.drop_index(op.f('ix_plan_features_plan_id'), table_name='plan_features')
    op.drop_table('plan_features')

    op.drop_index('ix_billing_events_status_created', table_name='billing_events')
    op.drop_index(op.f('ix_billing_events_status'), table_name='billing_events')
    op.drop_index(op.f('ix_billing_events_event_type'), table_name='billing_events')
    op.drop_table('billing_events')

    op.drop_index(op.f('ix_payment_methods_organization_id'), table_name='payment_methods')
    op.drop_table('payment_methods')
