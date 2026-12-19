// Mirrors the backend's app/schemas/campaigns.py exactly (snake_case, same field names).

export const CAMPAIGN_STATUS_CHOICES = ["draft", "active", "paused", "completed", "archived"] as const;
export type CampaignStatus = (typeof CAMPAIGN_STATUS_CHOICES)[number];

export const CAMPAIGN_STATUS_LABELS: Record<CampaignStatus, string> = {
  draft: "Draft",
  active: "Active",
  paused: "Paused",
  completed: "Completed",
  archived: "Archived",
};

export const CAMPAIGN_LEAD_STATUS_CHOICES = [
  "enrolled", "in_progress", "replied", "meeting_booked", "completed", "opted_out", "bounced", "paused",
] as const;
export type CampaignLeadStatus = (typeof CAMPAIGN_LEAD_STATUS_CHOICES)[number];

export const CAMPAIGN_LEAD_STATUS_LABELS: Record<CampaignLeadStatus, string> = {
  enrolled: "Enrolled",
  in_progress: "In progress",
  replied: "Replied",
  meeting_booked: "Meeting booked",
  completed: "Completed",
  opted_out: "Opted out",
  bounced: "Bounced",
  paused: "Paused",
};

// V1 scope: linkedin_message / linkedin_connection / webhook exist on the
// backend enum for future extensibility but are rejected at creation time.
export const SUPPORTED_STEP_TYPES = ["email", "wait", "task"] as const;
export type StepType = (typeof SUPPORTED_STEP_TYPES)[number];

export const STEP_TYPE_LABELS: Record<StepType, string> = {
  email: "Email",
  wait: "Wait",
  task: "Task",
};

export const CONTENT_SOURCE_CHOICES = ["template", "ai_personalized"] as const;
export type ContentSource = (typeof CONTENT_SOURCE_CHOICES)[number];

export const SEND_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"] as const;
export type SendDay = (typeof SEND_DAYS)[number];

// Per-(lead, step) execution states. These are the campaign monitor's
// timeline, not the per-lead funnel — one lead produces one run per step.
export const CAMPAIGN_STEP_RUN_STATUSES = [
  "scheduled", "processing", "ai_processing", "email_generated", "sending", "sent",
  "awaiting_approval", "skipped", "failed", "cancelled",
] as const;
export type CampaignStepRunStatus = (typeof CAMPAIGN_STEP_RUN_STATUSES)[number];

export const CAMPAIGN_STEP_RUN_STATUS_LABELS: Record<CampaignStepRunStatus, string> = {
  scheduled: "Scheduled",
  processing: "Processing",
  ai_processing: "AI processing",
  email_generated: "Email generated",
  sending: "Sending",
  sent: "Sent",
  awaiting_approval: "Awaiting approval",
  skipped: "Skipped",
  failed: "Failed",
  cancelled: "Cancelled",
};

export interface PaginationMeta {
  page: number;
  page_size: number;
  total: number;
}

// ─── Campaign ────────────────────────────────────────────────────────────────────

export interface CampaignOwnerResponse {
  id: string;
  full_name: string;
  email: string;
}

export interface CampaignFunnelCounts {
  enrolled: number;
  in_progress: number;
  replied: number;
  meeting_booked: number;
  completed: number;
  opted_out: number;
  bounced: number;
}

export interface CampaignResponse {
  /** Null for a campaign created before audience rules existed (no send-time gate). */
  audience_rules?: AudienceRules | null;
  id: string;
  organization_id: string;
  owner: CampaignOwnerResponse | null;
  name: string;
  description: string | null;
  status: string;
  goal: string | null;
  target_industry: string | null;
  target_company_size: string | null;
  target_job_titles: string[] | null;
  value_proposition: string | null;
  daily_send_limit: number;
  timezone: string;
  send_days: string[];
  send_start_hour: number;
  send_end_hour: number;
  requires_approval: boolean;
  respect_send_window: boolean;
  /** When true, a reply the AI classifies as interested/meeting_requested
   * triggers the whole follow-up automatically (real calendar availability,
   * AI meeting proposal, sent) with no human approval. False leaves that
   * proposal as a DRAFT in the outbox instead. */
  autonomous_replies: boolean;
  /** UTC ISO instant; render it in `timezone`. */
  scheduled_start_at: string | null;
  sender_mailbox_id: string | null;
  max_retries: number;
  retry_delay_seconds: number;
  started_at: string | null;
  completed_at: string | null;
  enrolled_count: number;
  funnel: CampaignFunnelCounts | null;
  created_at: string;
  updated_at: string;
}

