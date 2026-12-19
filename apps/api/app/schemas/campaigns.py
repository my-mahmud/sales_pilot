"""Request/response schemas for Campaigns -> Multi-Step Sequence Automation."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.enums import (
    CampaignLeadStatusEnum,
    CampaignStatusEnum,
    CampaignStepRunStatusEnum,
    SequenceStepTypeEnum,
)

CAMPAIGN_STATUS_CHOICES: list[str] = [s.value for s in CampaignStatusEnum]
CAMPAIGN_LEAD_STATUS_CHOICES: list[str] = [s.value for s in CampaignLeadStatusEnum]
CAMPAIGN_STEP_RUN_STATUS_CHOICES: list[str] = [s.value for s in CampaignStepRunStatusEnum]
# V1 scope: linkedin_message / linkedin_connection / webhook exist on the enum
# for future extensibility but are rejected here with a clear "not yet
# supported" error rather than silently accepted and doing nothing.
SUPPORTED_STEP_TYPES: list[str] = [
    SequenceStepTypeEnum.EMAIL.value, SequenceStepTypeEnum.WAIT.value, SequenceStepTypeEnum.TASK.value,
]
_DEFAULT_SEND_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday"]


def _validate_step_type(value: str) -> str:
    if value not in SUPPORTED_STEP_TYPES:
        raise ValueError(
            f"Step type '{value}' is not yet supported. Supported types: {', '.join(SUPPORTED_STEP_TYPES)}."
        )
    return value


# ─── Campaign ────────────────────────────────────────────────────────────────────


class CampaignCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    goal: str | None = Field(default=None, max_length=512)
    target_industry: str | None = Field(default=None, max_length=100)
    target_company_size: str | None = Field(default=None, max_length=50)
    target_job_titles: list[str] | None = None
    value_proposition: str | None = None
    daily_send_limit: int = Field(default=50, ge=1, le=2000)
    timezone: str = Field(default="UTC", max_length=50)
    send_days: list[str] = Field(default_factory=lambda: list(_DEFAULT_SEND_DAYS))
    send_start_hour: int = Field(default=9, ge=0, le=23)
    send_end_hour: int = Field(default=17, ge=0, le=23)
    owner_id: uuid.UUID | None = None
    audience_rules: "AudienceRulesPayload | None" = Field(
        default=None,
        description="Who may receive this campaign's email. Omitted fields take the safe defaults "
        "(only verified addresses, no role addresses, skip leads emailed in the last 30 days).",
    )
    requires_approval: bool = Field(
        default=True,
        description="Full-automation gate. True (default, safe): sequence email steps are left as "
        "DRAFT and await manual approval before sending. False: the scheduler generates and sends "
        "without human review.",
    )
    respect_send_window: bool = Field(
        default=True,
        description="False for a precisely-timed autonomous campaign: send_days and the send-hour "
        "window are ignored so a step due at an exact second fires at that second instead of being "
        "rolled forward into business hours. Set this False whenever step intervals are shorter "
        "than an hour.",
    )
    autonomous_replies: bool = Field(
        default=False,
        description="True lets an inbound reply the AI classifies as interested or "
        "meeting_requested trigger the whole follow-up automatically: real Google Calendar "
        "availability is read, a personalized meeting proposal is written and sent, with no "
        "human approval. False (the default) still generates that proposal, but leaves it as a "
        "DRAFT in the outbox for someone to approve.",
    )
    scheduled_start_at: datetime | None = Field(
        default=None,
        description="Exact campaign start instant with second precision. Send it as an ISO-8601 "
        "timestamp with an offset (e.g. 2026-08-10T10:30:45+06:00) or as UTC; a naive value is "
        "interpreted in the campaign's own `timezone`. Activation primes every enrolled lead's "
        "first step to fire at this instant.",
    )
    sender_mailbox_id: uuid.UUID | None = Field(
        default=None,
        description="Sender mailbox every email in this campaign is sent through. Omit to use the "
        "organization's default mailbox.",
    )
    max_retries: int = Field(
        default=3, ge=0, le=10,
        description="How many times a failed AI generation or send for a single step is retried "
        "before that step is abandoned and the sequence moves on.",
    )
    retry_delay_seconds: int = Field(
        default=300, ge=10, le=86_400,
        description="Base backoff between retries; doubles per attempt.",
    )

    @field_validator("send_end_hour")
    @classmethod
    def _validate_window(cls, value: int, info) -> int:
        start = info.data.get("send_start_hour")
        if start is not None and value <= start:
            raise ValueError("send_end_hour must be after send_start_hour.")
        return value


class CampaignUpdateRequest(BaseModel):
    """All fields optional — PATCH semantics."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    goal: str | None = Field(default=None, max_length=512)
    target_industry: str | None = Field(default=None, max_length=100)
    target_company_size: str | None = Field(default=None, max_length=50)
    target_job_titles: list[str] | None = None
    value_proposition: str | None = None
    daily_send_limit: int | None = Field(default=None, ge=1, le=2000)
    timezone: str | None = Field(default=None, max_length=50)
    send_days: list[str] | None = None
    send_start_hour: int | None = Field(default=None, ge=0, le=23)
    send_end_hour: int | None = Field(default=None, ge=0, le=23)
    owner_id: uuid.UUID | None = None
    requires_approval: bool | None = None
    audience_rules: "AudienceRulesPayload | None" = None
    respect_send_window: bool | None = None
    autonomous_replies: bool | None = None
    scheduled_start_at: datetime | None = None
    sender_mailbox_id: uuid.UUID | None = None
    max_retries: int | None = Field(default=None, ge=0, le=10)
    retry_delay_seconds: int | None = Field(default=None, ge=10, le=86_400)


