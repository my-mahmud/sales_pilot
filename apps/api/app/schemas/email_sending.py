"""Request/response schemas for Communication -> Email Sending Infrastructure.
Send/schedule/cancel reuse `EmailResponse` (app.schemas.email_generation) —
same Email row, no parallel response shape."""

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


class ScheduleEmailRequest(BaseModel):
    scheduled_at: datetime


class ComposeEmailRequest(BaseModel):
    """Phase X Issue 08 — Send Custom Email from Lead Detail. `to_email`
    defaults to the lead's own email when omitted; `send_now=False` saves a
    DRAFT that can be sent/scheduled later through the existing
    `/leads/{lead_id}/emails/{email_id}/send` (or `/schedule`) routes, same
    as an AI-generated draft."""

    to_email: EmailStr | None = None
    to_name: str | None = Field(default=None, max_length=255)
    subject: str = Field(min_length=1, max_length=512)
    body_html: str = Field(min_length=1)
    body_text: str | None = None
    reply_to: EmailStr | None = None
    sender_mailbox_id: uuid.UUID | None = None
    template_id: uuid.UUID | None = None
    send_now: bool = True


class BulkSendRequest(BaseModel):
    lead_ids: list[str] = Field(min_length=1, max_length=200)


class BulkSendResponse(BaseModel):
    requested_count: int
    success_count: int
    failed_count: int
    errors: list[str]


class EmailPreviewResponse(BaseModel):
    subject: str
    body_html: str
    body_text: str | None
    to_email: str
    to_name: str | None
    from_email: str
    from_name: str | None


class OutboxEmailResponse(BaseModel):
    id: str
    lead_id: str
    lead_full_name: str | None
    lead_company_name: str | None
    from_email: str
    from_name: str | None
    to_email: str
    to_name: str | None
    subject: str
    current_status: str
    ai_generated: bool
    send_error: str | None
    send_retry_count: int
    bounce_reason: str | None = None
    scheduled_at: datetime | None
    sent_at: datetime | None
    created_at: datetime
    # Links a sent email to its inbox thread and says where it came from.
    conversation_id: str | None = None
    mailbox_id: str | None = None
    source: str | None = None  # campaign, manual, manual_reply, external
    campaign_lead_id: str | None = None


