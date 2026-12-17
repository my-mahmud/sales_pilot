/** CRM Phase 4: timeline, company relationships, duplicates, merges, audit, jobs. */

export interface TimelineActivity {
  id: string;
  activity_type: string;
  summary: string | null;
  actor_id: string | null;
  actor_name: string | null;
  /** "user" when a person did it, otherwise "system". */
  source: "user" | "system";
  lead_id: string | null;
  company_id: string | null;
  contact_id: string | null;
  /** The email, meeting, job, note... this event links to. */
  entity_type: string | null;
  entity_id: string | null;
  body: string | null;
  metadata: Record<string, unknown> | null;
  occurred_at: string;
}

export type TimelineScope = { kind: "contact"; id: string } | { kind: "company"; id: string };

export type CallOutcome = "connected" | "voicemail" | "no_answer" | "busy" | "wrong_number" | "other";

export const CALL_OUTCOME_LABELS: Record<CallOutcome, string> = {
  connected: "Connected",
  voicemail: "Left voicemail",
  no_answer: "No answer",
  busy: "Busy",
  wrong_number: "Wrong number",
  other: "Other",
};

export interface ActivityCreatePayload {
  type: "note" | "call";
  content: string;
  occurred_at?: string;
  call?: { direction: "outbound" | "inbound"; outcome: CallOutcome; duration_minutes?: number | null };
  idempotency_key?: string;
}

export type RelationshipType =
  | "employee"
  | "former_employee"
  | "contractor"
  | "advisor"
  | "board_member"
  | "partner"
  | "other";

export const RELATIONSHIP_TYPE_LABELS: Record<RelationshipType, string> = {
  employee: "Employee",
  former_employee: "Former employee",
  contractor: "Contractor",
  advisor: "Advisor",
  board_member: "Board member",
  partner: "Partner",
  other: "Other",
};

export interface Relationship {
  id: string;
  contact_id: string;
  company_id: string;
  relationship_type: RelationshipType;
  title: string | null;
  is_primary: boolean;
  is_current: boolean;
  started_at: string | null;
  ended_at: string | null;
  created_at: string;
  company: { id: string; name: string; domain: string | null; industry: string | null } | null;
  contact: {
    id: string;
    full_name: string;
    email: string | null;
    job_title: string | null;
    lifecycle_status: string;
    email_verification_status: string | null;
    archived_at: string | null;
  } | null;
}

export interface RelationshipCreatePayload {
  contact_id?: string;
  company_id?: string;
  relationship_type?: RelationshipType;
  title?: string | null;
  is_primary?: boolean;
}

export interface RelationshipUpdatePayload {
  relationship_type?: RelationshipType;
  title?: string | null;
  is_primary?: boolean;
}

export interface DuplicateContactSummary {
  id: string;
  full_name: string;
  first_name: string | null;
  last_name: string | null;
  email: string | null;
  phone: string | null;
  job_title: string | null;
  company_name: string | null;
  lifecycle_status: string;
  source: string | null;
  lead_count: number;
  activity_count: number;
  created_at: string;
  archived_at: string | null;
  fields: Record<string, unknown>;
}

export interface DuplicateCandidate {
  id: string;
  signal: "phone" | "name_company" | "name_email_domain" | string;
  score: number;
  evidence: Record<string, unknown> | null;
  status: "open" | "merged" | "dismissed";
  resolved_at: string | null;
  created_at: string;
  record_a: DuplicateContactSummary | null;
  record_b: DuplicateContactSummary | null;
}

export const DUPLICATE_SIGNAL_LABELS: Record<string, string> = {
  phone: "Same phone number",
  name_company: "Same name at the same company",
  name_email_domain: "Same name and work email domain",
};

/** Fields a person can pick between when merging (same list as the API). */
export const MERGE_FIELDS: { key: string; label: string }[] = [
  { key: "first_name", label: "First name" },
  { key: "last_name", label: "Last name" },
  { key: "email", label: "Email" },
  { key: "phone", label: "Phone" },
  { key: "job_title", label: "Job title" },
  { key: "department", label: "Department" },
  { key: "seniority", label: "Seniority" },
  { key: "company_id", label: "Primary company" },
  { key: "linkedin_url", label: "LinkedIn" },
  { key: "country", label: "Country" },
  { key: "timezone", label: "Time zone" },
  { key: "lifecycle_status", label: "Lifecycle" },
  { key: "owner_id", label: "Owner" },
  { key: "is_decision_maker", label: "Decision maker" },
];

export interface MergeRecord {
  id: string;
  survivor_id: string;
  merged_id: string;
  moved_counts: Record<string, number>;
  field_choices: Record<string, string> | null;
  merged_by: string | null;
  merged_by_name: string | null;
  merged_at: string;
  reverted_at: string | null;
  merged_name: string | null;
}

export interface MergePayload {
  merge_ids: string[];
  field_choices: Record<string, string>;
  duplicate_candidate_id?: string;
}

export interface AuditEntry {
  id: string;
  action: string;
  actor_id: string | null;
  actor_email: string | null;
  changes: Record<string, unknown> | null;
  created_at: string;
}

export interface CrmJob {
  id: string;
  job_type: string;
  status: "queued" | "processing" | "completed" | "failed";
  total: number;
  processed: number;
  result: Record<string, unknown> | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface Paged<T> {
  items: T[];
  total: number;
}
