import { apiClient } from "@/lib/api/client";
import type { ApiResponse } from "@/types/api";
import type {
  Bands,
  Criterion,
  EnrichOptions,
  EnrichmentEstimate,
  EnrichmentJob,
  EnrichmentJobItem,
  EnrichmentView,
  FieldConflict,
  IcpProfile,
  IcpRecordType,
  IcpScore,
  IcpSettings,
  IcpSettingsPayload,
  IcpUsageLine,
  PreviewRow,
  ProfilePayload,
  ProfileSaveResult,
} from "../types";

const base = (target: IcpRecordType | "company"): string =>
  target === "lead" ? "/leads" : target === "contact" ? "/contacts" : "/companies";

function unwrap<T>(data: ApiResponse<T>): T {
  return data.data as T;
}

export interface PreviewPayload {
  name?: string;
  ideal_text?: string | null;
  criteria: Criterion[];
  bands?: Bands | null;
  record_type: IcpRecordType;
  record_ids?: string[] | null;
}

export const icpService = {
  // ─── Settings ──────────────────────────────────────────────────────────
  async getSettings(): Promise<IcpSettings> {
    const { data } = await apiClient.get<ApiResponse<IcpSettings>>("/icp/settings");
    return unwrap(data);
  },

  async updateSettings(payload: IcpSettingsPayload): Promise<IcpSettings> {
    const { data } = await apiClient.put<ApiResponse<IcpSettings>>("/icp/settings", payload);
    return unwrap(data);
  },

  async testJev(): Promise<IcpSettings> {
    const { data } = await apiClient.post<ApiResponse<IcpSettings>>("/icp/settings/test-jev", undefined, {
      timeout: 60_000,
    });
    return unwrap(data);
  },

  async getUsage(months = 6): Promise<IcpUsageLine[]> {
    const { data } = await apiClient.get<ApiResponse<IcpUsageLine[]>>("/icp/usage", { params: { months } });
    return data.data ?? [];
  },

  // ─── Profiles ──────────────────────────────────────────────────────────
  async listProfiles(includeArchived = false): Promise<IcpProfile[]> {
    const { data } = await apiClient.get<ApiResponse<IcpProfile[]>>("/icp-profiles", {
      params: { include_archived: includeArchived },
    });
    return data.data ?? [];
  },

  async createProfile(payload: ProfilePayload): Promise<IcpProfile> {
    const { data } = await apiClient.post<ApiResponse<IcpProfile>>("/icp-profiles", payload);
    return unwrap(data);
  },

  async updateProfile(id: string, payload: Partial<ProfilePayload>): Promise<ProfileSaveResult> {
    const { data } = await apiClient.put<ApiResponse<ProfileSaveResult>>(`/icp-profiles/${id}`, payload);
    return unwrap(data);
  },

  async archiveProfile(id: string): Promise<IcpProfile> {
    const { data } = await apiClient.delete<ApiResponse<IcpProfile>>(`/icp-profiles/${id}`);
    return unwrap(data);
  },

  async restoreProfile(id: string): Promise<IcpProfile> {
    const { data } = await apiClient.post<ApiResponse<IcpProfile>>(`/icp-profiles/${id}/restore`);
    return unwrap(data);
  },

  async preview(payload: PreviewPayload, profileId?: string | null): Promise<PreviewRow[]> {
    const { data } = await apiClient.post<ApiResponse<PreviewRow[]>>("/icp-profiles/preview", payload, {
      params: profileId ? { profile_id: profileId } : undefined,
      timeout: 60_000,
    });
    return data.data ?? [];
  },

  async rescoreProfile(id: string, includeAi = true): Promise<EnrichmentJob[]> {
    const { data } = await apiClient.post<ApiResponse<EnrichmentJob[]>>(`/icp-profiles/${id}/rescore`, undefined, {
      params: { include_ai: includeAi },
    });
    return data.data ?? [];
  },

  // ─── Enrich / score ────────────────────────────────────────────────────
  async estimate(target: IcpRecordType, ids: string[], options: EnrichOptions): Promise<EnrichmentEstimate> {
    const { data } = await apiClient.post<ApiResponse<EnrichmentEstimate>>("/enrichment/estimate", {
      target_type: target,
      ids,
      ...options,
    });
    return unwrap(data);
  },

  async enrichOne(target: IcpRecordType, id: string, options: EnrichOptions): Promise<EnrichmentJob> {
    const { data } = await apiClient.post<ApiResponse<EnrichmentJob>>(`${base(target)}/${id}/enrich`, options);
    return unwrap(data);
  },

  async enrichBulk(target: IcpRecordType, ids: string[], options: EnrichOptions): Promise<EnrichmentJob> {
    const { data } = await apiClient.post<ApiResponse<EnrichmentJob>>(`${base(target)}/bulk/enrich`, {
      ids,
      ...options,
    });
    return unwrap(data);
  },

  async listJobs(): Promise<EnrichmentJob[]> {
    const { data } = await apiClient.get<ApiResponse<EnrichmentJob[]>>("/enrichment/jobs");
    return data.data ?? [];
  },

  async getJob(id: string): Promise<EnrichmentJob> {
    const { data } = await apiClient.get<ApiResponse<EnrichmentJob>>(`/enrichment/jobs/${id}`);
    return unwrap(data);
  },

  async getJobResults(id: string, page = 1, pageSize = 200): Promise<{ items: EnrichmentJobItem[]; total: number }> {
    const { data } = await apiClient.get<ApiResponse<EnrichmentJobItem[]>>(`/enrichment/jobs/${id}/results`, {
      params: { page, page_size: pageSize },
    });
    return { items: data.data ?? [], total: Number(data.meta?.total ?? 0) };
  },

  async cancelJob(id: string): Promise<EnrichmentJob> {
    const { data } = await apiClient.post<ApiResponse<EnrichmentJob>>(`/enrichment/jobs/${id}/cancel`);
    return unwrap(data);
  },

  async retryJob(id: string): Promise<EnrichmentJob> {
    const { data } = await apiClient.post<ApiResponse<EnrichmentJob>>(`/enrichment/jobs/${id}/retry`);
    return unwrap(data);
  },

  // ─── Record views ──────────────────────────────────────────────────────
  async getEnrichment(target: IcpRecordType | "company", id: string): Promise<EnrichmentView> {
    const { data } = await apiClient.get<ApiResponse<EnrichmentView>>(`${base(target)}/${id}/enrichment`);
    return unwrap(data);
  },

  async getScores(target: IcpRecordType, id: string): Promise<IcpScore[]> {
    const { data } = await apiClient.get<ApiResponse<IcpScore[]>>(`${base(target)}/${id}/icp-scores`);
    return data.data ?? [];
  },

  // ─── Conflicts ─────────────────────────────────────────────────────────
  async listConflicts(
    status: "open" | "accepted" | "rejected" = "open",
    page = 1,
    pageSize = 50,
  ): Promise<{ conflicts: FieldConflict[]; total: number }> {
    const { data } = await apiClient.get<ApiResponse<FieldConflict[]>>("/enrichment/conflicts", {
      params: { status, page, page_size: pageSize },
    });
    return { conflicts: data.data ?? [], total: Number(data.meta?.total ?? 0) };
  },

  async resolveConflict(id: string, action: "accept" | "reject"): Promise<FieldConflict> {
    const { data } = await apiClient.put<ApiResponse<FieldConflict>>(`/enrichment/conflicts/${id}`, { action });
    return unwrap(data);
  },
};
