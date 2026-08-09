"use client";

import { useQuery } from "@tanstack/react-query";
import { normalizeApiError } from "@/lib/api/errors";
import { emailSenderService } from "../services/email-sender.service";
import type { MailboxDailyActivityResponse } from "../types";

export const MAILBOX_ACTIVITY_QUERY_KEY = ["email-sender", "mailboxes", "activity"] as const;

/** Sends are dispatched by a once-a-minute scheduler, so a 15s poll keeps the
 * counters feeling live without out-running the thing producing them. */
const REFETCH_MS = 15_000;

export interface UseMailboxActivityReturn {
  activity: MailboxDailyActivityResponse[];
  isLoading: boolean;
  isFetching: boolean;
  isError: boolean;
  errorMessage: string | null;
  refetch: () => void;
}

export function useMailboxActivity(options: { live?: boolean } = {}): UseMailboxActivityReturn {
  const result = useQuery({
    queryKey: MAILBOX_ACTIVITY_QUERY_KEY,
    queryFn: ({ signal }) => emailSenderService.getMailboxDailyActivity(signal),
    refetchInterval: options.live === false ? false : REFETCH_MS,
  });

  return {
    activity: result.data ?? [],
    isLoading: result.isLoading,
    isFetching: result.isFetching,
    isError: result.isError,
    errorMessage: result.error ? normalizeApiError(result.error).message : null,
    refetch: () => void result.refetch(),
  };
}
