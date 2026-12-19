"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { inboxService } from "../services/inbox.service";
import type { ConversationDetailResponse, InboxCountsResponse, UpdateConversationRequest } from "../types";
import { CONVERSATION_QUERY_KEY } from "./use-conversation";

export const INBOX_COUNTS_QUERY_KEY = (query: { mailbox_id?: string; campaign_id?: string }) =>
  ["inbox", "counts", query] as const;

/** How often the inbox looks for new mail. The server polls each mailbox
 * every 60 seconds, so checking more often than this finds nothing new. */
export const INBOX_REFRESH_MS = 30_000;

export function useInboxCounts(query: { mailbox_id?: string; campaign_id?: string } = {}): {
  counts: InboxCountsResponse | undefined;
  isLoading: boolean;
} {
  const result = useQuery({
    queryKey: INBOX_COUNTS_QUERY_KEY(query),
    queryFn: ({ signal }) => inboxService.getInboxCounts(query, signal),
    refetchInterval: INBOX_REFRESH_MS,
    placeholderData: (previous) => previous,
  });
  return { counts: result.data, isLoading: result.isLoading };
}

function useSyncConversation() {
  const queryClient = useQueryClient();
  return (conversation: ConversationDetailResponse) => {
    queryClient.setQueryData(CONVERSATION_QUERY_KEY(conversation.id), conversation);
    void queryClient.invalidateQueries({ queryKey: ["inbox", "conversations"] });
    void queryClient.invalidateQueries({ queryKey: ["inbox", "counts"] });
    void queryClient.invalidateQueries({ queryKey: ["emails", "outbox"] });
  };
}

export function useReplyToConversation(): {
  reply: (args: { conversationId: string; bodyHtml: string; bodyText: string }) => Promise<ConversationDetailResponse>;
  isSending: boolean;
} {
  const sync = useSyncConversation();
  const mutation = useMutation({
    mutationFn: ({ conversationId, bodyHtml, bodyText }: { conversationId: string; bodyHtml: string; bodyText: string }) =>
      inboxService.replyToConversation(conversationId, { body_html: bodyHtml, body_text: bodyText }),
    onSuccess: (conversation) => {
      sync(conversation);
      toast.success("Reply sent.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { reply: (args) => mutation.mutateAsync(args), isSending: mutation.isPending };
}

export function useUpdateConversationStatus(): {
  updateStatus: (args: { conversationId: string } & UpdateConversationRequest) => Promise<ConversationDetailResponse>;
  isUpdating: boolean;
} {
  const sync = useSyncConversation();
  const mutation = useMutation({
    mutationFn: ({ conversationId, ...payload }: { conversationId: string } & UpdateConversationRequest) =>
      inboxService.updateConversation(conversationId, payload),
    onSuccess: (conversation) => {
      sync(conversation);
      const label = { open: "Conversation reopened.", done: "Marked as done.", snoozed: "Snoozed." }[conversation.status];
      toast.success(label);
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { updateStatus: (args) => mutation.mutateAsync(args), isUpdating: mutation.isPending };
}

export function useLinkConversationToLead(): {
  linkLead: (args: { conversationId: string; leadId: string }) => Promise<ConversationDetailResponse>;
  isLinking: boolean;
} {
  const sync = useSyncConversation();
  const mutation = useMutation({
    mutationFn: ({ conversationId, leadId }: { conversationId: string; leadId: string }) =>
      inboxService.linkConversationToLead(conversationId, leadId),
    onSuccess: (conversation) => {
      sync(conversation);
      toast.success(`Linked to ${conversation.lead_full_name}.`);
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { linkLead: (args) => mutation.mutateAsync(args), isLinking: mutation.isPending };
}