// `null` is meaningful on the optional fields, and distinct from omitting
// them: the update endpoint is a PATCH, so an omitted key keeps the stored
// value while an explicit null clears it.
export interface CreateCampaignRequest {
  name: string;
  description?: string | null;
  goal?: string | null;
  target_industry?: string | null;
  target_company_size?: string | null;
  target_job_titles?: string[] | null;
  value_proposition?: string | null;
  daily_send_limit?: number;
  timezone?: string;
  send_days?: string[];
  send_start_hour?: number;
  send_end_hour?: number;
  owner_id?: string | null;
  requires_approval?: boolean;
  respect_send_window?: boolean;
  autonomous_replies?: boolean;
  /** ISO-8601 with offset, second precision. */
  scheduled_start_at?: string | null;
  sender_mailbox_id?: string | null;
  max_retries?: number;
  retry_delay_seconds?: number;
}

export type UpdateCampaignRequest = Partial<CreateCampaignRequest>;

export interface CampaignsQuery {
  status?: string[];
  search?: string;
  page?: number;
  page_size?: number;
}

// ─── Sequence ────────────────────────────────────────────────────────────────────

export interface SequenceStepTemplateSummary {
  id: string;
  name: string;
  subject: string;
  total_sent: number;
  total_opened: number;
  total_replied: number;
  open_rate: number;
  reply_rate: number;
}

export interface SequenceStepCondition {
  skip_if?: string;
  only_if?: string;
}

export interface SequenceStepResponse {
  id: string;
  sequence_id: string;
  step_type: string;
  step_order: number;
  delay_days: number;
  delay_hours: number;
  delay_minutes: number;
  delay_seconds: number;
  /** The four delay components collapsed, for display. */
  delay_total_seconds: number;
  email_template_id: string | null;
  email_template: SequenceStepTemplateSummary | null;
  content_source: string;
  subject_override: string | null;
  body_override: string | null;
  condition: SequenceStepCondition | null;
  is_active: boolean;
}

export interface SequenceResponse {
  id: string;
  campaign_id: string;
  name: string;
  description: string | null;
  is_active: boolean;
  steps: SequenceStepResponse[];
  created_at: string;
}

export interface CreateSequenceRequest {
  name: string;
  description?: string;
  is_active?: boolean;
}

export type UpdateSequenceRequest = Partial<CreateSequenceRequest>;

export interface CreateSequenceStepRequest {
  step_type: StepType;
  step_order: number;
  delay_days?: number;
  delay_hours?: number;
  delay_minutes?: number;
  delay_seconds?: number;
  email_template_id?: string;
  content_source?: ContentSource;
  subject_override?: string;
  body_override?: string;
  condition?: SequenceStepCondition;
  is_active?: boolean;
}

export type UpdateSequenceStepRequest = Partial<CreateSequenceStepRequest>;

// ─── Enrollment ──────────────────────────────────────────────────────────────────

export interface EnrollLeadRequest {
  lead_id: string;
  sequence_id?: string;
}

export interface BulkEnrollRequest {
  lead_ids: string[];
  sequence_id?: string;
}

export interface EnrollByFilterRequest {
  sequence_id?: string;
  search?: string;
  status?: string[];
  source?: string[];
  owner_id?: string[];
  tag?: string[];
  country?: string;
  industry?: string;
  company?: string;
  favorite?: boolean;
  archived?: boolean;
  lead_score_min?: number;
  lead_score_max?: number;
  priority_min?: number;
  priority_max?: number;
  created_from?: string;
  created_to?: string;
  updated_from?: string;
  updated_to?: string;
}

export interface BulkEnrollResponse {
  requested_count: number;
  enrolled_count: number;
  skipped_count: number;
  errors: string[];
}

// ─── Audience enrollment (pre-flight) ────────────────────────────────────────────

/** Who may receive a campaign's email. Mirrors app/services/campaigns/audience_rules.py. */
export interface AudienceRules {
  require_verified: boolean;
  allow_catch_all: boolean;
  max_verification_age_days: number;
  skip_active_elsewhere: boolean;
  recent_contact_days: number;
  skip_role_addresses: boolean;
}

export const DEFAULT_AUDIENCE_RULES: AudienceRules = {
  require_verified: true,
  allow_catch_all: false,
  max_verification_age_days: 30,
  skip_active_elsewhere: true,
  recent_contact_days: 30,
  skip_role_addresses: true,
};

export type AudienceSource = "ids" | "filter" | "list" | "segment";

export interface AudienceSourceRequest {
  source: AudienceSource;
  source_id?: string;
  lead_ids?: string[];
  filters?: EnrollByFilterRequest;
  rules?: Partial<AudienceRules>;
}

export interface EnrollAudienceRequest extends AudienceSourceRequest {
  sequence_id?: string;
}

export interface PreflightLeadSample {
  lead_id: string;
  full_name: string;
  email: string | null;
}

export interface PreflightReasonCount {
  reason: string;
  label: string;
  count: number;
  samples: PreflightLeadSample[];
}

export interface PreflightResponse {
  total_selected: number;
  ready_count: number;
  excluded_count: number;
  excluded: PreflightReasonCount[];
  needs_verification_lead_ids: string[];
  contacts_without_lead: number;
  rules: AudienceRules;
}

export interface EnrollAudienceResponse extends BulkEnrollResponse {
  preflight: PreflightResponse;
}