class CampaignOwnerResponse(BaseModel):
    id: str
    full_name: str
    email: str


class CampaignFunnelCounts(BaseModel):
    enrolled: int
    in_progress: int
    replied: int
    meeting_booked: int
    completed: int
    opted_out: int
    bounced: int


class CampaignResponse(BaseModel):
    id: str
    organization_id: str
    owner: CampaignOwnerResponse | None
    name: str
    description: str | None
    status: str
    goal: str | None
    target_industry: str | None
    target_company_size: str | None
    target_job_titles: list[str] | None
    value_proposition: str | None
    daily_send_limit: int
    timezone: str
    send_days: list[str]
    send_start_hour: int
    send_end_hour: int
    requires_approval: bool
    #: Who may receive this campaign's email; null for a campaign created
    #: before audience rules existed (no send-time verification gate).
    audience_rules: "AudienceRulesResponse | None" = None
    respect_send_window: bool
    autonomous_replies: bool
    scheduled_start_at: datetime | None
    sender_mailbox_id: str | None
    max_retries: int
    retry_delay_seconds: int
    started_at: datetime | None
    completed_at: datetime | None
    enrolled_count: int
    funnel: CampaignFunnelCounts | None = None
    created_at: datetime
    updated_at: datetime


# ─── Sequence ────────────────────────────────────────────────────────────────────


class SequenceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool = True


class SequenceUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


class SequenceStepCreateRequest(BaseModel):
    step_type: str
    step_order: int = Field(ge=1)
    # The four components are additive: a step waits
    # days + hours + minutes + seconds after the previous one completed.
    # Minute/second granularity is what makes "step 2 goes out 2m30s after
    # step 1" expressible; leave them 0 for classic day-scale drip sequences.
    delay_days: int = Field(default=0, ge=0, le=365)
    delay_hours: int = Field(default=0, ge=0, le=23)
    delay_minutes: int = Field(default=0, ge=0, le=59)
    delay_seconds: int = Field(default=0, ge=0, le=59)
    email_template_id: uuid.UUID | None = None
    content_source: str = Field(
        default="template",
        description="'template' (uses email_template_id) or 'ai_personalized' (generates per lead).",
    )
    subject_override: str | None = Field(default=None, max_length=512)
    body_override: str | None = None
    condition: dict | None = Field(
        default=None, description='e.g. {"skip_if": "opened"} or {"skip_if": "replied"}'
    )
    is_active: bool = True

    _validate_step_type = field_validator("step_type")(_validate_step_type)

    @field_validator("content_source")
    @classmethod
    def _validate_content_source(cls, value: str) -> str:
        if value not in ("template", "ai_personalized"):
            raise ValueError("content_source must be 'template' or 'ai_personalized'.")
        return value


