import { apiClient } from "@/lib/api/client";
import type { ApiResponse } from "@/types/api";
import type {
  Estimate,
  ExternalProviderName,
  PipelineRequest,
  ProviderStatus,
  ProviderTestResult,
  ProviderUpdatePayload,
  UsageLine,
  VerificationJob,
  VerificationRun,
  VerificationSettings,
  VerificationSummary,
  VerificationTarget,
} from "../types";

const base = (target: VerificationTarget): string => (target === "lead" ? "/leads" : "/contacts");

function unwrap<T>(data: ApiResponse<T>): T {
  return data.data as T;
}

export const verificationService = {
  async getProviders(): Promise<ProviderStatus[]> {
    const { data } = await apiClient.get<ApiResponse<ProviderStatus[]>>("/verification/providers");
    return data.data ?? [];
  },

  async updateProvider(provider: ExternalProviderName, payload: ProviderUpdatePayload): Promise<ProviderStatus> {
    const { data } = await apiClient.put<ApiResponse<ProviderStatus>>(`/verification/providers/${provider}`, payload);
    return unwrap(data);
  },

  async testProvider(provider: ExternalProviderName): Promise<ProviderTestResult> {
    // Reacher's test runs a real SMTP handshake path on the server; allow time.
    const { data } = await apiClient.post<ApiResponse<ProviderTestResult>>(
      `/verification/providers/${provider}/test`,
      undefined,
      { timeout: 120_000 },
    );
    return unwrap(data);
  },

  async getSettings(): Promise<VerificationSettings> {
    const { data } = await apiClient.get<ApiResponse<VerificationSettings>>("/verification/settings");
    return unwrap(data);
  },

  async updateSettings(payload: Partial<VerificationSettings>): Promise<VerificationSettings> {
    const { data } = await apiClient.put<ApiResponse<VerificationSettings>>("/verification/settings", payload);
    return unwrap(data);
  },

  async estimate(target: VerificationTarget, ids: string[], pipeline: PipelineRequest): Promise<Estimate> {
    const { data } = await apiClient.post<ApiResponse<Estimate>>("/verification/estimate", {
      target_type: target,
      ids,
      ...pipeline,
    });
    return unwrap(data);
  },

  async verifyOne(target: VerificationTarget, id: string, pipeline: PipelineRequest): Promise<VerificationRun> {
    const { data } = await apiClient.post<ApiResponse<VerificationRun>>(`${base(target)}/${id}/verify-email`, pipeline);
    return unwrap(data);
  },

  async verifyBulk(target: VerificationTarget, ids: string[], pipeline: PipelineRequest): Promise<VerificationJob> {
    const { data } = await apiClient.post<ApiResponse<VerificationJob>>(`${base(target)}/bulk/verify-email`, {
      ids,
      ...pipeline,
    });
    return unwrap(data);
  },

  async getRun(runId: string): Promise<VerificationRun> {
    const { data } = await apiClient.get<ApiResponse<VerificationRun>>(`/verification/runs/${runId}`);
    return unwrap(data);
  },

  async getSummary(target: VerificationTarget, id: string): Promise<VerificationSummary> {
    const { data } = await apiClient.get<ApiResponse<VerificationSummary>>(`${base(target)}/${id}/email-verification`);
    return unwrap(data);
  },

  async getJob(jobId: string): Promise<VerificationJob> {
    const { data } = await apiClient.get<ApiResponse<VerificationJob>>(`/verification/jobs/${jobId}`);
    return unwrap(data);
  },

  async cancelJob(jobId: string): Promise<VerificationJob> {
    const { data } = await apiClient.post<ApiResponse<VerificationJob>>(`/verification/jobs/${jobId}/cancel`);
    return unwrap(data);
  },

  async getJobResults(jobId: string, page = 1, pageSize = 50): Promise<{ runs: VerificationRun[]; total: number }> {
    const { data } = await apiClient.get<ApiResponse<VerificationRun[]>>(`/verification/jobs/${jobId}/results`, {
      params: { page, page_size: pageSize },
    });
    return { runs: data.data ?? [], total: Number(data.meta?.total ?? 0) };
  },

  async getUsage(months = 6): Promise<UsageLine[]> {
    const { data } = await apiClient.get<ApiResponse<UsageLine[]>>("/verification/usage", { params: { months } });
    return data.data ?? [];
  },
};
