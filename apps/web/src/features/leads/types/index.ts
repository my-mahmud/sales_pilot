import type { AIJobResponse } from "@/features/ai/types";

// Mirrors the backend's app/schemas/leads.py exactly (snake_case, same field names).

// RESEARCHING / RESEARCH_DONE / EMAIL_GENERATED were reserved on the backend
// LeadStatusEnum for the AI Research and Email Generation modules; OPENED /
// BOUNCED / UNSUBSCRIBED for Email Sending & Tracking; REPLIED / UNQUALIFIED
// for the Inbox module — all now write these statuses, so they're included here too.
export const LEAD_STATUS_CHOICES = [
  "new", "researching", "research_done", "email_generated", "contacted", "opened", "replied", "qualified",
  "interested", "unqualified", "demo_scheduled", "proposal", "negotiation", "won", "lost", "bounced", "unsubscribed",
] as const;
export type LeadStatus = (typeof LEAD_STATUS_CHOICES)[number];

export const LEAD_STATUS_LABELS: Record<LeadStatus, string> = {
  new: "New",
  researching: "Researching",
  research_done: "Research Complete",
  email_generated: "Email Generated",
  contacted: "Contacted",
  opened: "Opened",
  replied: "Replied",
  qualified: "Qualified",
  interested: "Interested",
  unqualified: "Unqualified",
  demo_scheduled: "Meeting Scheduled",
  proposal: "Proposal Sent",
  negotiation: "Negotiation",
  won: "Won",
  lost: "Lost",
  bounced: "Bounced",
  unsubscribed: "Unsubscribed",
};

export const LEAD_SOURCE_CHOICES = [
  "website", "manual", "csv_import", "referral", "linkedin", "apollo",
  "google_maps", "facebook", "cold_email", "advertisement", "api", "custom",
] as const;
export type LeadSource = (typeof LEAD_SOURCE_CHOICES)[number];

export const LEAD_SOURCE_LABELS: Record<LeadSource, string> = {
  website: "Website",
  manual: "Manual",
  csv_import: "CSV Import",
  referral: "Referral",
  linkedin: "LinkedIn",
  apollo: "Apollo",
  google_maps: "Google Maps",
  facebook: "Facebook",
  cold_email: "Cold Email",
  advertisement: "Advertisement",
  api: "API",
  custom: "Custom",
};

export const COMPANY_SIZE_CHOICES = ["1", "2-10", "11-50", "51-200", "201-1000", "1001-5000", "5000+"] as const;
export type LeadCompanySize = (typeof COMPANY_SIZE_CHOICES)[number];

export interface LeadAddress {
  line1?: string | null;
  line2?: string | null;
  postal_code?: string | null;
}

export interface TagResponse {
  id: string;
  name: string;
  color: string | null;
}

export interface LeadOwnerResponse {
  id: string;
  full_name: string;
  email: string;
  avatar_url: string | null;
}

