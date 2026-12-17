"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { audienceService, type AudienceQuery } from "../services/audience.service";
import type { ListPayload, SegmentGroup, SegmentPayload } from "../types";

const errorToast = (error: unknown): void => {
  toast.error(normalizeApiError(error).message);
};

function useInvalidateAudiences(): () => void {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: ["audiences"] });
    void queryClient.invalidateQueries({ queryKey: ["contacts"] });
    void queryClient.invalidateQueries({ queryKey: ["crm", "timeline"] });
  };
}

// ─── Lists ───────────────────────────────────────────────────────────────────

export function useLists(query: AudienceQuery, enabled = true) {
  return useQuery({
    queryKey: ["audiences", "lists", query] as const,
    queryFn: () => audienceService.lists(query),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useList(id: string) {
  return useQuery({
    queryKey: ["audiences", "list", id] as const,
    queryFn: () => audienceService.list(id),
    enabled: Boolean(id),
  });
}

export function useListMutations() {
  const invalidate = useInvalidateAudiences();
  const create = useMutation({
    mutationFn: (payload: ListPayload) => audienceService.createList(payload),
    onSuccess: () => {
      invalidate();
      toast.success("List created.");
    },
  });
  const update = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: ListPayload }) => audienceService.updateList(id, payload),
    onSuccess: (_data, { payload }) => {
      invalidate();
      toast.success(payload.archived === true ? "List archived." : payload.archived === false ? "List restored." : "List saved.");
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => audienceService.deleteList(id),
    onSuccess: () => {
      invalidate();
      toast.success("List deleted. Its contacts are not affected.");
    },
    onError: errorToast,
  });
  const addContacts = useMutation({
    mutationFn: ({ id, contactIds }: { id: string; contactIds: string[] }) => audienceService.addContacts(id, contactIds),
    onSuccess: (result) => {
      invalidate();
      const parts = [`Added ${result.added}`];
      if (result.already_members) parts.push(`${result.already_members} already in the list`);
      if (result.skipped) parts.push(`${result.skipped} skipped (archived or not found)`);
      toast.success(`${parts.join(", ")}.`);
    },
    onError: errorToast,
  });
  const addSegment = useMutation({
    mutationFn: ({ id, segmentId, key }: { id: string; segmentId: string; key: string }) =>
      audienceService.addSegment(id, segmentId, key),
    onError: errorToast,
  });
  const removeContact = useMutation({
    mutationFn: ({ id, contactId }: { id: string; contactId: string }) => audienceService.removeContact(id, contactId),
    onSuccess: () => {
      invalidate();
      toast.success("Removed from the list.");
    },
    onError: errorToast,
  });
  return { create, update, remove, addContacts, addSegment, removeContact, invalidate };
}

export function useContactLists(contactId: string, enabled = true) {
  return useQuery({
    queryKey: ["audiences", "contact-lists", contactId] as const,
    queryFn: () => audienceService.contactLists(contactId),
    enabled: enabled && Boolean(contactId),
  });
}

export function useContactSegments(contactId: string, enabled = true) {
  return useQuery({
    queryKey: ["audiences", "contact-segments", contactId] as const,
    queryFn: () => audienceService.contactSegments(contactId),
    enabled: enabled && Boolean(contactId),
  });
}

// ─── Segments ────────────────────────────────────────────────────────────────

export function useSegmentFields() {
  return useQuery({
    queryKey: ["audiences", "fields"] as const,
    queryFn: () => audienceService.fields(),
    staleTime: 60 * 60 * 1000,
  });
}

export function useSegments(query: AudienceQuery, enabled = true) {
  return useQuery({
    queryKey: ["audiences", "segments", query] as const,
    queryFn: () => audienceService.segments(query),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useSegment(id: string | null) {
  return useQuery({
    queryKey: ["audiences", "segment", id] as const,
    queryFn: () => audienceService.segment(id as string),
    enabled: Boolean(id),
  });
}

export function useSegmentMutations() {
  const invalidate = useInvalidateAudiences();
  const create = useMutation({
    mutationFn: (payload: SegmentPayload) => audienceService.createSegment(payload),
    onSuccess: () => {
      invalidate();
      toast.success("Segment saved.");
    },
  });
  const update = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: SegmentPayload }) => audienceService.updateSegment(id, payload),
    onSuccess: (_data, { payload }) => {
      invalidate();
      toast.success(payload.archived === true ? "Segment archived." : payload.archived === false ? "Segment restored." : "Segment saved.");
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => audienceService.deleteSegment(id),
    onSuccess: () => {
      invalidate();
      toast.success("Segment deleted.");
    },
    onError: errorToast,
  });
  return { create, update, remove };
}

/** Live preview of unsaved rules (the builder). Debounce `rules` before passing it in. */
export function useRulesPreview(rules: SegmentGroup | null, page: number, pageSize: number) {
  return useQuery({
    queryKey: ["audiences", "preview", rules, page, pageSize] as const,
    queryFn: ({ signal }) => audienceService.previewRules(rules as SegmentGroup, page, pageSize, signal),
    enabled: rules !== null,
    placeholderData: keepPreviousData,
    retry: false,
  });
}

export function useExplain(segmentId: string | null, contactId: string | null) {
  return useQuery({
    queryKey: ["audiences", "explain", segmentId, contactId] as const,
    queryFn: () => audienceService.explain(segmentId as string, contactId as string),
    enabled: Boolean(segmentId && contactId),
  });
}
