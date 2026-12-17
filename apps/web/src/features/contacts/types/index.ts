export type ContactLifecycleStatus = "new" | "active" | "qualified" | "disqualified" | "customer";

export const CONTACT_LIFECYCLE_CHOICES: ContactLifecycleStatus[] = [
  "new",
  "active",
  "qualified",
  "disqualified",
  "customer",
];

export const CONTACT_LIFECYCLE_LABELS: Record<ContactLifecycleStatus, string> = {
  new: "New",
  active: "Active",
  qualified: "Qualified",
  disqualified: "Disqualified",
  customer: "Customer",
};

export const CONTACT_SOURCE_LABELS: Record<string, string> = {
  manual: "Manual",
  csv_import: "CSV import",
  google_sheet: "Google Sheet",
  api: "API",
  lead_backfill: "From leads",
};

export interface ContactResponse {
  id: string;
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
  department: string | null;
  seniority: string | null;
  icp_score: number | null;
  icp_band: string | null;
  icp_profile_id: string | null;
  enrichment_status: string | null;
  enriched_at: string | null;
  linkedin_url: string | null;
  twitter_handle: string | null;
  country: string | null;
  timezone: string | null;
  is_decision_maker: boolean | null;
  lifecycle_status: ContactLifecycleStatus;
  company: { id: string; name: string } | null;
  owner: { id: string; full_name: string; email: string } | null;
  source: string | null;
  source_ref: string | null;
  import_job_id: string | null;
  lead_count: number;
  last_activity_at: string | null;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ContactPayload {
  first_name?: string | null;
  last_name?: string | null;
  email?: string | null;
  phone?: string | null;
  job_title?: string | null;
  department?: string | null;
  seniority?: string | null;
  linkedin_url?: string | null;
  country?: string | null;
  is_decision_maker?: boolean | null;
  company_id?: string | null;
  owner_id?: string | null;
  lifecycle_status?: ContactLifecycleStatus;
}

export type ContactSortField =
  | "created_at"
  | "updated_at"
  | "first_name"
  | "last_name"
  | "email"
  | "lifecycle_status"
  | "icp_score"
  | "last_activity_at";

export interface ContactsQuery {
  search?: string;
  lifecycle_status?: string[];
  source?: string[];
  company_id?: string;
  /** valid, invalid, risky, catch_all, unknown, error, unverified */
  verification_status?: string[];
  icp_profile_id?: string;
  icp_band?: string[];
  seniority?: string[];
  department?: string[];
  enrichment_status?: string[];
  owner_id?: string;
  job_title?: string;
  /** false = B2C contacts without a company */
  has_company?: boolean;
  list_id?: string;
  ids?: string[];
  archived?: boolean;
  sort_by?: ContactSortField;
  sort_desc?: boolean;
  page?: number;
  page_size?: number;
}

export interface PaginationMeta {
  page: number;
  page_size: number;
  total: number;
}
