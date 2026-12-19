"""inbound message kinds: bounce / auto-reply / unsubscribe / unmatched, folder, mailbox

Revision ID: a3c9e5f7b1d2
Revises: f2b7c4d9e1a3
Create Date: 2026-12-20 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a3c9e5f7b1d2'
down_revision: Union[str, Sequence[str], None] = 'f2b7c4d9e1a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('messages', sa.Column(
        'kind', sa.String(length=20), server_default='reply', nullable=False,
        comment='reply, auto_reply, bounce, unsubscribe, unmatched',
    ))
    op.add_column('messages', sa.Column(
        'folder', sa.String(length=20), server_default='inbox', nullable=False,
        comment='Mailbox folder it was found in: inbox or spam',
    ))
    op.add_column('messages', sa.Column(
        'mailbox_id', postgresql.UUID(as_uuid=True), nullable=True,
        comment='Sender mailbox (Integration) this message was received in',
    ))
    op.add_column('messages', sa.Column(
        'bounce_type', sa.String(length=10), nullable=True, comment='hard, soft or block — bounces only',
    ))
    op.add_column('messages', sa.Column(
        'bounce_status_code', sa.String(length=16), nullable=True,
        comment='RFC 3463 enhanced status code, e.g. 5.1.1',
    ))
    op.add_column('messages', sa.Column(
        'bounce_recipient', sa.String(length=255), nullable=True, comment='The address that failed, from the DSN',
    ))
    op.create_foreign_key(
        'fk_messages_mailbox_id_integrations', 'messages', 'integrations', ['mailbox_id'], ['id'],
        ondelete='SET NULL',
    )
    op.create_index('ix_messages_org_kind', 'messages', ['organization_id', 'kind'], unique=False)
    op.create_index(
        'ix_messages_mailbox_received', 'messages', ['mailbox_id', 'received_at'], unique=False,
        postgresql_where=sa.text('mailbox_id IS NOT NULL'),
    )

    # Backfill from what ingest already recorded before kinds existed:
    # out-of-office labels, the unmatched-sender marker, and unsubscribe
    # classifications.
    op.execute(
        "UPDATE messages SET kind = 'auto_reply' WHERE reply_classification = 'out_of_office'"
    )
    op.execute(
        "UPDATE messages SET kind = 'unmatched' "
        "WHERE ai_suggested_action LIKE 'Unmatched sender%'"
    )
    op.execute(
        "UPDATE messages SET kind = 'unsubscribe' WHERE reply_classification = 'unsubscribe_request'"
    )


def downgrade() -> None:
    op.drop_index('ix_messages_mailbox_received', table_name='messages')
    op.drop_index('ix_messages_org_kind', table_name='messages')
    op.drop_constraint('fk_messages_mailbox_id_integrations', 'messages', type_='foreignkey')
    op.drop_column('messages', 'bounce_recipient')
    op.drop_column('messages', 'bounce_status_code')
    op.drop_column('messages', 'bounce_type')
    op.drop_column('messages', 'mailbox_id')
    op.drop_column('messages', 'folder')
    op.drop_column('messages', 'kind')