class EmailSenderConnectRequest(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=587, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str = Field(min_length=1, max_length=512)
    use_tls: bool = True
    daily_send_limit: int | None = Field(default=None, ge=1, le=10_000)


class EmailSenderStatusResponse(BaseModel):
    is_connected: bool
    integration_id: str | None
    host: str | None
    port: int | None
    username: str | None
    use_tls: bool | None
    has_platform_fallback: bool
    daily_send_limit: int
    sent_today: int


# ─── Sender Mailbox Management (multi-mailbox) ────────────────────────────────────

ENCRYPTION_TYPE_CHOICES: list[str] = ["none", "starttls", "ssl"]


def _validate_encryption_type(value: str | None) -> str | None:
    if value is not None and value not in ENCRYPTION_TYPE_CHOICES:
        raise ValueError(f"encryption_type must be one of: {', '.join(ENCRYPTION_TYPE_CHOICES)}.")
    return value


class TestSmtpConnectionRequest(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=587, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str = Field(min_length=1, max_length=512)
    encryption_type: str = Field(default="starttls")

    _validate_encryption_type = field_validator("encryption_type")(_validate_encryption_type)


class CreateSenderMailboxRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email_address: str = Field(min_length=1, max_length=255)
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=587, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str = Field(min_length=1, max_length=512)
    encryption_type: str = Field(default="starttls")
    from_name: str | None = Field(default=None, max_length=255)
    reply_to: str | None = Field(default=None, max_length=255)
    is_default: bool = False
    daily_send_limit: int | None = Field(default=None, ge=1, le=10_000)
    # Ramp-up: a new mailbox climbs a weekly cap before its full daily limit.
    # Switch off only for a mailbox that was already warmed elsewhere.
    ramp_up_enabled: bool | None = None
    # "This mailbox was already warmed elsewhere": satisfies the launch
    # checklist's warm-up item without switching ramp-up off.
    warmup_confirmed: bool | None = None

    # ─── Inbound (IMAP) ────────────────────────────────────────────────────
    # Turning this on is what makes prospect replies reach SalesPilot: the
    # background poller reads this mailbox over IMAP and ingests anything
    # new. `imap_username`/`imap_password` are optional because for every
    # common provider the SMTP credential works for IMAP too; supply them
    # only when the provider issues protocol-specific credentials.
    inbound_enabled: bool = False
    imap_host: str | None = Field(default=None, max_length=255)
    imap_port: int | None = Field(default=None, ge=1, le=65535)
    imap_encryption: str | None = None
    imap_username: str | None = Field(default=None, max_length=255)
    imap_password: str | None = Field(default=None, min_length=1, max_length=512)
    imap_folder: str | None = Field(default=None, max_length=255)
    # Also read the Spam/Junk folder for replies Gmail filed as spam. None =
    # the provider default (on for Gmail, Outlook and Zoho).
    inbound_spam_enabled: bool | None = None
    # The tag(s) your warmup tool puts in its emails; mail containing one is
    # skipped so warmup never shows up as replies or leads.
    warmup_filter_keywords: list[str] | None = Field(default=None, max_length=20)

    # One validator covering both fields — `field_validator` returns a
    # descriptor proxy rather than the original function, so calling it twice
    # on the same function object passes the proxy in the second time and
    # Pydantic rejects it as non-callable.
    _validate_encryption_type = field_validator("encryption_type", "imap_encryption")(_validate_encryption_type)

    @model_validator(mode="after")
    def _require_imap_host_when_enabled(self) -> "CreateSenderMailboxRequest":
        if self.inbound_enabled and not self.imap_host:
            raise ValueError("imap_host is required when inbound_enabled is true.")
        return self


class UpdateSenderMailboxRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    email_address: str | None = Field(default=None, min_length=1, max_length=255)
    host: str | None = Field(default=None, min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=1, max_length=512)
    encryption_type: str | None = None
    from_name: str | None = Field(default=None, max_length=255)
    reply_to: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    daily_send_limit: int | None = Field(default=None, ge=1, le=10_000)
    # Ramp-up: a new mailbox climbs a weekly cap before its full daily limit.
    # Switch off only for a mailbox that was already warmed elsewhere.
    ramp_up_enabled: bool | None = None
    # "This mailbox was already warmed elsewhere": satisfies the launch
    # checklist's warm-up item without switching ramp-up off.
    warmup_confirmed: bool | None = None

    inbound_enabled: bool | None = None
    imap_host: str | None = Field(default=None, max_length=255)
    imap_port: int | None = Field(default=None, ge=1, le=65535)
    imap_encryption: str | None = None
    imap_username: str | None = Field(default=None, max_length=255)
    imap_password: str | None = Field(default=None, min_length=1, max_length=512)
    imap_folder: str | None = Field(default=None, max_length=255)
    # Also read the Spam/Junk folder for replies Gmail filed as spam. None =
    # the provider default (on for Gmail, Outlook and Zoho).
    inbound_spam_enabled: bool | None = None
    # The tag(s) your warmup tool puts in its emails; mail containing one is
    # skipped so warmup never shows up as replies or leads.
    warmup_filter_keywords: list[str] | None = Field(default=None, max_length=20)

    _validate_encryption_type = field_validator("encryption_type", "imap_encryption")(_validate_encryption_type)


class SenderMailboxResponse(BaseModel):
    id: str
    name: str
    email_address: str | None
    host: str
    port: int
    username: str | None
    encryption_type: str
    from_name: str | None
    reply_to: str | None
    is_default: bool
    is_active: bool
    daily_send_limit: int | None
    ramp_up_enabled: bool = True
    #: Today's ramp-up cap; None once ramp-up is finished or switched off.
    ramp_up_daily_cap: int | None = None
    #: What the mailbox may send today: its limit, lowered by ramp-up.
    effective_daily_limit: int | None = None
    warmup_confirmed: bool = False
    # Health (M5): healthy | warning | paused, a 0-100 score and why.
    health_status: str = "healthy"
    health_score: int | None = None
    health_reason: str | None = None
    health_checked_at: str | None = None
    health_paused_at: str | None = None
    health_metrics: dict | None = None
    # Inbound status. No secret is ever projected here — only whether
    # polling is on, where it points, and how the last poll went, so the
    # settings screen can show "receiving replies" or the reason it isn't.
    inbound_enabled: bool
    imap_host: str | None
    imap_port: int | None
    imap_encryption: str | None
    imap_username: str | None
    imap_folder: str | None
    inbound_last_polled_at: str | None
    inbound_last_error: str | None
    inbound_spam_enabled: bool | None = None
    inbound_spam_folder: str | None = None
    inbound_spam_last_error: str | None = None
    warmup_filter_keywords: list[str] = []
    created_at: datetime
    updated_at: datetime


class MailboxDailyActivityResponse(BaseModel):
    """One connected mailbox's day at a glance (Mailbox Daily Activity).

    `sent_today`, `replied` and `bounced` describe what this mailbox did
    today; `scheduled`, `processing`, `pending` and `failed` are the current
    queue depth regardless of when those rows were created — a draft queued
    last week is still pending now.
    """

    mailbox_id: str
    name: str
    email_address: str | None
    is_active: bool
    is_default: bool
    sent_today: int
    scheduled: int
    processing: int
    failed: int
    pending: int
    replied: int
    bounced: int
    last_activity_at: datetime | None
    daily_limit: int
    remaining: int
    # Health (M5 "Mailboxes" view).
    ramp_up_daily_cap: int | None = None
    health_status: str = "healthy"
    health_score: int | None = None
    health_reason: str | None = None
    health_checked_at: str | None = None
    #: Replies found in the Spam folder today (a deliverability warning).
    spam_replies_today: int = 0
    inbound_enabled: bool = False
    inbound_last_success_at: str | None = None
    inbound_last_error: str | None = None


class SendingDomainCheck(BaseModel):
    status: str
    detail: str
    value: str | list[str] | None = None


class SendingDomainResponse(BaseModel):
    id: str
    domain: str
    status: str
    dkim_selectors: list[str] | None
    checks: dict[str, SendingDomainCheck]
    last_checked_at: datetime | None


class UpdateSendingDomainRequest(BaseModel):
    #: DKIM selectors to try for this domain; empty/None = the default list.
    dkim_selectors: list[str] | None = Field(default=None, max_length=10)


class UnsubscribeInfoResponse(BaseModel):
    lead_first_name: str | None
    organization_name: str
    already_unsubscribed: bool


class UnsubscribeConfirmResponse(BaseModel):
    lead_first_name: str | None
    organization_name: str
