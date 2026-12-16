import { apiClient } from "@/lib/api/client";
import type { ApiResponse } from "@/types/api";
import type {
  ImportJobResponse,
  ImportRowOutcome,
  ImportRowResponse,
  LeadSourcePayload,
  LeadSourceResponse,
  SheetPreviewResponse,
} from "../types";

function unwrap<T>(response: ApiResponse<T>): T {
  return response.data as T;
}

export async function getLeadSources(signal?: AbortSignal): Promise<LeadSourceResponse[]> {
  const { data } = await apiClient.get<ApiResponse<LeadSourceResponse[]>>("/lead-sources", { signal });
  return unwrap(data) ?? [];
}

export async function previewSheet(sheetUrl: string): Promise<SheetPreviewResponse> {
  const { data } = await apiClient.post<ApiResponse<SheetPreviewResponse>>("/lead-sources/preview", {
    sheet_url: sheetUrl,
  });
  return unwrap(data);
}

export async function createLeadSource(payload: LeadSourcePayload): Promise<LeadSourceResponse> {
  const { data } = await apiClient.post<ApiResponse<LeadSourceResponse>>("/lead-sources", payload);
  return unwrap(data);
}

export async function updateLeadSource(id: string, payload: Partial<LeadSourcePayload>): Promise<LeadSourceResponse> {
  const { data } = await apiClient.patch<ApiResponse<LeadSourceResponse>>(`/lead-sources/${id}`, payload);
  return unwrap(data);
}

export async function deleteLeadSource(id: string): Promise<void> {
  await apiClient.delete(`/lead-sources/${id}`);
}

export async function runLeadSource(id: string): Promise<ImportJobResponse> {
  const { data } = await apiClient.post<ApiResponse<ImportJobResponse>>(`/lead-sources/${id}/run`);
  return unwrap(data);
}

export async function getImportJobs(
  leadSourceId: string,
  signal?: AbortSignal,
): Promise<ImportJobResponse[]> {
  const { data } = await apiClient.get<ApiResponse<ImportJobResponse[]>>("/imports", {
    params: { lead_source_id: leadSourceId, page_size: 10 },
    signal,
  });
  return unwrap(data) ?? [];
}

export async function getImportRows(
  jobId: string,
  outcome: ImportRowOutcome | undefined,
  signal?: AbortSignal,
): Promise<ImportRowResponse[]> {
  const { data } = await apiClient.get<ApiResponse<ImportRowResponse[]>>(`/imports/${jobId}/rows`, {
    params: { outcome, page_size: 200 },
    signal,
  });
  return unwrap(data) ?? [];
}

export async function getImportJob(jobId: string, signal?: AbortSignal): Promise<ImportJobResponse> {
  const { data } = await apiClient.get<ApiResponse<ImportJobResponse>>(`/imports/${jobId}`, { signal });
  return unwrap(data);
}

export async function retryImport(jobId: string): Promise<ImportJobResponse> {
  const { data } = await apiClient.post<ApiResponse<ImportJobResponse>>(`/imports/${jobId}/retry`);
  return unwrap(data);
}

/** Saves the failed and duplicate rows (reason first, then the original columns) as a CSV file. */
export async function downloadImportProblems(jobId: string): Promise<void> {
  const response = await apiClient.get(`/imports/${jobId}/errors`, { responseType: "blob" });
  const url = URL.createObjectURL(response.data as Blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `import-${jobId}-problems.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

export const leadSourceService = {
  getLeadSources,
  previewSheet,
  createLeadSource,
  updateLeadSource,
  deleteLeadSource,
  runLeadSource,
  getImportJobs,
  getImportRows,
  getImportJob,
  retryImport,
  downloadImportProblems,
};