class SequenceStepUpdateRequest(BaseModel):
    step_order: int | None = Field(default=None, ge=1)
    delay_days: int | None = Field(default=None, ge=0, le=365)
    delay_hours: int | None = Field(default=None, ge=0, le=23)
    delay_minutes: int | None = Field(default=None, ge=0, le=59)
    delay_seconds: int | None = Field(default=None, ge=0, le=59)
    email_template_id: uuid.UUID | None = None
    content_source: str | None = None
    subject_override: str | None = Field(default=None, max_length=512)
    body_override: str | None = None
    condition: dict | None = None
    is_active: bool | None = None

    @field_validator("content_source")
    @classmethod
    def _validate_content_source(cls, value: str | None) -> str | None:
        if value is not None and value not in ("template", "ai_personalized"):
            raise ValueError("content_source must be 'template' or 'ai_personalized'.")
        return value


class SequenceStepTemplateSummary(BaseModel):
    id: str
    name: str
    subject: str
    total_sent: int
    total_opened: int
    total_replied: int
    open_rate: float
    reply_rate: float


class SequenceStepResponse(BaseModel):
    id: str
    sequence_id: str
    step_type: str
    step_order: int
    delay_days: int
    delay_hours: int
    delay_minutes: int
    delay_seconds: int
    #: The four delay components collapsed into one number, so clients can
    #: render "in 2m 30s" without re-deriving the arithmetic.
    delay_total_seconds: int
    email_template_id: str | None
    email_template: SequenceStepTemplateSummary | None
    content_source: str
    subject_override: str | None
    body_override: str | None
    condition: dict | None
    is_active: bool


class SequenceResponse(BaseModel):
    id: str
    campaign_id: str
    name: str
    description: str | None
    is_active: bool
    steps: list[SequenceStepResponse]
    created_at: datetime


# ─── Enrollment ──────────────────────────────────────────────────────────────────


class EnrollLeadRequest(BaseModel):
    lead_id: uuid.UUID
    sequence_id: uuid.UUID | None = None


class BulkEnrollRequest(BaseModel):
    lead_ids: list[uuid.UUID] = Field(min_length=1)
    sequence_id: uuid.UUID | None = None


class EnrollByFilterRequest(BaseModel):
    """Mirrors `GET /leads`'s query filters exactly (same field names) — the
    service translates these into the same `LeadRepository.list_for_organization`
    keyword arguments the Leads list route already uses, never reimplementing
    lead filtering."""

    sequence_id: uuid.UUID | None = None
    search: str | None = Field(default=None, max_length=255)
    status: list[str] | None = None
    source: list[str] | None = None
    owner_id: list[uuid.UUID] | None = None
    tag: list[str] | None = None
    country: str | None = None
    industry: str | None = None
    company: str | None = None
    favorite: bool | None = None
    archived: bool | None = None
    lead_score_min: float | None = None
    lead_score_max: float | None = None
    priority_min: int | None = None
    priority_max: int | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    updated_from: datetime | None = None
    updated_to: datetime | None = None


class BulkEnrollResponse(BaseModel):
    requested_count: int
    enrolled_count: int
    skipped_count: int
    errors: list[str]


# ─── Audience enrollment (pre-flight + enroll by list/segment/filter/ids) ─────────

AUDIENCE_MAX_LEADS = 10_000


