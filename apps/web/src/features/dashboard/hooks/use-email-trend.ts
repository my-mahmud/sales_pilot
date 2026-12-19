"use client";

import { useMemo } from "react";
import { useEmailPerformanceAnalytics } from "@/features/analytics/hooks/use-email-performance-analytics";
import { EMPTY_TOTALS, fillDays, subtract, totalsOf, type EmailTotals, type EmailTrendPoint } from "../utils/email-trend";

export { emailRates, toWeekly, type EmailTotals, type EmailTrendPoint } from "../utils/email-trend";

export interface UseEmailTrendReturn {
  current: EmailTotals;
  previous: EmailTotals;
  /** One point per day of the current window, zero-filled. */
  daily: EmailTrendPoint[];
  isLoading: boolean;
  isError: boolean;
  errorMessage: string | null;
  refetch: () => void;
}

/**
 * Email numbers for the last `days` days and the `days` before that.
 * The API has no "previous period" parameter, so this asks for both
 * windows (N and 2N days) and takes the difference.
 */
export function useEmailTrend(days: number): UseEmailTrendReturn {
  const now = useEmailPerformanceAnalytics({ days });
  const both = useEmailPerformanceAnalytics({ days: Math.min(365, days * 2) });

  return useMemo(() => {
    const current = totalsOf(now.analytics);
    return {
      current,
      previous: both.analytics ? subtract(totalsOf(both.analytics), current) : EMPTY_TOTALS,
      daily: fillDays(now.analytics, days),
      isLoading: now.isLoading || both.isLoading,
      isError: now.isError,
      errorMessage: now.errorMessage,
      refetch: () => {
        now.refetch();
        both.refetch();
      },
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- refetch closures are stable per query
  }, [now.analytics, both.analytics, now.isLoading, both.isLoading, now.isError, now.errorMessage, days]);
}
