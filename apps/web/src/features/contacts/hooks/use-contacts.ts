"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { contactService } from "../services/contact.service";
import type { ContactPayload, ContactsQuery } from "../types";

export const CONTACTS_QUERY_KEY = (query: ContactsQuery) => ["contacts", "list", query] as const;

/** Server-side search/filter/sort/pagination; pass the whole query as component state. */
export function useContacts(query: ContactsQuery) {
  const result = useQuery({
    queryKey: CONTACTS_QUERY_KEY(query),
    queryFn: ({ signal }) => contactService.getContacts(query, signal),
    placeholderData: (previous) => previous,
  });
  return {
    contacts: result.data?.contacts ?? [],
    meta: result.data?.meta ?? { page: query.page ?? 1, page_size: query.page_size ?? 25, total: 0 },
    isLoading: result.isLoading,
    isError: result.isError,
    errorMessage: result.error ? normalizeApiError(result.error).message : null,
    refetch: () => void result.refetch(),
  };
}

export function useContact(contactId: string) {
  return useQuery({
    queryKey: ["contacts", "detail", contactId] as const,
    queryFn: () => contactService.getContact(contactId),
    enabled: Boolean(contactId),
  });
}

export function useContactMutations() {
  const queryClient = useQueryClient();
  const invalidate = (): void => {
    void queryClient.invalidateQueries({ queryKey: ["contacts"] });
  };
  const onError = (error: unknown): void => {
    toast.error(normalizeApiError(error).message);
  };

  // Create/update errors are shown inside the form (field errors), so no toast here.
  const create = useMutation({
    mutationFn: (payload: ContactPayload) => contactService.createContact(payload),
    onSuccess: () => {
      invalidate();
      toast.success("Contact created.");
    },
  });

  const update = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: ContactPayload }) => contactService.updateContact(id, payload),
    onSuccess: () => {
      invalidate();
      toast.success("Contact updated.");
    },
  });

  const archive = useMutation({
    mutationFn: (id: string) => contactService.archiveContact(id),
    onSuccess: () => {
      invalidate();
      toast.success("Contact archived.");
    },
    onError,
  });

  const restore = useMutation({
    mutationFn: (id: string) => contactService.restoreContact(id),
    onSuccess: () => {
      invalidate();
      toast.success("Contact restored.");
    },
    onError,
  });

  return { create, update, archive, restore };
}
