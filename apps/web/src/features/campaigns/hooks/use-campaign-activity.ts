"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { campaignService } from "../services/campaign.service";
import type { CampaignActivityQuery, CampaignStepRunResponse, PaginationMeta } from "../types";

export const CAMPAIGN_ACTIVITY_QUERY_KEY = (campaignId: string, query: CampaignActivityQuery = {}) =>
  ["campaigns", "activity", campaignId, query] as const;

/** How often the monitor re-reads while the campaign is live. Steps in an
 * autonomous sequence can be a couple of minutes apart, so anything slower
 * than this makes the feed look frozen; anything faster is wasted traffic
 * against a scheduler that only ticks once a minute anyway. */
const LIVE_REFETCH_MS = 5_000;

export interface UseCampaignActivityReturn {
  runs: CampaignStepRunResponse[];
  meta: PaginationMeta;
  isLoading: boolean;
  isFetching: boolean;
  isError: boolean;
  errorMessage: string | null;
  refetch: () => void;
}

export function useCampaignActivity(
  campaignId: string,
  query: CampaignActivityQuery = {},
  options: { live?: boolean } = {},
): UseCampaignActivityReturn {
  const result = useQuery({
    queryKey: CAMPAIGN_ACTIVITY_QUERY_KEY(campaignId, query),
    queryFn: ({ signal }) => campaignService.getCampaignActivity(campaignId, query, signal),
    enabled: Boolean(campaignId),
    refetchInterval: options.live ? LIVE_REFETCH_MS : false,
  });

  return {
    runs: result.data?.runs ?? [],
    meta: result.data?.meta ?? { page: query.page ?? 1, page_size: query.page_size ?? 50, total: 0 },
    isLoading: result.isLoading,
    isFetching: result.isFetching,
    isError: result.isError,
    errorMessage: result.error ? normalizeApiError(result.error).message : null,
    refetch: () => void result.refetch(),
  };
}

export interface UseRetryStepRunReturn {
  retryStepRun: (runId: string) => Promise<CampaignStepRunResponse>;
  isRetrying: boolean;
}

export function useRetryStepRun(campaignId: string): UseRetryStepRunReturn {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (runId: string) => campaignService.retryCampaignStepRun(runId),
    onSuccess: () => {
      toast.success("Step queued for retry.");
      void queryClient.invalidateQueries({ queryKey: ["campaigns", "activity", campaignId] });
      void queryClient.invalidateQueries({ queryKey: ["campaigns", "dashboard", campaignId] });
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });
  return { retryStepRun: (runId) => mutation.mutateAsync(runId), isRetrying: mutation.isPending };
}
