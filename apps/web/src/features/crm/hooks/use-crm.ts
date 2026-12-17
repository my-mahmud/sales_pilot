"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { crmService } from "../services/crm.service";
import type {
  ActivityCreatePayload,
  MergePayload,
  RelationshipCreatePayload,
  RelationshipUpdatePayload,
  TimelineScope,
} from "../types";

const errorToast = (error: unknown): void => {
  toast.error(normalizeApiError(error).message);
};

export function useTimeline(
  scope: TimelineScope,
  query: { page: number; page_size: number; type?: string[]; include_contacts?: boolean },
) {
  return useQuery({
    queryKey: ["crm", "timeline", scope.kind, scope.id, query] as const,
    queryFn: () => crmService.timeline(scope, query),
    placeholderData: (previous) => previous,
    enabled: Boolean(scope.id),
  });
}

/** Invalidates every timeline/relationship view a CRM change can affect. */
function useInvalidateCrm(): () => void {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: ["crm"] });
    void queryClient.invalidateQueries({ queryKey: ["contacts"] });
    void queryClient.invalidateQueries({ queryKey: ["companies"] });
  };
}

export function useLogActivity(scope: TimelineScope) {
  const invalidate = useInvalidateCrm();
  return useMutation({
    mutationFn: (payload: ActivityCreatePayload) => crmService.logActivity(scope, payload),
    onSuccess: (_data, payload) => {
      invalidate();
      toast.success(payload.type === "call" ? "Call logged." : "Note added.");
    },
  });
}

export function useContactCompanies(contactId: string) {
  return useQuery({
    queryKey: ["crm", "contact-companies", contactId] as const,
    queryFn: () => crmService.contactCompanies(contactId),
    enabled: Boolean(contactId),
  });
}

export function useCompanyContacts(
  companyId: string,
  query: { include_ended?: boolean; search?: string; page: number; page_size: number },
) {
  return useQuery({
    queryKey: ["crm", "company-contacts", companyId, query] as const,
    queryFn: () => crmService.companyContacts(companyId, query),
    placeholderData: (previous) => previous,
    enabled: Boolean(companyId),
  });
}

export function useRelationshipMutations() {
  const invalidate = useInvalidateCrm();
  const linkCompany = useMutation({
    mutationFn: ({ contactId, payload }: { contactId: string; payload: RelationshipCreatePayload }) =>
      crmService.linkCompany(contactId, payload),
    onSuccess: () => {
      invalidate();
      toast.success("Company linked.");
    },
  });
  const linkContact = useMutation({
    mutationFn: ({ companyId, payload }: { companyId: string; payload: RelationshipCreatePayload }) =>
      crmService.linkContact(companyId, payload),
    onSuccess: () => {
      invalidate();
      toast.success("Contact linked.");
    },
  });
  const update = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: RelationshipUpdatePayload }) => crmService.updateRelationship(id, payload),
    onSuccess: () => {
      invalidate();
      toast.success("Relationship updated.");
    },
    onError: errorToast,
  });
  const end = useMutation({
    mutationFn: (id: string) => crmService.endRelationship(id),
    onSuccess: () => {
      invalidate();
      toast.success("Relationship ended. It stays in the history.");
    },
    onError: errorToast,
  });
  return { linkCompany, linkContact, update, end };
}

export function useDuplicates(query: { status?: string; contact_id?: string; page: number; page_size: number }, enabled = true) {
  return useQuery({
    queryKey: ["crm", "duplicates", query] as const,
    queryFn: () => crmService.duplicates(query),
    placeholderData: (previous) => previous,
    enabled,
  });
}

export function useDuplicateMutations() {
  const invalidate = useInvalidateCrm();
  const dismiss = useMutation({
    mutationFn: (id: string) => crmService.dismissDuplicate(id),
    onSuccess: () => {
      invalidate();
      toast.success("Marked as not a duplicate.");
    },
    onError: errorToast,
  });
  const merge = useMutation({
    mutationFn: ({ survivorId, payload }: { survivorId: string; payload: MergePayload }) => crmService.merge(survivorId, payload),
    onSuccess: () => {
      invalidate();
      toast.success("Contacts merged. You can undo this from Duplicates → Merge history.");
    },
    onError: errorToast,
  });
  const revert = useMutation({
    mutationFn: (id: string) => crmService.revertMerge(id),
    onSuccess: () => {
      invalidate();
      toast.success("Merge undone. Both contacts are back.");
    },
    onError: errorToast,
  });
  const scan = useMutation({
    mutationFn: () => crmService.scanDuplicates(),
    onError: errorToast,
  });
  return { dismiss, merge, revert, scan };
}

export function useMerges(query: { page: number; page_size: number }) {
  return useQuery({
    queryKey: ["crm", "merges", query] as const,
    queryFn: () => crmService.merges(query),
    placeholderData: (previous) => previous,
  });
}

export function useContactAudit(contactId: string, page: number, enabled: boolean) {
  return useQuery({
    queryKey: ["crm", "audit", contactId, page] as const,
    queryFn: () => crmService.audit(contactId, page),
    enabled: enabled && Boolean(contactId),
  });
}

/** Polls a CRM job every 1.5 s until it finishes. */
export function useCrmJob(jobId: string | null) {
  return useQuery({
    queryKey: ["crm", "job", jobId] as const,
    queryFn: () => crmService.job(jobId as string),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "completed" || status === "failed" ? false : 1500;
    },
  });
}