export interface LeadResponse {
  id: string;
  organization_id: string;
  first_name: string | null;
  last_name: string | null;
  full_name: string;
  email: string | null;
  /** Latest email verification verdict (null = never verified). */
  email_verification_status: string | null;
  email_verified_at: string | null;
  email_verified_by: string | null;
  phone: string | null;
  job_title: string | null;
  /** Set from the job title by rules, or by a person. */
  seniority: string | null;
  department: string | null;
  /** Score against the default ICP profile (or the best one scored). */
  icp_score: number | null;
  icp_band: string | null;
  icp_profile_id: string | null;
  enrichment_status: string | null;
  enriched_at: string | null;
  company_name: string | null;
  website: string | null;
  industry: string | null;
  source: string | null;
  status: string;
  priority: number;
  country: string | null;
  state: string | null;
  city: string | null;
  address: LeadAddress | null;
  linkedin_url: string | null;
  twitter_url: string | null;
  company_size: string | null;
  revenue: number | null;
  employee_count: number | null;
  owner: LeadOwnerResponse | null;
  tags: TagResponse[];
  description: string | null;
  lead_score: number | null;
  notes_count: number;
  attachments_count: number;
  activities_count: number;
  is_favorite: boolean;
  is_archived: boolean;
  created_by: string | null;
  updated_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface LeadCreateRequest {
  first_name?: string;
  last_name?: string;
  email?: string;
  phone?: string;
  job_title?: string;
  seniority?: string | null;
  department?: string | null;
  company_name?: string;
  website?: string;
  industry?: string;
  source?: string;
  status?: string;
  priority?: number;
  country?: string;
  state?: string;
  city?: string;
  address?: LeadAddress;
  linkedin_url?: string;
  twitter_url?: string;
  company_size?: string;
  revenue?: number;
  employee_count?: number;
  owner_id?: string;
  tags?: string[];
  description?: string;
  lead_score?: number;
}

export interface LeadUpdateRequest extends Partial<LeadCreateRequest> {
  is_favorite?: boolean;
  is_archived?: boolean;
}

export interface LeadsQuery {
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
  /** valid, invalid, risky, catch_all, unknown, error, unverified */
  verification_status?: string[];
  /** ICP filters apply to this profile; omitted = the record's primary score. */
  icp_profile_id?: string;
  icp_score_min?: number;
  icp_score_max?: number;
  /** A, B, C, D, none */
  icp_band?: string[];
  /** Seniority levels, or "unknown" */
  seniority?: string[];
  department?: string[];
  /** completed, partial, failed, not_enriched */
  enrichment_status?: string[];
  sort_by?: "name" | "company" | "lead_score" | "status" | "created_at" | "updated_at" | "priority" | "icp_score";
  sort_desc?: boolean;
  page?: number;
  page_size?: number;
}

export interface PaginationMeta {
  page: number;
  page_size: number;
  total: number;
}

export interface NoteResponse {
  id: string;
  lead_id: string;
  author_id: string | null;
  author_name: string | null;
  content: string;
  is_pinned: boolean;
  created_at: string;
  updated_at: string;
}

export interface AttachmentResponse {
  id: string;
  lead_id: string;
  filename: string;
  file_url: string;
  file_size: number | null;
  mime_type: string | null;
  uploaded_by: string | null;
  uploaded_by_name: string | null;
  created_at: string;
}

export interface ActivityResponse {
  id: string;
  lead_id: string;
  actor_id: string | null;
  actor_name: string | null;
  activity_type: string;
  summary: string | null;
  metadata: Record<string, unknown> | null;
  occurred_at: string;
}

// ─── Research (AI -> Prospect Analysis) ─────────────────────────────────────────

export const BUYING_INTENT_CHOICES = ["high", "medium", "low"] as const;
export type BuyingIntent = (typeof BUYING_INTENT_CHOICES)[number];

export const BUYING_INTENT_LABELS: Record<BuyingIntent, string> = {
  high: "High",
  medium: "Medium",
  low: "Low",
};

export const DECISION_AUTHORITY_CHOICES = ["decision_maker", "influencer", "evaluator", "end_user"] as const;
export type DecisionAuthority = (typeof DECISION_AUTHORITY_CHOICES)[number];

export const DECISION_AUTHORITY_LABELS: Record<DecisionAuthority, string> = {
  decision_maker: "Decision Maker",
  influencer: "Influencer",
  evaluator: "Evaluator",
  end_user: "End User",
};

export interface ProspectAnalysisResponse {
  id: string;
  lead_id: string;
  ai_job_id: string | null;
  buying_intent: BuyingIntent | null;
  priority_score: number | null;
  recommended_approach: string | null;
  value_proposition: string | null;
  predicted_objections: string[] | null;
  likely_goals: string[] | null;
  decision_authority: DecisionAuthority | null;
  best_contact_time: string | null;
  analysed_at: string;
}

export interface LeadResearchStatusResponse {
  lead_id: string;
  lead_status: string;
  company_job: AIJobResponse | null;
  prospect_job: AIJobResponse | null;
}

export interface BulkLeadResearchRequest {
  lead_ids: string[];
}

export interface BulkResearchResponse {
  requested_count: number;
  queued_count: number;
  errors: string[];
}

// ─── Email Generation (AI -> Personalized Email + Human Review) ────────────────

export const EMAIL_TONE_CHOICES = ["friendly", "professional", "technical", "executive", "casual"] as const;
export type EmailTone = (typeof EMAIL_TONE_CHOICES)[number];

export const EMAIL_TONE_LABELS: Record<EmailTone, string> = {
  friendly: "Friendly",
  professional: "Professional",
  technical: "Technical",
  executive: "Executive",
  casual: "Casual",
};

export const EMAIL_TEMPLATE_TYPE_CHOICES = [
  "cold_outreach", "follow_up", "break_up", "linkedin", "meeting_request", "proposal", "custom",
] as const;
export type EmailTemplateType = (typeof EMAIL_TEMPLATE_TYPE_CHOICES)[number];

export const EMAIL_TEMPLATE_TYPE_LABELS: Record<EmailTemplateType, string> = {
  cold_outreach: "Cold Outreach",
  follow_up: "Follow Up",
  break_up: "Break Up",
  linkedin: "LinkedIn",
  meeting_request: "Meeting Request",
  proposal: "Proposal",
  custom: "Custom",
};

/** Shape of an `AIOutput.content_json` row where `output_type ===
 * "email_variant"` — one generated subject/body/reasoning candidate,
 * individually approvable. Matches `EmailGenerationService.finalize()`. */
export interface EmailVariantContent {
  subject: string;
  body_html: string;
  body_text?: string | null;
  reasoning?: string | null;
  template_type?: string;
  tone?: string;
}

export interface EmailResponse {
  id: string;
  lead_id: string;
  from_email: string;
  from_name: string | null;
  to_email: string;
  to_name: string | null;
  subject: string;
  body_html: string;
  body_text: string | null;
  current_status: string;
  ai_generated: boolean;
  personalization_data: Record<string, unknown> | null;
  scheduled_at: string | null;
  sent_at: string | null;
  created_at: string;
}

export interface ComposeEmailRequest {
  to_email?: string;
  to_name?: string;
  subject: string;
  body_html: string;
  body_text?: string;
  reply_to?: string;
  sender_mailbox_id?: string;
  template_id?: string;
  send_now?: boolean;
}

export interface GenerateEmailRequest {
  template_type: EmailTemplateType;
  tone: EmailTone;
  variant_count?: number;
  custom_instruction?: string;
}

export interface RegenerateEmailRequest {
  source_output_id: string;
  custom_instruction: string;
  template_type?: EmailTemplateType;
  tone?: EmailTone;
  variant_count?: number;
}

export interface ApproveEmailVariantRequest {
  edited_subject?: string;
  edited_body_html?: string;
  edited_body_text?: string;
  save_as_template?: boolean;
  template_name?: string;
  from_email: string;
  from_name?: string;
}

export interface BulkLeadEmailGenerationRequest {
  lead_ids: string[];
  template_type: EmailTemplateType;
  tone: EmailTone;
  variant_count?: number;
}

export interface BulkEmailGenerationResponse {
  requested_count: number;
  queued_count: number;
  errors: string[];
}

// ─── Email Sending (Communication -> Send Draft Email) ──────────────────────────

export interface ScheduleEmailRequest {
  scheduled_at: string;
}

export interface EmailPreviewResponse {
  subject: string;
  body_html: string;
  body_text: string | null;
  to_email: string;
  to_name: string | null;
  from_email: string;
  from_name: string | null;
}

export interface OutboxEmailResponse {
  id: string;
  lead_id: string;
  lead_full_name: string | null;
  lead_company_name: string | null;
  from_email: string;
  from_name: string | null;
  to_email: string;
  to_name: string | null;
  subject: string;
  current_status: string;
  ai_generated: boolean;
  send_error: string | null;
  send_retry_count: number;
  bounce_reason: string | null;
  scheduled_at: string | null;
  sent_at: string | null;
  created_at: string;
  /** The inbox thread this email belongs to, and where it came from. */
  conversation_id?: string | null;
  mailbox_id?: string | null;
  source?: "campaign" | "manual" | "manual_reply" | "external" | null;
  campaign_lead_id?: string | null;
}

// ─── Email Tracking (Communication -> Open/Click Tracking & Delivery Events) ────

export interface EmailEventResponse {
  id: string;
  email_id: string;
  event_type: string;
  occurred_at: string;
  provider: string | null;
  ip_address: string | null;
  user_agent: string | null;
  click_url: string | null;
  bounce_reason: string | null;
  metadata: Record<string, unknown> | null;
}

export interface EmailTimelineResponse {
  email_id: string;
  current_status: string;
  events: EmailEventResponse[];
}

export interface BulkSendRequest {
  lead_ids: string[];
}

export interface BulkSendResponse {
  requested_count: number;
  success_count: number;
  failed_count: number;
  errors: string[];
}

export type BulkActionType =
  | "delete" | "archive" | "restore" | "favorite" | "unfavorite"
  | "assign_owner" | "change_status" | "add_tags" | "remove_tags";

export interface BulkLeadActionRequest {
  lead_ids: string[];
  action: BulkActionType;
  owner_id?: string;
  status?: string;
  tags?: string[];
}

export interface BulkActionError {
  lead_id: string;
  message: string;
}

export interface BulkActionResponse {
  action: string;
  requested_count: number;
  success_count: number;
  failed_count: number;
  errors: BulkActionError[];
}

export interface ImportPreviewResponse {
  headers: string[];
  sample_rows: Record<string, string>[];
  suggested_mapping: Record<string, string>;
  total_rows: number;
  available_fields: string[];
}

export interface ImportFailedRow {
  row_number: number;
  errors: string[];
  data: Record<string, string>;
}

export interface ImportResultResponse {
  total_rows: number;
  successful_count: number;
  failed_count: number;
  duplicate_count: number;
  failed_rows: ImportFailedRow[];
}
