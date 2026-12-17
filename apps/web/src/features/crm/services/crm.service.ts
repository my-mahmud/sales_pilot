import { apiClient } from "@/lib/api/client";
import type { ApiResponse } from "@/types/api";
import type {
  ActivityCreatePayload,
  AuditEntry,
  CrmJob,
  DuplicateCandidate,
  MergePayload,
  MergeRecord,
  Paged,
  Relationship,
  RelationshipCreatePayload,
  RelationshipUpdatePayload,
  TimelineActivity,
  TimelineScope,
} from "../types";

/** Repeats list values as `key=a&key=b`, the form FastAPI reads. */
export function toParams(query: Record<string, unknown>): URLSearchParams {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) value.forEach((item) => params.append(key, String(item)));
    else params.append(key, String(value));
  }
  return params;
}

function total(meta: unknown): number {
  return Number((meta as { total?: number } | null)?.total ?? 0);
}

const base = (scope: TimelineScope): string => (scope.kind === "contact" ? `/contacts/${scope.id}` : `/companies/${scope.id}`);

export const crmService = {
  async timeline(
    scope: TimelineScope,
    query: { page: number; page_size: number; type?: string[]; include_contacts?: boolean },
  ): Promise<Paged<TimelineActivity>> {
    const { data } = await apiClient.get<ApiResponse<TimelineActivity[]>>(`${base(scope)}/activities`, {
      params: toParams(query),
    });
    return { items: data.data ?? [], total: total(data.meta) };
  },
  async logActivity(scope: TimelineScope, payload: ActivityCreatePayload): Promise<TimelineActivity> {
    const { data } = await apiClient.post<ApiResponse<TimelineActivity>>(`${base(scope)}/activities`, payload);
    return data.data as TimelineActivity;
  },
  async contactCompanies(contactId: string): Promise<Relationship[]> {
    const { data } = await apiClient.get<ApiResponse<Relationship[]>>(`/contacts/${contactId}/companies`);
    return data.data ?? [];
  },
  async companyContacts(
    companyId: string,
    query: { include_ended?: boolean; search?: string; page: number; page_size: number },
  ): Promise<Paged<Relationship>> {
    const { data } = await apiClient.get<ApiResponse<Relationship[]>>(`/companies/${companyId}/contacts`, {
      params: toParams(query),
    });
    return { items: data.data ?? [], total: total(data.meta) };
  },
  async linkCompany(contactId: string, payload: RelationshipCreatePayload): Promise<Relationship> {
    const { data } = await apiClient.post<ApiResponse<Relationship>>(`/contacts/${contactId}/companies`, payload);
    return data.data as Relationship;
  },
  async linkContact(companyId: string, payload: RelationshipCreatePayload): Promise<Relationship> {
    const { data } = await apiClient.post<ApiResponse<Relationship>>(`/companies/${companyId}/contacts`, payload);
    return data.data as Relationship;
  },
  async updateRelationship(id: string, payload: RelationshipUpdatePayload): Promise<Relationship> {
    const { data } = await apiClient.patch<ApiResponse<Relationship>>(`/contact-company-relationships/${id}`, payload);
    return data.data as Relationship;
  },
  async endRelationship(id: string): Promise<Relationship> {
    const { data } = await apiClient.delete<ApiResponse<Relationship>>(`/contact-company-relationships/${id}`);
    return data.data as Relationship;
  },
  async duplicates(query: { status?: string; contact_id?: string; page: number; page_size: number }): Promise<Paged<DuplicateCandidate>> {
    const { data } = await apiClient.get<ApiResponse<DuplicateCandidate[]>>("/duplicates", { params: toParams(query) });
    return { items: data.data ?? [], total: total(data.meta) };
  },
  async dismissDuplicate(id: string): Promise<DuplicateCandidate> {
    const { data } = await apiClient.post<ApiResponse<DuplicateCandidate>>(`/duplicates/${id}/dismiss`);
    return data.data as DuplicateCandidate;
  },
  async scanDuplicates(): Promise<CrmJob> {
    const { data } = await apiClient.post<ApiResponse<CrmJob>>("/duplicates/scan", null, {
      params: { idempotency_key: `scan-${Date.now()}` },
    });
    return data.data as CrmJob;
  },
  async merge(survivorId: string, payload: MergePayload): Promise<MergeRecord[]> {
    const { data } = await apiClient.post<ApiResponse<MergeRecord[]>>(`/contacts/${survivorId}/merge`, payload);
    return data.data ?? [];
  },
  async merges(query: { page: number; page_size: number }): Promise<Paged<MergeRecord>> {
    const { data } = await apiClient.get<ApiResponse<MergeRecord[]>>("/contact-merges", { params: toParams(query) });
    return { items: data.data ?? [], total: total(data.meta) };
  },
  async revertMerge(id: string): Promise<MergeRecord> {
    const { data } = await apiClient.post<ApiResponse<MergeRecord>>(`/contact-merges/${id}/revert`);
    return data.data as MergeRecord;
  },
  async audit(contactId: string, page: number): Promise<Paged<AuditEntry>> {
    const { data } = await apiClient.get<ApiResponse<AuditEntry[]>>(`/contacts/${contactId}/audit`, {
      params: { page, page_size: 50 },
    });
    return { items: data.data ?? [], total: total(data.meta) };
  },
  async job(id: string): Promise<CrmJob> {
    const { data } = await apiClient.get<ApiResponse<CrmJob>>(`/crm-jobs/${id}`);
    return data.data as CrmJob;
  },
  async exportContacts(query: Record<string, unknown>): Promise<Blob> {
    const { data } = await apiClient.get<Blob>("/contacts/export", { params: toParams(query), responseType: "blob" });
    return data;
  },
};
