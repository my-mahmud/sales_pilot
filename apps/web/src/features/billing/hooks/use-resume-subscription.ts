"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";
import { SUBSCRIPTION_QUERY_KEY } from "./use-subscription";
import { USAGE_QUERY_KEY } from "./use-usage";

export interface UseResumeSubscriptionReturn {
  resumeSubscription: () => Promise<void>;
  isResuming: boolean;
}

/** Clears `cancel_at_period_end` — no new checkout needed since the underlying Stripe subscription was never actually cancelled. */
export function useResumeSubscription(): UseResumeSubscriptionReturn {
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: () => billingService.resumeSubscription(),
    // Same staleness caveat as `useCancelSubscription` — `cancel_at_period_end`
    // clearing is written by the webhook, not this response, so this
    // invalidates (immediately and once more shortly after) instead of
    // trusting the mutation's own response as ground truth.
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: SUBSCRIPTION_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: USAGE_QUERY_KEY });
      setTimeout(() => {
        void queryClient.invalidateQueries({ queryKey: SUBSCRIPTION_QUERY_KEY });
        void queryClient.invalidateQueries({ queryKey: USAGE_QUERY_KEY });
      }, 2000);
      toast.success("Subscription resumed.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });

  return {
    resumeSubscription: () => mutation.mutateAsync().then(() => undefined),
    isResuming: mutation.isPending,
  };
}
