"""Communication -> Inbox & AI Reply Classification routes. Reuses the
`leads` permission resource (read/update) exactly like every other
lead-adjacent module in this codebase — the Inbox is a view over Lead
conversations, not a distinct RBAC resource."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_permission
from app.database.session import get_db
from app.exceptions.errors import ValidationError
from app.models.ai.models import AIJob
from app.models.communication.models import Conversation
from app.models.enums import ReplyClassificationEnum
from app.models.identity.models import User
from app.repositories.conversation_repository import ConversationRepository
from app.schemas.common import ApiResponse
from app.schemas.inbox import (
    ConversationDetailResponse,
    ConversationListItemResponse,
    InboxCountsResponse,
    InboxReplyRequest,
    LinkLeadRequest,
    MarkConversationReadRequest,
    MessageResponse,
    ReclassifyMessageRequest,
    UpdateConversationRequest,
)
from app.schemas.inbox_serializers import (
    serialize_conversation_detail,
    serialize_conversation_list_item,
    serialize_message,
)
from app.repositories.conversation_repository import INBOX_TABS
from app.services.communication.inbound_email_service import InboundEmailService
from app.services.communication.inbox_actions_service import InboxActionsService

router = APIRouter(prefix="/inbox", tags=["inbox"])


async def latest_classify_job_statuses(db: AsyncSession, conversation: Conversation) -> dict[uuid.UUID, str]:
    """Newest `classify_reply` job status per unlabelled inbound message, so
    the thread can say "classifying" vs "couldn't classify" truthfully."""
    ids = [m.id for m in conversation.messages if m.reply_classification is None]
    if not ids:
        return {}
    rows = await db.execute(
        select(AIJob.entity_id, AIJob.status)
        .where(
            AIJob.organization_id == conversation.organization_id,
            AIJob.job_type == "classify_reply",
            AIJob.entity_type == "message",
            AIJob.entity_id.in_(ids),
        )
        .order_by(AIJob.created_at.asc())
    )
    # Ascending order: later rows overwrite earlier ones, leaving the newest.
    return {entity_id: getattr(status, "value", status) for entity_id, status in rows}


async def _detail(db: AsyncSession, conversation: Conversation) -> ConversationDetailResponse:
    return serialize_conversation_detail(conversation, await latest_classify_job_statuses(db, conversation))

# NOTE ON ROUTE ORDER: /conversations (static) is declared before the
# /conversations/{conversation_id} family below, matching every other
# router's convention in this codebase.


@router.get("/conversations", response_model=ApiResponse[list[ConversationListItemResponse]])
async def list_conversations(
    tab: str | None = Query(default=None, description="needs_reply, all, bounces, unmatched, spam, snoozed, done"),
    classification: list[str] | None = Query(default=None),
    exclude_classification: list[str] | None = Query(default=None),
    unread_only: bool = Query(default=False),
    owner_id: uuid.UUID | None = Query(default=None),
    mailbox_id: uuid.UUID | None = Query(default=None),
    campaign_id: uuid.UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=255),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    user: User = Depends(require_permission("leads", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ConversationListItemResponse]]:
    if tab is not None and tab not in INBOX_TABS:
        raise ValidationError(f"Unknown tab '{tab}'. Use one of: {', '.join(INBOX_TABS)}.")
    # Without a tab (the original API), the default view excludes
    # SPAM/OUT_OF_OFFICE unless the caller explicitly asked for a
    # classification filter that would include them. Tabs define their own
    # buckets, so no hidden exclusion applies to them.
    exclude = exclude_classification
    if tab is None and not classification and exclude is None:
        exclude = [ReplyClassificationEnum.SPAM.value, ReplyClassificationEnum.OUT_OF_OFFICE.value]

    conversations, total = await ConversationRepository(db).list_inbox(
        user.organization_id,
        tab=tab,
        mailbox_id=mailbox_id,
        campaign_id=campaign_id,
        classifications=classification,
        exclude_classifications=exclude,
        unread_only=unread_only,
        owner_id=owner_id,
        search=search,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(
        data=[serialize_conversation_list_item(c) for c in conversations],
        meta={"page": page, "page_size": page_size, "total": total},
    )


@router.get("/counts", response_model=ApiResponse[InboxCountsResponse])
async def inbox_counts(
    mailbox_id: uuid.UUID | None = Query(default=None),
    campaign_id: uuid.UUID | None = Query(default=None),
    owner_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_permission("leads", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[InboxCountsResponse]:
    repo = ConversationRepository(db)
    counts = await repo.count_tabs(
        user.organization_id, mailbox_id=mailbox_id, campaign_id=campaign_id, owner_id=owner_id
    )
    by_mailbox = await repo.count_needs_reply_by_mailbox(user.organization_id)
    return ApiResponse(
        data=InboxCountsResponse(
            **counts, needs_reply_by_mailbox={(k or "none"): v for k, v in by_mailbox.items()}
        )
    )


@router.get("/conversations/{conversation_id}", response_model=ApiResponse[ConversationDetailResponse])
async def get_conversation(
    conversation_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ConversationDetailResponse]:
    conversation = await InboundEmailService(db).require_conversation(conversation_id, user.organization_id)
    return ApiResponse(data=await _detail(db, conversation))


@router.patch("/conversations/{conversation_id}/read", response_model=ApiResponse[ConversationDetailResponse])
async def mark_conversation_read(
    conversation_id: uuid.UUID,
    payload: MarkConversationReadRequest,
    user: User = Depends(require_permission("leads", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ConversationDetailResponse]:
    conversation = await InboundEmailService(db).mark_conversation_read(
        user.organization_id, conversation_id, is_read=payload.is_read
    )
    return ApiResponse(data=await _detail(db, conversation), message="Conversation updated.")


@router.post("/conversations/{conversation_id}/reply", response_model=ApiResponse[ConversationDetailResponse])
async def reply_to_conversation(
    conversation_id: uuid.UUID,
    payload: InboxReplyRequest,
    user: User = Depends(require_permission("leads", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ConversationDetailResponse]:
    """Sends a reply from the mailbox this thread runs through, threaded
    under the prospect's last message. Pauses any sequence still running for
    the lead."""
    organization_id = user.organization_id
    sent = await InboxActionsService(db).reply(
        organization_id, conversation_id, body_html=payload.body_html, body_text=payload.body_text, actor=user
    )
    status_after = sent.current_status
    # The send committed several times; reload so the thread shows the reply.
    db.expire_all()
    conversation = await InboundEmailService(db).require_conversation(conversation_id, organization_id)
    message = "Reply sent." if status_after == "sent" else f"Reply {status_after}."
    return ApiResponse(data=await _detail(db, conversation), message=message)


@router.patch("/conversations/{conversation_id}", response_model=ApiResponse[ConversationDetailResponse])
async def update_conversation(
    conversation_id: uuid.UUID,
    payload: UpdateConversationRequest,
    user: User = Depends(require_permission("leads", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ConversationDetailResponse]:
    conversation = await InboxActionsService(db).set_status(
        user.organization_id, conversation_id, status=payload.status,
        snoozed_until=payload.snoozed_until, actor=user,
    )
    return ApiResponse(data=await _detail(db, conversation), message="Conversation updated.")


@router.post("/conversations/{conversation_id}/link-lead", response_model=ApiResponse[ConversationDetailResponse])
async def link_conversation_to_lead(
    conversation_id: uuid.UUID,
    payload: LinkLeadRequest,
    user: User = Depends(require_permission("leads", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ConversationDetailResponse]:
    try:
        lead_id = uuid.UUID(payload.lead_id)
    except ValueError as exc:
        raise ValidationError("lead_id is not a valid id.") from exc
    conversation = await InboxActionsService(db).link_lead(
        user.organization_id, conversation_id, lead_id=lead_id, actor=user
    )
    return ApiResponse(data=await _detail(db, conversation), message="Conversation linked.")


@router.get("/messages/{message_id}", response_model=ApiResponse[MessageResponse])
async def get_message(
    message_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[MessageResponse]:
    message = await InboundEmailService(db).require_message(message_id, user.organization_id)
    return ApiResponse(data=serialize_message(message))


@router.patch("/messages/{message_id}/classification", response_model=ApiResponse[MessageResponse])
async def reclassify_message(
    message_id: uuid.UUID,
    payload: ReclassifyMessageRequest,
    user: User = Depends(require_permission("leads", "update")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[MessageResponse]:
    try:
        classification = ReplyClassificationEnum(payload.classification)
    except ValueError as exc:
        raise ValidationError(f"'{payload.classification}' is not a valid reply classification.") from exc

    message = await InboundEmailService(db).reclassify_message(
        user.organization_id, message_id, classification=classification, actor=user
    )
    return ApiResponse(data=serialize_message(message), message="Message reclassified.")
