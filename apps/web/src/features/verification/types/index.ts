/** Email verification (CRM Phase 2). Mirrors apps/api/app/schemas/verification.py. */

export type ProviderName = "internal" | "reacher" | "zerobounce" | "neverbounce" | "hunter";
export type ExternalProviderName = Exclude<ProviderName, "internal">;
export type StopRule = "stop_on_definitive" | "stop_on_fail" | "run_all";
export type PipelineMode = "default" | "single" | "custom";
export type VerificationStatus = "valid" | "invalid" | "risky" | "catch_all" | "unknown" | "error" | "pending";
export type StepOutcome = "pass" | "fail" | "warn" | "inconclusive" | "error" | "skipped";

export const EXTERNAL_PROVIDERS: ExternalProviderName[] = ["reacher", "zerobounce", "neverbounce", "hunter"];

export const STOP_RULE_LABELS: Record<StopRule, string> = {
  stop_on_definitive: "Stop at the first clear answer",
  stop_on_fail: "Stop at the first failure",
  run_all: "Run every step",
};

export const STOP_RULE_HINTS: Record<StopRule, string> = {
  stop_on_definitive: "Cheapest. Later providers only see emails the earlier ones couldn't decide.",
  stop_on_fail: "Strict gate: the email must pass each provider in turn.",
  run_all: "Every provider checks every email. Most expensive; good for comparing providers.",
};

export const STATUS_LABELS: Record<VerificationStatus | "unverified", string> = {
  valid: "Valid",
  invalid: "Invalid",
  risky: "Risky",
  catch_all: "Catch-all",
  unknown: "Unknown",
  error: "Error",
  pending: "Checking",
  unverified: "Not verified",
};

export const SKIP_REASON_LABELS: Record<string, string> = {
  stopped_early: "Skipped: an earlier step gave a clear answer",
  internal_invalid: "Skipped: basic checks already failed",
  quota_reached: "Skipped: credit quota reached",
  provider_unavailable: "Skipped: provider not available",
  cancelled: "Skipped: job cancelled",
};

export interface PipelineRequest {
  mode: PipelineMode;
  steps: ExternalProviderName[];
  stop_rule?: StopRule | null;
  force?: boolean;
}

export interface ResolvedPipeline {
  mode: PipelineMode;
  steps: ExternalProviderName[];
  stop_rule: StopRule;
  force: boolean;
  dropped: ExternalProviderName[];
}

export interface ProviderStatus {
  name: ProviderName;
  label: string;
  kind: "built_in" | "self_hosted" | "paid";
  description: string;
  needs_api_key: boolean;
  needs_base_url: boolean;
  configured: boolean;
  enabled: boolean;
  available: boolean;
  credential_source: "organization" | "environment" | null;
  has_org_api_key: boolean;
  base_url: string | null;
  monthly_quota: number | null;
  cost_per_check: number | null;
  used_this_month: number;
  quota_remaining: number | null;
  last_test_at: string | null;
  last_test_ok: boolean | null;
  last_test_message: string | null;
  last_credits: number | null;
}

export interface ProviderUpdatePayload {
  enabled?: boolean;
  api_key?: string;
  base_url?: string;
  monthly_quota?: number;
  clear_monthly_quota?: boolean;
  cost_per_check?: number;
}

export interface ProviderTestResult {
  ok: boolean;
  message: string;
  credits: number | null;
}

export interface VerificationSettings {
  default_steps: ExternalProviderName[];
  default_stop_rule: StopRule;
  freshness_days: number;
  allow_custom_pipeline: boolean;
}

export interface EstimateLine {
  provider: ExternalProviderName;
  label: string;
  kind: string;
  to_check: number;
  cached: number;
  worst_case_credits: number;
  credits_left: number | null;
  quota_remaining: number | null;
  warning: string | null;
}

export interface Estimate {
  emails: number;
  no_email: number;
  pipeline: ResolvedPipeline;
  providers: EstimateLine[];
}

export interface VerificationStep {
  step_index: number;
  provider: ProviderName;
  label: string;
  outcome: StepOutcome;
  status: VerificationStatus | null;
  provider_status: string | null;
  sub_status: string | null;
  flags: Record<string, unknown> | null;
  latency_ms: number | null;
  credits_used: number;
  cached: boolean;
  skip_reason: string | null;
  error_message: string | null;
  checked_at: string | null;
}

export interface VerificationRun {
  id: string;
  email: string;
  contact_id: string | null;
  lead_id: string | null;
  job_id: string | null;
  source: "single" | "bulk";
  status: "queued" | "running" | "completed" | "failed";
  pipeline: ResolvedPipeline;
  final_status: VerificationStatus | null;
  decided_by: ProviderName | null;
  conflict: boolean;
  credits_total: number;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  steps: VerificationStep[];
}

export interface VerificationSummary {
  email: string | null;
  status: VerificationStatus | null;
  verified_at: string | null;
  verified_by: ProviderName | null;
  latest_run: VerificationRun | null;
  history: VerificationRun[];
}

export interface VerificationJob {
  id: string;
  target_type: "lead" | "contact";
  status: "queued" | "processing" | "completed" | "cancelled" | "failed";
  total: number;
  processed: number;
  skipped_no_email: number;
  counts: Partial<Record<VerificationStatus, number>>;
  credits: Partial<Record<ExternalProviderName, number>>;
  pipeline: ResolvedPipeline;
  stop_reason: string | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface UsageLine {
  month: string;
  provider: ProviderName;
  label: string;
  checks: number;
  cached: number;
  credits: number;
  estimated_cost: number | null;
  by_status: Record<string, number>;
}

export type VerificationTarget = "lead" | "contact";
