"""unified inbox: conversation status / needs_reply / mailbox / campaign, email source

Revision ID: b4d1f6a8c2e3
Revises: a3c9e5f7b1d2
Create Date: 2026-12-20 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b4d1f6a8c2e3'
down_revision: Union[str, Sequence[str], None] = 'a3c9e5f7b1d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('conversations', sa.Column(
        'status', sa.String(length=20), server_default='open', nullable=False, comment='open, done or snoozed',
    ))
    op.add_column('conversations', sa.Column('snoozed_until', sa.DateTime(timezone=True), nullable=True))
    op.add_column('conversations', sa.Column(
        'needs_reply', sa.Boolean(), server_default=sa.text('false'), nullable=False,
        comment='A prospect message is waiting for an answer',
    ))
    op.add_column('conversations', sa.Column('last_inbound_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('conversations', sa.Column(
        'mailbox_id', postgresql.UUID(as_uuid=True), nullable=True,
        comment='Sender mailbox this thread runs through (replies go out from it)',
    ))
    op.add_column('conversations', sa.Column(
        'campaign_id', postgresql.UUID(as_uuid=True), nullable=True,
        comment='Campaign that started this thread, for inbox filtering',
    ))
    op.create_foreign_key(
        'fk_conversations_mailbox_id_integrations', 'conversations', 'integrations', ['mailbox_id'], ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_conversations_campaign_id_campaigns', 'conversations', 'campaigns', ['campaign_id'], ['id'],
        ondelete='SET NULL',
    )
    op.create_index(
        'ix_conversations_org_needs_reply', 'conversations', ['organization_id', 'last_inbound_at'],
        unique=False, postgresql_where=sa.text('needs_reply'),
    )
    op.create_index('ix_conversations_org_mailbox', 'conversations', ['organization_id', 'mailbox_id'], unique=False)
    op.create_index('ix_conversations_org_campaign', 'conversations', ['organization_id', 'campaign_id'], unique=False)

    op.add_column('emails', sa.Column(
        'source', sa.String(length=20), nullable=True,
        comment='manual_reply, external; NULL = campaign/manual by campaign_lead_id',
    ))

    # ── Backfill ──
    # Newest prospect message per thread.
    op.execute("""
        UPDATE conversations c SET last_inbound_at = m.latest
        FROM (
            SELECT conversation_id, max(received_at) AS latest FROM messages
            WHERE kind IN ('reply', 'unsubscribe', 'unmatched')
            GROUP BY conversation_id
        ) m
        WHERE m.conversation_id = c.id
    """)
    # Waiting for an answer: a reply/unmatched message newer than our last send.
    op.execute("""
        UPDATE conversations c SET needs_reply = true
        WHERE EXISTS (
            SELECT 1 FROM messages m
            WHERE m.conversation_id = c.id AND m.kind IN ('reply', 'unmatched')
              AND m.received_at > COALESCE(
                  (SELECT max(e.sent_at) FROM emails e WHERE e.conversation_id = c.id AND e.sent_at IS NOT NULL),
                  'epoch'::timestamptz)
        )
    """)
    # Mailbox: from the inbound side first, then from what we sent.
    op.execute("""
        UPDATE conversations c SET mailbox_id = sub.mailbox_id
        FROM (
            SELECT DISTINCT ON (conversation_id) conversation_id, mailbox_id FROM messages
            WHERE mailbox_id IS NOT NULL ORDER BY conversation_id, received_at DESC
        ) sub
        WHERE sub.conversation_id = c.id AND c.mailbox_id IS NULL
    """)
    op.execute("""
        UPDATE conversations c SET mailbox_id = (sub.mailbox)::uuid
        FROM (
            SELECT DISTINCT ON (e.conversation_id) e.conversation_id,
                   e.personalization_data ->> 'sender_mailbox_id' AS mailbox
            FROM emails e
            WHERE e.conversation_id IS NOT NULL
              AND e.personalization_data ->> 'sender_mailbox_id' IS NOT NULL
            ORDER BY e.conversation_id, e.created_at DESC
        ) sub
        WHERE sub.conversation_id = c.id AND c.mailbox_id IS NULL
          AND EXISTS (SELECT 1 FROM integrations i WHERE i.id = (sub.mailbox)::uuid)
    """)
    op.execute("""
        UPDATE conversations c SET campaign_id = sub.campaign_id
        FROM (
            SELECT DISTINCT ON (e.conversation_id) e.conversation_id, cl.campaign_id
            FROM emails e JOIN campaign_leads cl ON cl.id = e.campaign_lead_id
            WHERE e.conversation_id IS NOT NULL
            ORDER BY e.conversation_id, e.created_at ASC
        ) sub
        WHERE sub.conversation_id = c.id
    """)


def downgrade() -> None:
    op.drop_column('emails', 'source')
    op.drop_index('ix_conversations_org_campaign', table_name='conversations')
    op.drop_index('ix_conversations_org_mailbox', table_name='conversations')
    op.drop_index('ix_conversations_org_needs_reply', table_name='conversations')
    op.drop_constraint('fk_conversations_campaign_id_campaigns', 'conversations', type_='foreignkey')
    op.drop_constraint('fk_conversations_mailbox_id_integrations', 'conversations', type_='foreignkey')
    op.drop_column('conversations', 'campaign_id')
    op.drop_column('conversations', 'mailbox_id')
    op.drop_column('conversations', 'last_inbound_at')
    op.drop_column('conversations', 'needs_reply')
    op.drop_column('conversations', 'snoozed_until')
    op.drop_column('conversations', 'status')
