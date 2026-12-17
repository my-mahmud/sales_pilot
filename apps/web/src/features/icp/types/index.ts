/** Enrichment + ICP scoring (CRM Phase 3). Mirrors apps/api/app/schemas/icp.py. */

export type IcpRecordType = "lead" | "contact";
export type JobMode = "enrich" | "score";
export type ModelOrder = "jev_then_llm" | "llm_only" | "jev_only";
export type Band = "A" | "B" | "C" | "D";

export type CriterionType =
  | "industry"
  | "company_size"
  | "revenue"
  | "geography"
  | "seniority"
  | "department"
  | "job_title"
  | "technology"
  | "email_quality"
  | "custom_field"
  | "ai_question";

export const CRITERION_TYPE_LABELS: Record<CriterionType, string> = {
  industry: "Industry",
  company_size: "Company size (employees)",
  revenue: "Annual revenue",
  geography: "Country",
  seniority: "Seniority",
  department: "Department",
  job_title: "Job title keywords",
  technology: "Technology",
  email_quality: "Email quality",
  custom_field: "Custom field",
  ai_question: "AI question",
};

export const CRITERION_TYPE_HINTS: Record<CriterionType, string> = {
  industry: "Matches the company's industry against your list.",
  company_size: "Employee count range. Up to 25% outside the range earns partial credit.",
  revenue: "Annual revenue range (USD).",
  geography: "Country of the company (or the record if the company has none).",
  seniority: "Seniority from the job title (set automatically, or manually).",
  department: "Department from the job title.",
  job_title: "Keywords that should (or shouldn't) appear in the job title.",
  technology: "Technologies found by research on the company.",
  email_quality: "Uses the email verification result.",
  custom_field: "A value from the record's custom fields.",
  ai_question: "A yes/partly/no question the AI answers from research. Use for fuzzy fit.",
};

export const SENIORITY_LABELS: Record<string, string> = {
  owner: "Owner / founder",
  c_level: "C-level",
  vp: "VP",
  head: "Head of",
  director: "Director",
  manager: "Manager",
  senior: "Senior IC",
  entry: "Entry / IC",
  intern: "Intern",
};

export const DEPARTMENT_LABELS: Record<string, string> = {
  executive: "Executive",
  engineering: "Engineering",
  product: "Product",
  sales: "Sales",
  marketing: "Marketing",
  operations: "Operations",
  finance: "Finance",
  hr: "HR",
  it: "IT",
  legal: "Legal",
  support: "Support",
  other: "Other",
};

export const EMAIL_QUALITY_OPTIONS = ["valid", "catch_all", "risky", "unknown"] as const;

export const MODEL_ORDER_LABELS: Record<ModelOrder, string> = {
  jev_then_llm: "Jev first, LLM if Jev is unavailable",
  llm_only: "LLM only",
  jev_only: "Jev only",
};

export const RESULT_LABELS: Record<string, string> = {
  match: "Match",
  partial: "Partial",
  no_match: "No match",
  unknown: "Unknown",
  skipped: "Skipped",
};

export const SOURCE_TYPE_LABELS: Record<string, string> = {
  manual_verified: "Entered by a person",
  provider: "Provider",
  rule: "Rule",
  ai_inferred: "AI research",
};

export const ENRICHMENT_STATUS_LABELS: Record<string, string> = {
  completed: "Enriched",
  partial: "Partly enriched",
  failed: "Enrichment failed",
  processing: "Enriching",
};

export const PROBLEM_LABELS: Record<string, string> = {
  no_company: "No company could be found or created",
  research_failed: "Company research failed",
  website_unavailable: "The company website could not be read",
  seniority_unknown: "Seniority could not be worked out from the title",
};

export interface CriterionRule {
  mode?: "any" | "all" | "none";
  values?: string[];
  min?: number | null;
  max?: number | null;
  accept?: string[];
  key?: string;
  op?: "any" | "range";
  question?: string;
}

export interface Criterion {
  id?: string | null;
  type: CriterionType;
  label?: string | null;
  weight: number;
  must_have: boolean;
  rule: CriterionRule;
}

export interface Bands {
  A: number;
  B: number;
  C: number;
}

export interface IcpProfile {
  id: string;
  name: string;
  description: string | null;
  ideal_text: string | null;
  criteria: Criterion[];
  bands: Bands;
  is_default: boolean;
  status: "active" | "archived";
  version: number;
  scored_records: number;
  average_score: number | null;
  created_at: string;
  updated_at: string;
}

export interface ProfilePayload {
  name: string;
  description?: string | null;
  ideal_text?: string | null;
  criteria: Criterion[];
  bands?: Bands | null;
  is_default?: boolean;
}

export interface ProfileSaveResult {
  profile: IcpProfile;
  version_changed: boolean;
  records_to_rescore: number;
}

