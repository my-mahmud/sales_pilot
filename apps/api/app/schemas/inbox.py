"""Request/response schemas for Communication -> Inbox & AI Reply
Classification."""

from datetime import datetime

from pydantic import BaseModel, Field


class ConversationListItemResponse(BaseModel):
    id: str
    lead_id: str
    lead_full_name: str
    lead_company_name: str | None
    subject: str | None
    message_count: int
    last_message_at: datetime | None
    latest_snippet: str | None
    latest_direction: str | None
    latest_classification: str | None
    latest_confidence: float | None
    # Kind of the most recent inbound message (reply, auto_reply, bounce,
    # unsubscribe, unmatched) and whether it was found in Spam.
    latest_kind: str | None = None
    latest_folder: str | None = None
    unread_count: int
    # Unified Inbox state.
    status: str = "open"
    snoozed_until: datetime | None = None
    needs_reply: bool = False
    last_inbound_at: datetime | None = None
    mailbox_id: str | None = None
    campaign_id: str | None = None
    lead_email: str | None = None


class ThreadItemResponse(BaseModel):
    """A single item in the combined chronological thread — either an
    outgoing Email or an incoming Message, tagged by `direction`."""

    id: str
    direction: str  # "outbound" | "inbound"
    from_email: str
    from_name: str | None
    to_email: str | None
    subject: str | None
    body_html: str | None
    body_text: str | None
    occurred_at: datetime
    is_read: bool | None = None
    current_status: str | None = None
    reply_classification: str | None = None
    ai_suggested_action: str | None = None
    ai_confidence: float | None = None
    # Inbound only. Where the reply's AI classification stands, so the UI can
    # tell "still working" from "gave up": "classified" (a label is set, by AI
    # or a person), "pending" (a classify job is queued or running),
    # "failed" (the job ended without a label) or "none" (never attempted —
    # bounces, unmatched mail). Null on outbound items.
    classification_status: str | None = None
    kind: str | None = None
    folder: str | None = None
    bounce_type: str | None = None
    bounce_status_code: str | None = None


class ConversationDetailResponse(BaseModel):
    id: str
    lead_id: str
    lead_full_name: str
    lead_company_name: str | None
    subject: str | None
    is_active: bool
    items: list[ThreadItemResponse]
    status: str = "open"
    snoozed_until: datetime | None = None
    needs_reply: bool = False
    mailbox_id: str | None = None
    campaign_id: str | None = None
    lead_email: str | None = None
    lead_status: str | None = None


class MessageResponse(BaseModel):
    id: str
    conversation_id: str
    lead_id: str
    from_email: str
    from_name: str | None
    subject: str | None
    body_text: str
    body_html: str | None
    received_at: datetime
    is_read: bool
    # The Email this reply answers, resolved from its RFC 5322 threading
    # headers. Surfaced so the inbox can link a reply back to the exact
    # message that provoked it (and, through that row, to its campaign).
    in_reply_to_email_id: str | None
    reply_classification: str | None
    ai_suggested_action: str | None
    ai_confidence: float | None
    ai_classified_at: datetime | None
    kind: str = "reply"
    folder: str = "inbox"
    mailbox_id: str | None = None
    bounce_type: str | None = None
    bounce_status_code: str | None = None
    bounce_recipient: str | None = None


class InboxReplyRequest(BaseModel):
    body_html: str = Field(min_length=1, max_length=200_000)
    body_text: str | None = Field(default=None, max_length=200_000)


class UpdateConversationRequest(BaseModel):
    status: str = Field(pattern="^(open|done|snoozed)$")
    snoozed_until: datetime | None = None


class LinkLeadRequest(BaseModel):
    lead_id: str = Field(min_length=1, max_length=64)


class InboxCountsResponse(BaseModel):
    needs_reply: int
    all: int
    bounces: int
    unmatched: int
    spam: int
    snoozed: int
    done: int
    unread: int
    # Needs-reply count per mailbox id ("none" = threads without a mailbox).
    needs_reply_by_mailbox: dict[str, int]


class ReclassifyMessageRequest(BaseModel):
    classification: str = Field(min_length=1, max_length=30)


class MarkConversationReadRequest(BaseModel):
    is_read: bool = True
