"use client";

import { useQuery } from "@tanstack/react-query";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";
import type { UsageSummaryResponse } from "../types";

export const USAGE_QUERY_KEY = ["billing", "usage"] as const;

export interface UseUsageReturn {
  usage: UsageSummaryResponse | undefined;
  isLoading: boolean;
  isError: boolean;
  errorMessage: string | null;
  refetch: () => void;
}

export function useUsage(): UseUsageReturn {
  const query = useQuery({
    queryKey: USAGE_QUERY_KEY,
    queryFn: ({ signal }) => billingService.getUsage(signal),
  });

  return {
    usage: query.data,
    isLoading: query.isLoading,
    isError: query.isError,
    errorMessage: query.error ? normalizeApiError(query.error).message : null,
    refetch: () => void query.refetch(),
  };
}
