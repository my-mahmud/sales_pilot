"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";
import { SUBSCRIPTION_QUERY_KEY } from "./use-subscription";
import { USAGE_QUERY_KEY } from "./use-usage";

export interface UseCancelSubscriptionReturn {
  cancelSubscription: () => Promise<void>;
  isCancelling: boolean;
}

/** Schedules cancellation at period end (`cancel_at_period_end=true`) — access continues until then, matching Stripe's own semantics. */
export function useCancelSubscription(): UseCancelSubscriptionReturn {
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: () => billingService.cancelSubscription(),
    // The response here reflects the request Stripe just accepted, not
    // necessarily the durable local row — `cancel_at_period_end` is written
    // by the `customer.subscription.updated` webhook, which can land a beat
    // after this call returns (see `SubscriptionService.cancel_subscription`'s
    // module docstring). Writing this response straight into the cache would
    // risk showing stale ("not yet cancelled") state right after a successful
    // cancel, so this only invalidates — once immediately, and once more
    // shortly after to pick up the webhook's update — rather than trusting
    // the mutation's own response as ground truth.
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: SUBSCRIPTION_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: USAGE_QUERY_KEY });
      setTimeout(() => {
        void queryClient.invalidateQueries({ queryKey: SUBSCRIPTION_QUERY_KEY });
        void queryClient.invalidateQueries({ queryKey: USAGE_QUERY_KEY });
      }, 2000);
      toast.success("Subscription will cancel at the end of the current billing period.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });

  return {
    cancelSubscription: () => mutation.mutateAsync().then(() => undefined),
    isCancelling: mutation.isPending,
  };
}
