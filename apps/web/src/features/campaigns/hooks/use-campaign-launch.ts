"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { campaignService } from "../services/campaign.service";
import type { CampaignMailboxEntry, CampaignMailboxPoolResponse, LaunchChecklistResponse } from "../types";
import { CAMPAIGN_QUERY_KEY } from "./use-campaign";

// Nested under the campaign's own key, so anything that invalidates the
// campaign (enrolling leads, status changes) refreshes these too.
export const CAMPAIGN_LAUNCH_CHECKLIST_QUERY_KEY = (campaignId: string) =>
  [...CAMPAIGN_QUERY_KEY(campaignId), "launch-checklist"] as const;
export const CAMPAIGN_MAILBOX_POOL_QUERY_KEY = (campaignId: string) =>
  [...CAMPAIGN_QUERY_KEY(campaignId), "mailboxes"] as const;

export interface UseLaunchChecklistReturn {
  checklist: LaunchChecklistResponse | undefined;
  isLoading: boolean;
}

/** What must pass before Activate is allowed: mailboxes, an opt-out line in
 * every email, at least one enrolled lead. The server enforces the same list. */
export function useLaunchChecklist(campaignId: string, enabled = true): UseLaunchChecklistReturn {
  const result = useQuery({
    queryKey: CAMPAIGN_LAUNCH_CHECKLIST_QUERY_KEY(campaignId),
    queryFn: ({ signal }) => campaignService.getLaunchChecklist(campaignId, signal),
    enabled: Boolean(campaignId) && enabled,
    staleTime: 0,
  });
  return { checklist: result.data, isLoading: result.isLoading };
}

export interface UseCampaignMailboxPoolReturn {
  pool: CampaignMailboxPoolResponse | undefined;
  isLoading: boolean;
}

export function useCampaignMailboxPool(campaignId: string): UseCampaignMailboxPoolReturn {
  const result = useQuery({
    queryKey: CAMPAIGN_MAILBOX_POOL_QUERY_KEY(campaignId),
    queryFn: ({ signal }) => campaignService.getCampaignMailboxPool(campaignId, signal),
    enabled: Boolean(campaignId),
  });
  return { pool: result.data, isLoading: result.isLoading };
}

export interface UseSetCampaignMailboxPoolReturn {
  savePool: (args: { campaignId: string; mailboxes: CampaignMailboxEntry[] }) => Promise<CampaignMailboxPoolResponse>;
  isSaving: boolean;
}

export function useSetCampaignMailboxPool(): UseSetCampaignMailboxPoolReturn {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: ({ campaignId, mailboxes }: { campaignId: string; mailboxes: CampaignMailboxEntry[] }) =>
      campaignService.setCampaignMailboxPool(campaignId, { mailboxes }),
    onSuccess: (pool, variables) => {
      queryClient.setQueryData(CAMPAIGN_MAILBOX_POOL_QUERY_KEY(variables.campaignId), pool);
      void queryClient.invalidateQueries({ queryKey: CAMPAIGN_LAUNCH_CHECKLIST_QUERY_KEY(variables.campaignId) });
      toast.success("Mailbox pool saved.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { savePool: (args) => mutation.mutateAsync(args), isSaving: mutation.isPending };
}
