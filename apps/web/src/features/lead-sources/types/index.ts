export type ImportJobStatus = "queued" | "processing" | "completed" | "failed";
export type ImportRowOutcome = "created" | "skipped_duplicate" | "failed";

export interface LeadSourceResponse {
  id: string;
  name: string;
  source_type: "google_sheet";
  sheet_url: string;
  column_mapping: Record<string, string>;
  schedule_time: string;
  timezone: string;
  is_active: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  last_status: ImportJobStatus | null;
  last_error: string | null;
  consecutive_failures: number;
  created_at: string;
}

export interface LeadSourcePayload {
  name: string;
  sheet_url: string;
  column_mapping: Record<string, string>;
  schedule_time: string;
  timezone: string;
  is_active: boolean;
}

export interface SheetPreviewResponse {
  headers: string[];
  sample_rows: Record<string, string>[];
  suggested_mapping: Record<string, string>;
  total_rows: number;
  available_fields: string[];
}

export interface ImportJobResponse {
  id: string;
  lead_source_id: string | null;
  job_type: "csv_import" | "google_sheet_sync";
  trigger: "manual" | "schedule" | "run_now";
  status: ImportJobStatus;
  total_rows: number;
  processed_rows: number;
  created_count: number;
  skipped_count: number;
  failed_count: number;
  file_name: string | null;
  started_at: string | null;
  completed_at: string | null;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
}

export interface ImportRowResponse {
  row_number: number;
  outcome: ImportRowOutcome;
  reasons: string[];
  email: string | null;
  lead_id: string | null;
  raw: Record<string, string> | null;
}