class AudienceRulesPayload(BaseModel):
    """Overrides for the campaign's audience rules; omitted fields keep the
    campaign's stored value (or the safe default)."""

    require_verified: bool | None = None
    allow_catch_all: bool | None = None
    max_verification_age_days: int | None = Field(default=None, ge=0, le=365)
    skip_active_elsewhere: bool | None = None
    recent_contact_days: int | None = Field(default=None, ge=0, le=365)
    skip_role_addresses: bool | None = None


class AudienceRulesResponse(BaseModel):
    require_verified: bool
    allow_catch_all: bool
    max_verification_age_days: int
    skip_active_elsewhere: bool
    recent_contact_days: int
    skip_role_addresses: bool


class AudienceSourceRequest(BaseModel):
    """Where the leads come from. `ids`: lead_ids. `filter`: the Leads-list
    filters. `list` / `segment`: source_id, read through the audience
    contract; each contact maps to its most recently updated lead."""

    source: Literal["ids", "filter", "list", "segment"]
    source_id: uuid.UUID | None = None
    lead_ids: list[uuid.UUID] | None = Field(default=None, max_length=AUDIENCE_MAX_LEADS)
    filters: EnrollByFilterRequest | None = None
    rules: AudienceRulesPayload | None = None

    @model_validator(mode="after")
    def _check_source(self) -> "AudienceSourceRequest":
        if self.source in ("list", "segment") and self.source_id is None:
            raise ValueError(f"source_id is required when source is '{self.source}'.")
        if self.source == "ids" and not self.lead_ids:
            raise ValueError("lead_ids is required when source is 'ids'.")
        return self


class EnrollAudienceRequest(AudienceSourceRequest):
    sequence_id: uuid.UUID | None = None


class PreflightLeadSample(BaseModel):
    lead_id: str
    full_name: str
    email: str | None


class PreflightReasonCount(BaseModel):
    reason: str
    label: str
    count: int
    #: Up to 20 of the excluded leads, so the user can see who they are.
    samples: list[PreflightLeadSample]


class PreflightResponse(BaseModel):
    total_selected: int
    ready_count: int
    excluded_count: int
    excluded: list[PreflightReasonCount]
    #: Leads that running email verification could make ready ("Verify now").
    needs_verification_lead_ids: list[str]
    contacts_without_lead: int
    rules: AudienceRulesResponse


class EnrollAudienceResponse(BulkEnrollResponse):
    preflight: PreflightResponse


class ResumeHeldResponse(BaseModel):
    resumed_count: int
    still_held_count: int


# ─── Mailbox pool + launch checklist (M4) ─────────────────────────────────────────


class CampaignMailboxEntry(BaseModel):
    mailbox_id: uuid.UUID
    #: Relative share of new leads (1-10). Two mailboxes at weight 1 split evenly.
    weight: int = Field(default=1, ge=1, le=10)


class CampaignMailboxPoolRequest(BaseModel):
    #: The whole pool; replaces what is there. Empty = no pool (the campaign's
    #: own mailbox, then the org default, is used).
    mailboxes: list[CampaignMailboxEntry] = Field(default_factory=list, max_length=25)


class CampaignMailboxResponse(BaseModel):
    mailbox_id: str
    name: str
    email_address: str | None
    weight: int
    is_active: bool
    #: Today's sending allowance: the mailbox's limit, lowered by ramp-up.
    daily_limit: int
    ramp_up_daily_cap: int | None
    sent_today: int
    remaining_today: int
    #: Leads of this campaign pinned to this mailbox.
    assigned_leads: int


class CampaignMailboxPoolResponse(BaseModel):
    #: "pool" (campaign_mailboxes), "campaign_mailbox" (the old single
    #: sender_mailbox_id) or "default" (nothing chosen: org default).
    source: str
    mailboxes: list[CampaignMailboxResponse]


class LaunchChecklistItemResponse(BaseModel):
    key: str
    label: str
    passed: bool
    detail: str


class LaunchChecklistResponse(BaseModel):
    ready: bool
    items: list[LaunchChecklistItemResponse]


