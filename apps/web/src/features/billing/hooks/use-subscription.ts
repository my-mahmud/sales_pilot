"use client";

import { useQuery } from "@tanstack/react-query";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";
import type { SubscriptionResponse } from "../types";

export const SUBSCRIPTION_QUERY_KEY = ["billing", "subscription"] as const;

export interface UseSubscriptionReturn {
  subscription: SubscriptionResponse | undefined;
  isLoading: boolean;
  isError: boolean;
  errorMessage: string | null;
  refetch: () => void;
}

/**
 * Subscription state changes on webhook delivery, not on login, so — unlike
 * `organization` — this is never mirrored into the auth store. It stays
 * purely query-cache-driven (default staleTime) and is invalidated
 * explicitly by `useChangePlan`/`useCancelSubscription`/`useResumeSubscription`
 * on success. See `docs/billing-architecture.md` §8.3.
 */
export function useSubscription(): UseSubscriptionReturn {
  const query = useQuery({
    queryKey: SUBSCRIPTION_QUERY_KEY,
    queryFn: ({ signal }) => billingService.getCurrentSubscription(signal),
  });

  return {
    subscription: query.data,
    isLoading: query.isLoading,
    isError: query.isError,
    errorMessage: query.error ? normalizeApiError(query.error).message : null,
    refetch: () => void query.refetch(),
  };
}