export interface CriterionResult {
  criterion_id: string;
  type: CriterionType;
  label: string;
  weight: number;
  must_have: boolean;
  result: "match" | "partial" | "no_match" | "unknown" | "skipped";
  value: number | null;
  evidence: string | null;
  source: "rule" | "jev" | "llm" | "cache" | string;
  confidence: number | null;
  probabilities: Record<string, number> | null;
  low_confidence: boolean;
  reason: string | null;
}

export interface PreviewRow {
  record_id: string;
  name: string | null;
  company_name: string | null;
  score: number | null;
  band: Band | null;
  coverage: number;
  disqualified: boolean;
  status: string;
  saved_score: number | null;
  breakdown: CriterionResult[];
}

export interface IcpScore {
  profile_id: string;
  profile_name: string;
  is_default: boolean;
  profile_version: number;
  current_version: number;
  stale: boolean;
  score: number | null;
  band: Band | null;
  coverage: number;
  disqualified: boolean;
  status: "scored" | "insufficient_data" | "disqualified" | string;
  breakdown: CriterionResult[];
  models_used: string[] | null;
  cost_usd: number;
  scored_at: string;
}

export interface IcpSettings {
  auto_score_new: boolean;
  ai_on_new: boolean;
  model_order: ModelOrder;
  monthly_budget_usd: number | null;
  spent_this_month_usd: number;
  jev_configured: boolean;
  jev_key_source: "organization" | "environment" | null;
  jev_base_url: string | null;
  jev_model: string;
  jev_last_test_at: string | null;
  jev_last_test_ok: boolean | null;
  jev_last_test_error: string | null;
  llm_model: string;
}

export interface IcpSettingsPayload {
  auto_score_new?: boolean;
  ai_on_new?: boolean;
  model_order?: ModelOrder;
  monthly_budget_usd?: number | null;
  clear_monthly_budget?: boolean;
  jev_api_key?: string;
  jev_base_url?: string;
  jev_model?: string;
}

export interface IcpUsageLine {
  month: string;
  model: string;
  answers: number;
  errors: number;
  input_tokens: number;
  cost_usd: number;
}

export interface EnrichOptions {
  profile_ids: string[];
  mode: JobMode;
  force_research: boolean;
  include_ai: boolean;
}

export interface EnrichmentEstimate {
  records: number;
  companies: number;
  records_without_company: number;
  fresh_research: number;
  research_calls: number;
  ai_questions: number;
  ai_questions_cached: number;
  ai_questions_to_ask: number;
  cost: { research_usd: number; scoring_jev_usd: number; scoring_llm_usd: number };
  jev_configured: boolean;
  model_order: ModelOrder;
  monthly_budget_usd: number | null;
  spent_this_month_usd: number;
}

export type JobStatus = "queued" | "processing" | "completed" | "partial" | "failed" | "cancelled";

export interface EnrichmentJob {
  id: string;
  mode: JobMode;
  source: string;
  target_type: IcpRecordType;
  profile_ids: string[];
  options: Record<string, unknown>;
  status: JobStatus;
  total: number;
  processed: number;
  counts: Record<string, number>;
  cost_usd: number;
  retry_of_job_id: string | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface EnrichmentJobItem {
  record_id: string;
  position: number;
  status: string;
  detail: Record<string, unknown> | null;
  error_message: string | null;
}

export interface FieldProvenance {
  field: string;
  value: unknown;
  source_type: string;
  provider: string | null;
  source_url: string | null;
  confidence: number | null;
  retrieved_at: string;
}

export interface EnrichmentView {
  record_type: string;
  record_id: string;
  enrichment_status: string | null;
  enriched_at: string | null;
  company_id: string | null;
  company_name: string | null;
  fields: FieldProvenance[];
  company_fields: FieldProvenance[];
  research: Record<string, unknown> | null;
  sources: { url: string; kind: string; fetched_at: string; used_for: string[] | null }[];
  open_conflicts: number;
}

export interface FieldConflict {
  id: string;
  record_type: string;
  record_id: string;
  record_label: string | null;
  field: string;
  current_value: unknown;
  current_source: string;
  incoming_value: unknown;
  incoming_source: string;
  incoming_provider: string | null;
  status: "open" | "accepted" | "rejected";
  created_at: string;
  resolved_at: string | null;
}

export const TERMINAL_JOB_STATUSES: JobStatus[] = ["completed", "partial", "failed", "cancelled"];

export function formatUsd(value: number): string {
  if (value === 0) return "$0";
  if (value < 0.01) return `<$0.01`;
  return `$${value.toFixed(2)}`;
}

export function formatFieldValue(value: unknown): string {
  if (value == null || value === "") return "—";
  if (Array.isArray(value)) return value.join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}
