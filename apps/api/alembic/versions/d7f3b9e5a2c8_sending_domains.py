"""sending_domains: per-domain SPF/DKIM/DMARC/MX check results (M5 monitoring)

Revision ID: d7f3b9e5a2c8
Revises: c5e2a8d4f1b7
Create Date: 2026-12-20 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd7f3b9e5a2c8'
down_revision: Union[str, Sequence[str], None] = 'c5e2a8d4f1b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'sending_domains',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('domain', sa.String(length=255), nullable=False),
        sa.Column('dkim_selectors', postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment="DKIM selectors to look up for this domain; NULL = the platform's default list."),
        sa.Column('status', sa.String(length=10), server_default=sa.text("'unknown'"), nullable=False, comment='pass, warn, fail or unknown (never checked).'),
        sa.Column('checks', postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment='Per record: {spf|dkim|dmarc|mx: {status, detail, value}}.'),
        sa.Column('last_checked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('alerted_status', sa.String(length=10), nullable=True, comment='Status last alerted on; an alert fires only when it changes to fail.'),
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
        sa.UniqueConstraint('organization_id', 'domain', name='uq_sending_domain_org_domain'),
    )
    op.create_index(op.f('ix_sending_domains_organization_id'), 'sending_domains', ['organization_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_sending_domains_organization_id'), table_name='sending_domains')
    op.drop_table('sending_domains')
