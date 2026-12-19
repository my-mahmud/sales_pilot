"""campaign mailbox pool (campaign_mailboxes) and sticky lead mailbox (campaign_leads.assigned_mailbox_id)

Revision ID: c5e2a8d4f1b7
Revises: b4d1f6a8c2e3
Create Date: 2026-12-20 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c5e2a8d4f1b7'
down_revision: Union[str, Sequence[str], None] = 'b4d1f6a8c2e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'campaign_mailboxes',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('campaign_id', sa.UUID(), nullable=False),
        sa.Column('mailbox_id', sa.UUID(), nullable=False, comment="Sender mailbox (Integration, integration_type='smtp')."),
        sa.Column('weight', sa.Integer(), server_default=sa.text('1'), nullable=False, comment='Relative share of new leads this mailbox takes (1-10).'),
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False, comment='Primary key — UUIDv4 generated at application or DB level'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Row creation timestamp (UTC)'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='Last modification timestamp, auto-updated by SQLAlchemy'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Soft-delete timestamp. NULL means the row is active.'),
        sa.Column('created_by', sa.UUID(), nullable=True, comment='User who created this row (nullable for system-generated rows)'),
        sa.Column('updated_by', sa.UUID(), nullable=True, comment='User who last modified this row'),
        sa.ForeignKeyConstraint(['campaign_id'], ['campaigns.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['mailbox_id'], ['integrations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('campaign_id', 'mailbox_id', name='uq_campaign_mailbox'),
    )
    op.create_index(op.f('ix_campaign_mailboxes_campaign_id'), 'campaign_mailboxes', ['campaign_id'], unique=False)
    op.create_index(op.f('ix_campaign_mailboxes_mailbox_id'), 'campaign_mailboxes', ['mailbox_id'], unique=False)
    op.create_index(op.f('ix_campaign_mailboxes_organization_id'), 'campaign_mailboxes', ['organization_id'], unique=False)

    op.add_column('campaign_leads', sa.Column(
        'assigned_mailbox_id', sa.UUID(), nullable=True,
        comment='Mailbox this lead is pinned to. Set when its first email is prepared and never changed, '
        'so every follow-up and reply stays in the same thread and inbox.',
    ))
    op.create_index(op.f('ix_campaign_leads_assigned_mailbox_id'), 'campaign_leads', ['assigned_mailbox_id'], unique=False)
    op.create_foreign_key(
        'fk_campaign_leads_assigned_mailbox_id_integrations', 'campaign_leads', 'integrations',
        ['assigned_mailbox_id'], ['id'], ondelete='SET NULL',
    )

    # ── Backfill ──
    # A lead that already received an email keeps the mailbox it came from:
    # the oldest sent email of each enrollment names it.
    op.execute(
        """
        UPDATE campaign_leads cl
        SET assigned_mailbox_id = first_send.mailbox_id
        FROM (
            SELECT DISTINCT ON (e.campaign_lead_id)
                e.campaign_lead_id,
                (e.personalization_data ->> 'sender_mailbox_id')::uuid AS mailbox_id
            FROM emails e
            WHERE e.campaign_lead_id IS NOT NULL
              AND e.sent_at IS NOT NULL
              AND e.personalization_data ->> 'sender_mailbox_id' IS NOT NULL
            ORDER BY e.campaign_lead_id, e.sent_at ASC
        ) AS first_send
        JOIN integrations i ON i.id = first_send.mailbox_id
        WHERE cl.id = first_send.campaign_lead_id
        """
    )


def downgrade() -> None:
    op.drop_constraint('fk_campaign_leads_assigned_mailbox_id_integrations', 'campaign_leads', type_='foreignkey')
    op.drop_index(op.f('ix_campaign_leads_assigned_mailbox_id'), table_name='campaign_leads')
    op.drop_column('campaign_leads', 'assigned_mailbox_id')
    op.drop_index(op.f('ix_campaign_mailboxes_organization_id'), table_name='campaign_mailboxes')
    op.drop_index(op.f('ix_campaign_mailboxes_mailbox_id'), table_name='campaign_mailboxes')
    op.drop_index(op.f('ix_campaign_mailboxes_campaign_id'), table_name='campaign_mailboxes')
    op.drop_table('campaign_mailboxes')
