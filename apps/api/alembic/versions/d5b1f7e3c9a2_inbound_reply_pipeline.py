"""inbound reply pipeline: autonomous reply automation flag + threading indexes

Revision ID: d5b1f7e3c9a2
Revises: c8b4e7d1a903
Create Date: 2026-08-09 12:00:00.000000

Supports the inbound-reply work:

* `campaigns.autonomous_replies` — opt-in, per campaign, to letting an
  interested reply trigger a real outbound meeting proposal with no human
  approval. Defaults FALSE so existing campaigns keep their current
  (attended) behaviour after this migration runs.
* Indexes for the three lookups the inbound path performs on every single
  received message. Each was a sequential scan before, on tables that grow
  with every email ever sent.

No enum types change: `emails.current_status` and `email_events.event_type`
are plain VARCHAR columns, so the new `replied` value needs no DDL.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd5b1f7e3c9a2'
down_revision: Union[str, Sequence[str], None] = 'c8b4e7d1a903'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "campaigns",
        sa.Column(
            "autonomous_replies",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
            comment=(
                "When true, an inbound reply the AI classifies as interested/meeting_requested "
                "triggers the full automation with no human approval: real Google Calendar "
                "availability is fetched, an AI meeting-proposal reply is written and sent. "
                "Defaults to FALSE — unattended outbound mail is opt-in per campaign, never the "
                "default. With it off the same reply still produces the proposal as a DRAFT for "
                "a human to approve."
            ),
        ),
    )

    # `EmailSendingService._resolve_thread_headers` reads every prior
    # Message-ID in a conversation, ordered by creation, on every send.
    op.create_index(
        "ix_emails_conversation_created",
        "emails",
        ["conversation_id", "created_at"],
        postgresql_where=sa.text("conversation_id IS NOT NULL"),
    )

    # `EmailRepository.find_correspondence` is the address-based fallback for
    # attributing a reply, and matches on lower(to_email)/lower(from_email).
    # Without a matching expression index this scans the whole emails table
    # once per inbound message.
    op.execute(
        "CREATE INDEX ix_emails_correspondence "
        "ON emails (lower(to_email), lower(from_email), created_at DESC)"
    )

    # Timeline reads and reply-automation lookups both walk from an Email to
    # the Messages replying to it.
    op.create_index(
        "ix_messages_in_reply_to_email",
        "messages",
        ["in_reply_to_email_id"],
        postgresql_where=sa.text("in_reply_to_email_id IS NOT NULL"),
    )

    # The inbound poller sweeps every tenant's mailboxes each minute looking
    # only for rows with inbound polling switched on — a small partial index
    # keeps that tick off a full scan of `integrations`.
    op.execute(
        "CREATE INDEX ix_integrations_inbound_enabled "
        "ON integrations (integration_type) "
        "WHERE (config ->> 'inbound_enabled') = 'true' AND deleted_at IS NULL"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_integrations_inbound_enabled")
    op.drop_index("ix_messages_in_reply_to_email", table_name="messages")
    op.execute("DROP INDEX IF EXISTS ix_emails_correspondence")
    op.drop_index("ix_emails_conversation_created", table_name="emails")
    op.drop_column("campaigns", "autonomous_replies")
