"""ORM -> response-schema mapping for the Inbox module. Combines outgoing
`Email` rows and incoming `Message` rows into one chronological thread —
the two tables stay separate (per the model's own documented reasoning),
this is purely a read-side view."""

from app.models.communication.models import Conversation, Email, Message
from app.schemas.email_serializers import _ev
from app.schemas.inbox import ConversationDetailResponse, ConversationListItemResponse, MessageResponse, ThreadItemResponse


def _snippet(text: str | None, length: int = 140) -> str | None:
    if not text:
        return None
    text = text.strip()
    return text if len(text) <= length else f"{text[:length].rstrip()}…"


def _latest_activity(conversation: Conversation) -> tuple[str, str | None, str | None, float | None] | None:
    """Returns (direction, snippet, classification, confidence) for
    whichever of the conversation's emails/messages is most recent."""
    candidates: list[tuple] = []
    for email in conversation.emails:
        occurred_at = email.sent_at or email.created_at
        candidates.append((occurred_at, "outbound", _snippet(email.body_text or email.subject), None, None))
    for message in conversation.messages:
        candidates.append(
            (message.received_at, "inbound", _snippet(message.body_text), _ev(message.reply_classification), message.ai_confidence)
        )
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    _occurred_at, direction, snippet, classification, confidence = candidates[-1]
    return direction, snippet, classification, confidence


def _state_fields(conversation: Conversation) -> dict:
    lead = conversation.lead
    return {
        "status": conversation.status or "open",
        "snoozed_until": conversation.snoozed_until,
        "needs_reply": bool(conversation.needs_reply),
        "mailbox_id": str(conversation.mailbox_id) if conversation.mailbox_id else None,
        "campaign_id": str(conversation.campaign_id) if conversation.campaign_id else None,
        "lead_email": lead.email if lead else None,
    }


def _latest_inbound(conversation: Conversation) -> Message | None:
    return max(conversation.messages, key=lambda m: m.received_at, default=None)


def serialize_conversation_list_item(conversation: Conversation) -> ConversationListItemResponse:
    lead = conversation.lead
    latest = _latest_activity(conversation)
    latest_inbound = _latest_inbound(conversation)
    unread_count = sum(1 for m in conversation.messages if not m.is_read)
    return ConversationListItemResponse(
        id=str(conversation.id),
        lead_id=str(conversation.lead_id),
        lead_full_name=lead.full_name if lead else "",
        lead_company_name=lead.company_name if lead else None,
        subject=conversation.subject,
        message_count=conversation.message_count,
        last_message_at=conversation.last_message_at,
        latest_snippet=latest[1] if latest else None,
        latest_direction=latest[0] if latest else None,
        latest_classification=latest[2] if latest else None,
        latest_confidence=latest[3] if latest else None,
        latest_kind=latest_inbound.kind if latest_inbound else None,
        latest_folder=latest_inbound.folder if latest_inbound else None,
        unread_count=unread_count,
        **_state_fields(conversation),
        last_inbound_at=conversation.last_inbound_at,
    )


def _email_thread_item(email: Email) -> ThreadItemResponse:
    return ThreadItemResponse(
        id=str(email.id), direction="outbound", kind=email.source or None,
        from_email=email.from_email, from_name=email.from_name, to_email=email.to_email,
        subject=email.subject, body_html=email.body_html, body_text=email.body_text,
        occurred_at=email.sent_at or email.created_at,
        current_status=_ev(email.current_status),
    )


_PENDING_JOB_STATUSES = {"pending", "running", "retrying"}


def classification_status(message: Message, latest_job_status: str | None) -> str:
    """See `ThreadItemResponse.classification_status`. `latest_job_status` is
    the status of the newest `classify_reply` job for this message, if any."""
    if message.reply_classification is not None:
        return "classified"
    if latest_job_status is None:
        return "none"
    if latest_job_status in _PENDING_JOB_STATUSES:
        return "pending"
    # failed / cancelled, or completed without producing a usable label.
    return "failed"


def _message_thread_item(message: Message, latest_job_status: str | None) -> ThreadItemResponse:
    return ThreadItemResponse(
        id=str(message.id), direction="inbound",
        from_email=message.from_email, from_name=message.from_name, to_email=None,
        subject=message.subject, body_html=message.body_html, body_text=message.body_text,
        occurred_at=message.received_at, is_read=message.is_read,
        reply_classification=_ev(message.reply_classification),
        ai_suggested_action=message.ai_suggested_action, ai_confidence=message.ai_confidence,
        classification_status=classification_status(message, latest_job_status),
        kind=message.kind, folder=message.folder,
        bounce_type=message.bounce_type, bounce_status_code=message.bounce_status_code,
    )


def serialize_conversation_detail(
    conversation: Conversation, classify_jobs: dict | None = None
) -> ConversationDetailResponse:
    """`classify_jobs` maps message id -> status of its newest `classify_reply`
    AI job (see `latest_classify_job_statuses`); omitted, every unlabelled
    reply reads as "none"."""
    lead = conversation.lead
    jobs = classify_jobs or {}
    items = [_email_thread_item(e) for e in conversation.emails] + [
        _message_thread_item(m, jobs.get(m.id)) for m in conversation.messages
    ]
    items.sort(key=lambda item: item.occurred_at)
    return ConversationDetailResponse(
        id=str(conversation.id),
        lead_id=str(conversation.lead_id),
        lead_full_name=lead.full_name if lead else "",
        lead_company_name=lead.company_name if lead else None,
        subject=conversation.subject,
        is_active=conversation.is_active,
        items=items,
        lead_status=_ev(lead.status) if lead else None,
        **_state_fields(conversation),
    )


def serialize_message(message: Message) -> MessageResponse:
    return MessageResponse(
        id=str(message.id),
        conversation_id=str(message.conversation_id),
        lead_id=str(message.lead_id),
        from_email=message.from_email,
        from_name=message.from_name,
        subject=message.subject,
        body_text=message.body_text,
        body_html=message.body_html,
        received_at=message.received_at,
        is_read=message.is_read,
        in_reply_to_email_id=str(message.in_reply_to_email_id) if message.in_reply_to_email_id else None,
        reply_classification=_ev(message.reply_classification),
        ai_suggested_action=message.ai_suggested_action,
        ai_confidence=message.ai_confidence,
        ai_classified_at=message.ai_classified_at,
        kind=message.kind,
        folder=message.folder,
        mailbox_id=str(message.mailbox_id) if message.mailbox_id else None,
        bounce_type=message.bounce_type,
        bounce_status_code=message.bounce_status_code,
        bounce_recipient=message.bounce_recipient,
    )
