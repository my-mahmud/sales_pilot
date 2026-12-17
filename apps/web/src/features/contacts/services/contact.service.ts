import { apiClient } from "@/lib/api/client";
import type { ApiResponse } from "@/types/api";
import type { ContactPayload, ContactResponse, ContactsQuery, PaginationMeta } from "../types";

/** Repeats list values as `key=a&key=b`, the form FastAPI reads (axios would send `key[]=a`). */
function toSearchParams(query: ContactsQuery): URLSearchParams {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) value.forEach((item) => params.append(key, String(item)));
    else params.append(key, String(value));
  }
  return params;
}

export async function getContacts(
  query: ContactsQuery,
  signal?: AbortSignal,
): Promise<{ contacts: ContactResponse[]; meta: PaginationMeta }> {
  const { data } = await apiClient.get<ApiResponse<ContactResponse[]>>("/contacts", {
    params: toSearchParams(query),
    signal,
  });
  return {
    contacts: data.data ?? [],
    meta: (data.meta as unknown as PaginationMeta) ?? { page: 1, page_size: 25, total: 0 },
  };
}

export async function getContact(contactId: string): Promise<ContactResponse> {
  const { data } = await apiClient.get<ApiResponse<ContactResponse>>(`/contacts/${contactId}`);
  return data.data as ContactResponse;
}

export async function createContact(payload: ContactPayload): Promise<ContactResponse> {
  const { data } = await apiClient.post<ApiResponse<ContactResponse>>("/contacts", payload);
  return data.data as ContactResponse;
}

export async function updateContact(contactId: string, payload: ContactPayload): Promise<ContactResponse> {
  const { data } = await apiClient.patch<ApiResponse<ContactResponse>>(`/contacts/${contactId}`, payload);
  return data.data as ContactResponse;
}

export async function archiveContact(contactId: string): Promise<ContactResponse> {
  const { data } = await apiClient.delete<ApiResponse<ContactResponse>>(`/contacts/${contactId}`);
  return data.data as ContactResponse;
}

export async function restoreContact(contactId: string): Promise<ContactResponse> {
  const { data } = await apiClient.post<ApiResponse<ContactResponse>>(`/contacts/${contactId}/restore`);
  return data.data as ContactResponse;
}

export const contactService = { getContacts, getContact, createContact, updateContact, archiveContact, restoreContact };