export interface ResumeHeldResponse {
  resumed_count: number;
  still_held_count: number;
}

export interface CampaignLeadLeadSummary {
  id: string;
  full_name: string;
  email: string | null;
  company_name: string | null;
  status: string;
}

export interface CampaignLeadResponse {
  id: string;
  campaign_id: string;
  campaign_name: string | null;
  lead: CampaignLeadLeadSummary | null;
  sequence_id: string | null;
  status: string;
  current_step_order: number;
  next_step_id: string | null;
  next_step_type: string | null;
  next_action_at: string | null;
  enrolled_at: string;
  completed_at: string | null;
  opted_out_at: string | null;
  /** Why the scheduler last stopped on this lead; "Held: ..." = verification gate. */
  last_error?: string | null;
  /** Mailbox this lead is pinned to: set on its first email, never changed. */
  assigned_mailbox_id?: string | null;
}

// ─── Mailbox pool + launch checklist (M4) ──────────────────────────────────────

export interface CampaignMailboxEntry {
  mailbox_id: string;
  /** Relative share of new leads, 1-10. */
  weight: number;
}

export interface CampaignMailboxPoolRequest {
  mailboxes: CampaignMailboxEntry[];
}

export interface CampaignMailboxResponse {
  mailbox_id: string;
  name: string;
  email_address: string | null;
  weight: number;
  is_active: boolean;
  /** Today's allowance: the mailbox's limit, lowered by ramp-up. */
  daily_limit: number;
  ramp_up_daily_cap: number | null;
  sent_today: number;
  remaining_today: number;
  assigned_leads: number;
}

/** `pool` = mailboxes chosen for this campaign; `campaign_mailbox` = the older
 * single sending mailbox; `default` = nothing chosen, the org default sends. */
export type CampaignMailboxPoolSource = "pool" | "campaign_mailbox" | "default";

export interface CampaignMailboxPoolResponse {
  source: CampaignMailboxPoolSource;
  mailboxes: CampaignMailboxResponse[];
}

export interface LaunchChecklistItem {
  key: "mailboxes" | "opt_out_line" | "enrolled_leads" | string;
  label: string;
  passed: boolean;
  detail: string;
}

export interface LaunchChecklistResponse {
  ready: boolean;
  items: LaunchChecklistItem[];
}

export interface CampaignLeadsQuery {
  status?: string[];
  page?: number;
  page_size?: number;
}

// ─── Dashboard ───────────────────────────────────────────────────────────────────

export type CampaignStepRunCounts = Record<CampaignStepRunStatus, number>;

export interface CampaignDashboardResponse {
  campaign_id: string;
  status: string;
  funnel: CampaignFunnelCounts;
  total_enrolled: number;
  emails_sent: number;
  open_rate: number;
  reply_rate: number;
  meeting_rate: number;
  step_runs: CampaignStepRunCounts;
  scheduled_start_at: string | null;
  next_action_at: string | null;
  last_activity_at: string | null;
  /** True only while a step is mid-flight (processing / AI / sending). */
  is_running: boolean;
  /** M5: the funnel split by the mailbox each lead is pinned to, and by step. */
  by_mailbox?: CampaignMailboxFunnelRow[];
  by_step?: CampaignStepFunnelRow[];
  /** Set when the bounce guard paused the campaign; cleared on resume. */
  auto_paused?: CampaignAutoPause | null;
}

export interface CampaignMailboxFunnelRow {
  /** null = leads not emailed yet. */
  mailbox_id: string | null;
  mailbox_label: string;
  enrolled: number;
  sent: number;
  opened: number;
  replied: number;
  interested: number;
  meeting_booked: number;
  bounced: number;
  unsubscribed: number;
}

export interface CampaignStepFunnelRow {
  step_id: string;
  step_order: number;
  sent: number;
  opened: number;
  replied: number;
  bounced: number;
  unsubscribed: number;
}

export interface CampaignAutoPause {
  reason: string;
  at: string;
  /** Where the bounced leads came from, e.g. "csv_import (3), apollo (1)". */
  lead_sources: string;
}

// ─── Monitoring ──────────────────────────────────────────────────────────────────

export interface CampaignStepRunLeadSummary {
  id: string;
  full_name: string;
  email: string | null;
  company_name: string | null;
}

export interface CampaignStepRunResponse {
  id: string;
  campaign_id: string;
  campaign_lead_id: string;
  lead: CampaignStepRunLeadSummary | null;
  sequence_step_id: string;
  step_order: number;
  step_type: string;
  status: string;
  scheduled_at: string | null;
  started_at: string | null;
  generated_at: string | null;
  sent_at: string | null;
  ai_job_id: string | null;
  ai_status: string | null;
  email_id: string | null;
  email_status: string | null;
  email_subject: string | null;
  sender_mailbox_id: string | null;
  retry_count: number;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface CampaignActivityQuery {
  status?: string[];
  page?: number;
  page_size?: number;
}
