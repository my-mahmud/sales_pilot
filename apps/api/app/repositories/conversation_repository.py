import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.communication.models import Conversation


class ConversationRepository:
    """Email threads (Communication domain). `touch()` is the single place
    `message_count`/`last_message_at` are bumped — both the Email Sending
    module (an outgoing Email) and the Inbox module (an incoming Message)
    call it, instead of each incrementing the counters inline."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, conversation_id: uuid.UUID, organization_id: uuid.UUID) -> Conversation | None:
        return await self.db.scalar(
            select(Conversation)
            .options(
                selectinload(Conversation.lead),
                selectinload(Conversation.messages),
                selectinload(Conversation.emails),
            )
            .where(Conversation.id == conversation_id, Conversation.organization_id == organization_id)
        )

    async def get_open_for_lead(self, lead_id: uuid.UUID, organization_id: uuid.UUID) -> Conversation | None:
        return await self.db.scalar(
            select(Conversation).where(
                Conversation.organization_id == organization_id,
                Conversation.lead_id == lead_id,
                Conversation.is_active.is_(True),
            )
        )

    async def list_for_lead(self, lead_id: uuid.UUID, organization_id: uuid.UUID) -> list[Conversation]:
        result = await self.db.scalars(
            select(Conversation)
            .options(
                selectinload(Conversation.lead),
                selectinload(Conversation.messages),
                selectinload(Conversation.emails),
            )
            .where(Conversation.organization_id == organization_id, Conversation.lead_id == lead_id)
            .order_by(Conversation.last_message_at.desc().nullslast())
        )
        return list(result)

    async def create(self, *, organization_id: uuid.UUID, lead_id: uuid.UUID, **fields: Any) -> Conversation:
        conversation = Conversation(organization_id=organization_id, lead_id=lead_id, **fields)
        self.db.add(conversation)
        await self.db.flush()
        return conversation

    async def touch(self, conversation: Conversation) -> Conversation:
        """Bumps `last_message_at`/`message_count` — called once per new
        Email or Message attached to this conversation, from either
        direction, so the two counters never drift from the messages that
        actually exist."""
        conversation.last_message_at = datetime.now(timezone.utc)
        conversation.message_count += 1
        await self.db.flush()
        return conversation

    async def list_inbox(
        self,
        organization_id: uuid.UUID,
        *,
        tab: str | None = None,
        classifications: list[str] | None = None,
        unread_only: bool = False,
        owner_id: uuid.UUID | None = None,
        mailbox_id: uuid.UUID | None = None,
        campaign_id: uuid.UUID | None = None,
        exclude_classifications: list[str] | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[Conversation], int]:
        """The unified inbox list query.

        `tab` picks the bucket (see `INBOX_TABS`); without one this is the
        original behaviour, kept for existing callers. Classification and
        unread filters operate against each conversation's MOST RECENT
        inbound Message — an older message's classification doesn't keep a
        thread pinned to a stale filter bucket."""
        base = self._inbox_base(
            organization_id, tab=tab, classifications=classifications, unread_only=unread_only,
            owner_id=owner_id, mailbox_id=mailbox_id, campaign_id=campaign_id,
            exclude_classifications=exclude_classifications, search=search,
        )
        total = await self.db.scalar(select(func.count()).select_from(base.subquery())) or 0
        order = (
            Conversation.last_inbound_at.desc().nullslast()
            if tab in ("needs_reply", "unmatched", "spam")
            else Conversation.last_message_at.desc().nullslast()
        )
        result = await self.db.scalars(
            base.options(
                selectinload(Conversation.lead),
                selectinload(Conversation.messages),
                selectinload(Conversation.emails),
            )
            .order_by(order)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result), total

    async def count_tabs(
        self, organization_id: uuid.UUID, *, mailbox_id: uuid.UUID | None = None,
        campaign_id: uuid.UUID | None = None, owner_id: uuid.UUID | None = None,
    ) -> dict[str, int]:
        counts: dict[str, int] = {}
        for tab in INBOX_TABS:
            base = self._inbox_base(
                organization_id, tab=tab, mailbox_id=mailbox_id, campaign_id=campaign_id, owner_id=owner_id
            )
            counts[tab] = await self.db.scalar(select(func.count()).select_from(base.subquery())) or 0
        unread = self._inbox_base(
            organization_id, tab="all", unread_only=True, mailbox_id=mailbox_id,
            campaign_id=campaign_id, owner_id=owner_id,
        )
        counts["unread"] = await self.db.scalar(select(func.count()).select_from(unread.subquery())) or 0
        return counts

    async def count_needs_reply_by_mailbox(self, organization_id: uuid.UUID) -> dict[str | None, int]:
        rows = await self.db.execute(
            select(Conversation.mailbox_id, func.count())
            .where(Conversation.organization_id == organization_id, *self._tab_conditions("needs_reply"))
            .group_by(Conversation.mailbox_id)
        )
        return {str(mailbox) if mailbox else None: count for mailbox, count in rows.all()}

    def _tab_conditions(self, tab: str | None) -> list:
        from app.models.communication.models import Message

        now = datetime.now(timezone.utc)
        snooze_over = and_(Conversation.status == "snoozed", Conversation.snoozed_until <= now)

        def has_message(*conditions):
            return exists().where(Message.conversation_id == Conversation.id, *conditions)

        if tab is None:
            return []
        if tab == "needs_reply":
            return [Conversation.needs_reply.is_(True), or_(Conversation.status == "open", snooze_over)]
        if tab == "all":
            return [has_message(Message.kind != "bounce")]
        if tab == "bounces":
            return [has_message(Message.kind.in_(("bounce", "auto_reply")))]
        if tab == "unmatched":
            return [has_message(Message.kind == "unmatched")]
        if tab == "spam":
            return [has_message(Message.folder == "spam")]
        if tab == "done":
            return [Conversation.status == "done"]
        if tab == "snoozed":
            return [Conversation.status == "snoozed", Conversation.snoozed_until > now]
        raise ValueError(f"Unknown inbox tab: {tab}")

    def _inbox_base(
        self, organization_id: uuid.UUID, *, tab: str | None = None,
        classifications: list[str] | None = None, unread_only: bool = False,
        owner_id: uuid.UUID | None = None, mailbox_id: uuid.UUID | None = None,
        campaign_id: uuid.UUID | None = None, exclude_classifications: list[str] | None = None,
        search: str | None = None,
    ):
        from app.models.communication.models import Message
        from app.models.crm.models import Lead

        latest_per_conversation = (
            select(Message.conversation_id.label("conversation_id"), func.max(Message.received_at).label("received_at"))
            .group_by(Message.conversation_id)
            .subquery()
        )
        latest_message = (
            select(Message)
            .join(
                latest_per_conversation,
                and_(
                    Message.conversation_id == latest_per_conversation.c.conversation_id,
                    Message.received_at == latest_per_conversation.c.received_at,
                ),
            )
            .subquery()
        )

        conditions = [Conversation.organization_id == organization_id, Conversation.message_count > 0]
        conditions.extend(self._tab_conditions(tab))
        if owner_id is not None:
            conditions.append(Lead.owner_id == owner_id)
        if mailbox_id is not None:
            conditions.append(Conversation.mailbox_id == mailbox_id)
        if campaign_id is not None:
            conditions.append(Conversation.campaign_id == campaign_id)
        if search:
            like = f"%{search.strip().lower()}%"
            conditions.append(
                or_(
                    func.lower(Lead.full_name).like(like),
                    func.lower(Lead.email).like(like),
                    func.lower(Conversation.subject).like(like),
                )
            )
        if classifications:
            conditions.append(latest_message.c.reply_classification.in_(classifications))
        if exclude_classifications:
            conditions.append(
                or_(
                    latest_message.c.reply_classification.is_(None),
                    latest_message.c.reply_classification.notin_(exclude_classifications),
                )
            )
        if unread_only:
            from sqlalchemy import exists as _exists

            conditions.append(
                _exists().where(Message.conversation_id == Conversation.id, Message.is_read.is_(False))
            )

        return (
            select(Conversation)
            .join(Lead, Lead.id == Conversation.lead_id)
            .outerjoin(latest_message, latest_message.c.conversation_id == Conversation.id)
            .where(and_(*conditions))
        )


# The Unified Inbox tabs, in display order.
INBOX_TABS = ("needs_reply", "all", "bounces", "unmatched", "spam", "snoozed", "done")