class CampaignLeadLeadSummary(BaseModel):
    id: str
    full_name: str
    email: str | None
    company_name: str | None
    status: str


class CampaignLeadResponse(BaseModel):
    id: str
    campaign_id: str
    campaign_name: str | None = None
    lead: CampaignLeadLeadSummary | None
    sequence_id: str | None
    status: str
    current_step_order: int
    next_step_id: str | None
    next_step_type: str | None
    next_action_at: datetime | None
    enrolled_at: datetime
    completed_at: datetime | None
    opted_out_at: datetime | None
    #: Why the scheduler last stopped on this lead ("Held: ..." = verification gate).
    last_error: str | None = None
    #: Mailbox this lead is pinned to (set on its first email, never changed).
    assigned_mailbox_id: str | None = None


# ─── Dashboard ───────────────────────────────────────────────────────────────────


class CampaignStepRunCounts(BaseModel):
    """Live counts across the execution pipeline — the campaign monitor's
    "Scheduled -> Running -> AI Processing -> Generated -> Sent" strip."""

    scheduled: int = 0
    processing: int = 0
    ai_processing: int = 0
    email_generated: int = 0
    sending: int = 0
    sent: int = 0
    awaiting_approval: int = 0
    skipped: int = 0
    failed: int = 0
    cancelled: int = 0


class CampaignMailboxFunnelRow(BaseModel):
    """One mailbox's share of the campaign (M5): leads pinned to it and what
    happened to them. `mailbox_id` None = leads not emailed yet."""
    mailbox_id: str | None
    mailbox_label: str
    enrolled: int
    sent: int
    opened: int
    replied: int
    interested: int
    meeting_booked: int
    bounced: int
    unsubscribed: int


class CampaignStepFunnelRow(BaseModel):
    step_id: str
    step_order: int
    sent: int
    opened: int
    replied: int
    bounced: int
    unsubscribed: int


class CampaignAutoPause(BaseModel):
    """Set when the bounce guard paused the campaign (M5)."""
    reason: str
    at: str
    lead_sources: str


class CampaignDashboardResponse(BaseModel):
    campaign_id: str
    status: str
    funnel: CampaignFunnelCounts
    total_enrolled: int
    emails_sent: int
    open_rate: float
    reply_rate: float
    meeting_rate: float
    #: Real-time execution state, distinct from the per-lead `funnel` above:
    #: one lead can have several step runs, so these never sum to the funnel.
    step_runs: CampaignStepRunCounts = Field(default_factory=CampaignStepRunCounts)
    scheduled_start_at: datetime | None = None
    next_action_at: datetime | None = None
    last_activity_at: datetime | None = None
    is_running: bool = False
    by_mailbox: list[CampaignMailboxFunnelRow] = Field(default_factory=list)
    by_step: list[CampaignStepFunnelRow] = Field(default_factory=list)
    auto_paused: CampaignAutoPause | None = None


# ─── Monitoring ──────────────────────────────────────────────────────────────────


class CampaignStepRunLeadSummary(BaseModel):
    id: str
    full_name: str
    email: str | None
    company_name: str | None


class CampaignStepRunResponse(BaseModel):
    """One (lead, sequence step) execution, as the monitor table renders it."""

    id: str
    campaign_id: str
    campaign_lead_id: str
    lead: CampaignStepRunLeadSummary | None
    sequence_step_id: str
    step_order: int
    step_type: str
    status: str
    scheduled_at: datetime | None
    started_at: datetime | None
    generated_at: datetime | None
    sent_at: datetime | None
    ai_job_id: str | None
    ai_status: str | None
    email_id: str | None
    email_status: str | None
    email_subject: str | None
    sender_mailbox_id: str | None
    retry_count: int
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class CampaignStepRunsQuery(BaseModel):
    status: list[str] | None = None
    page: int = 1
    page_size: int = 50


# Forward references to the audience-rule models defined above.
CampaignCreateRequest.model_rebuild()
CampaignUpdateRequest.model_rebuild()
CampaignResponse.model_rebuild()
