"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { emailSenderService } from "../services/email-sender.service";
import type { SendingDomainResponse, UpdateSendingDomainRequest } from "../types";

/** Every email-sender query sits under this prefix, so one invalidation
 * refreshes the mailbox list, the activity cards and the domains. */
const EMAIL_SENDER_ROOT_KEY = ["email-sender"] as const;
export const SENDING_DOMAINS_QUERY_KEY = ["email-sender", "domains"] as const;

// ─── Mailbox health ───────────────────────────────────────────────────────────────

export function useResumeMailboxHealth(): { resume: (mailboxId: string) => void; isResuming: boolean } {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (mailboxId: string) => emailSenderService.resumeMailboxHealth(mailboxId),
    onSuccess: (mailbox) => {
      toast.success(`${mailbox.email_address ?? mailbox.name} resumed. Campaign sends start again.`);
      void queryClient.invalidateQueries({ queryKey: EMAIL_SENDER_ROOT_KEY });
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { resume: (mailboxId) => mutation.mutate(mailboxId), isResuming: mutation.isPending };
}

export function useCheckMailboxHealth(): { check: (mailboxId: string) => void; isChecking: boolean } {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (mailboxId: string) => emailSenderService.checkMailboxHealth(mailboxId),
    onSuccess: (mailbox) => {
      toast.success(`Health score ${mailbox.health_score ?? "—"}/100.`);
      void queryClient.invalidateQueries({ queryKey: EMAIL_SENDER_ROOT_KEY });
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { check: (mailboxId) => mutation.mutate(mailboxId), isChecking: mutation.isPending };
}

// ─── Sending domains ──────────────────────────────────────────────────────────────

export interface UseSendingDomainsReturn {
  domains: SendingDomainResponse[];
  isLoading: boolean;
  isError: boolean;
  errorMessage: string | null;
  refetch: () => void;
}

export function useSendingDomains(): UseSendingDomainsReturn {
  const result = useQuery({
    queryKey: SENDING_DOMAINS_QUERY_KEY,
    queryFn: ({ signal }) => emailSenderService.getSendingDomains(signal),
  });
  return {
    domains: result.data ?? [],
    isLoading: result.isLoading,
    isError: result.isError,
    errorMessage: result.error ? normalizeApiError(result.error).message : null,
    refetch: () => void result.refetch(),
  };
}

export function useCheckSendingDomains(): { checkAll: () => void; isCheckingAll: boolean } {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => emailSenderService.checkSendingDomains(),
    onSuccess: (domains) => queryClient.setQueryData(SENDING_DOMAINS_QUERY_KEY, domains),
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { checkAll: () => mutation.mutate(), isCheckingAll: mutation.isPending };
}

function useReplaceDomain(): (domain: SendingDomainResponse) => void {
  const queryClient = useQueryClient();
  return (domain) =>
    queryClient.setQueryData<SendingDomainResponse[]>(SENDING_DOMAINS_QUERY_KEY, (current) =>
      (current ?? []).map((row) => (row.id === domain.id ? domain : row)),
    );
}

export function useCheckSendingDomain(): { check: (domainId: string) => void; checkingId: string | null } {
  const replace = useReplaceDomain();
  const mutation = useMutation({
    mutationFn: (domainId: string) => emailSenderService.checkSendingDomain(domainId),
    onSuccess: replace,
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { check: (domainId) => mutation.mutate(domainId), checkingId: mutation.isPending ? mutation.variables : null };
}

export function useUpdateSendingDomain(): {
  update: (args: { domainId: string; payload: UpdateSendingDomainRequest }) => Promise<SendingDomainResponse>;
  isUpdating: boolean;
} {
  const replace = useReplaceDomain();
  const mutation = useMutation({
    mutationFn: ({ domainId, payload }: { domainId: string; payload: UpdateSendingDomainRequest }) =>
      emailSenderService.updateSendingDomain(domainId, payload),
    onSuccess: (domain) => {
      replace(domain);
      toast.success(`DKIM selectors saved for ${domain.domain}.`);
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { update: (args) => mutation.mutateAsync(args), isUpdating: mutation.isPending };
}
