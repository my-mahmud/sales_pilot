import { apiClient } from "@/lib/api/client";
import type { ApiResponse } from "@/types/api";
import type { CrmJob, Paged } from "@/features/crm/types";
import type {
  ContactList,
  ContactListMembership,
  ListAddResult,
  ListPayload,
  Segment,
  SegmentExplain,
  SegmentField,
  SegmentGroup,
  SegmentMatch,
  SegmentPayload,
  SegmentPreview,
} from "../types";

function total(meta: unknown): number {
  return Number((meta as { total?: number } | null)?.total ?? 0);
}

export interface AudienceQuery {
  search?: string;
  include_archived?: boolean;
  page: number;
  page_size: number;
}

function params(query: AudienceQuery): Record<string, string | number | boolean> {
  const out: Record<string, string | number | boolean> = { page: query.page, page_size: query.page_size };
  if (query.search) out.search = query.search;
  if (query.include_archived) out.include_archived = true;
  return out;
}

export const audienceService = {
  async lists(query: AudienceQuery): Promise<Paged<ContactList>> {
    const { data } = await apiClient.get<ApiResponse<ContactList[]>>("/lists", { params: params(query) });
    return { items: data.data ?? [], total: total(data.meta) };
  },
  async list(id: string): Promise<ContactList> {
    const { data } = await apiClient.get<ApiResponse<ContactList>>(`/lists/${id}`);
    return data.data as ContactList;
  },
  async createList(payload: ListPayload): Promise<ContactList> {
    const { data } = await apiClient.post<ApiResponse<ContactList>>("/lists", payload);
    return data.data as ContactList;
  },
  async updateList(id: string, payload: ListPayload): Promise<ContactList> {
    const { data } = await apiClient.patch<ApiResponse<ContactList>>(`/lists/${id}`, payload);
    return data.data as ContactList;
  },
  async deleteList(id: string): Promise<void> {
    await apiClient.delete(`/lists/${id}`);
  },
  async addContacts(id: string, contactIds: string[]): Promise<ListAddResult> {
    const { data } = await apiClient.post<ApiResponse<ListAddResult>>(`/lists/${id}/contacts`, { contact_ids: contactIds });
    return data.data as ListAddResult;
  },
  async addSegment(id: string, segmentId: string, idempotencyKey: string): Promise<CrmJob> {
    const { data } = await apiClient.post<ApiResponse<CrmJob>>(`/lists/${id}/contacts`, {
      segment_id: segmentId,
      idempotency_key: idempotencyKey,
    });
    return data.data as CrmJob;
  },
  async removeContact(id: string, contactId: string): Promise<void> {
    await apiClient.delete(`/lists/${id}/contacts/${contactId}`);
  },
  async contactLists(contactId: string): Promise<ContactListMembership[]> {
    const { data } = await apiClient.get<ApiResponse<ContactListMembership[]>>(`/contacts/${contactId}/lists`);
    return data.data ?? [];
  },
  async contactSegments(contactId: string): Promise<SegmentMatch[]> {
    const { data } = await apiClient.get<ApiResponse<SegmentMatch[]>>(`/contacts/${contactId}/segments`);
    return data.data ?? [];
  },

  async fields(): Promise<SegmentField[]> {
    const { data } = await apiClient.get<ApiResponse<SegmentField[]>>("/segments/fields");
    return data.data ?? [];
  },
  async segments(query: AudienceQuery): Promise<Paged<Segment>> {
    const { data } = await apiClient.get<ApiResponse<Segment[]>>("/segments", { params: params(query) });
    return { items: data.data ?? [], total: total(data.meta) };
  },
  async segment(id: string): Promise<Segment> {
    const { data } = await apiClient.get<ApiResponse<Segment>>(`/segments/${id}`);
    return data.data as Segment;
  },
  async createSegment(payload: SegmentPayload): Promise<Segment> {
    const { data } = await apiClient.post<ApiResponse<Segment>>("/segments", payload);
    return data.data as Segment;
  },
  async updateSegment(id: string, payload: SegmentPayload): Promise<Segment> {
    const { data } = await apiClient.patch<ApiResponse<Segment>>(`/segments/${id}`, payload);
    return data.data as Segment;
  },
  async deleteSegment(id: string): Promise<void> {
    await apiClient.delete(`/segments/${id}`);
  },
  async previewRules(rules: SegmentGroup, page: number, pageSize: number, signal?: AbortSignal): Promise<SegmentPreview> {
    const { data } = await apiClient.post<ApiResponse<SegmentPreview>>(
      "/segments/preview",
      { rules, page, page_size: pageSize },
      { signal },
    );
    return data.data as SegmentPreview;
  },
  async previewSegment(id: string, page: number, pageSize: number): Promise<SegmentPreview> {
    const { data } = await apiClient.post<ApiResponse<SegmentPreview>>(`/segments/${id}/preview`, { page, page_size: pageSize });
    return data.data as SegmentPreview;
  },
  async explain(segmentId: string, contactId: string): Promise<SegmentExplain> {
    const { data } = await apiClient.get<ApiResponse<SegmentExplain>>(`/segments/${segmentId}/explain/${contactId}`);
    return data.data as SegmentExplain;
  },
};
