"use client";

import { useQuery } from "@tanstack/react-query";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";
import type { PlanResponse } from "../types";

export const PLANS_QUERY_KEY = ["billing", "plans"] as const;

export interface UsePlansReturn {
  plans: PlanResponse[];
  isLoading: boolean;
  isError: boolean;
  errorMessage: string | null;
}

/** Pricing-grid data — rarely changes, so this is cached far longer than the default query staleTime rather than refetched on every mount. */
export function usePlans(): UsePlansReturn {
  const query = useQuery({
    queryKey: PLANS_QUERY_KEY,
    queryFn: ({ signal }) => billingService.getPlans(signal),
    staleTime: 5 * 60_000,
  });

  return {
    plans: query.data ?? [],
    isLoading: query.isLoading,
    isError: query.isError,
    errorMessage: query.error ? normalizeApiError(query.error).message : null,
  };
}
