"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";
import type { PlanInterval, SubscriptionResponse } from "../types";
import { SUBSCRIPTION_QUERY_KEY } from "./use-subscription";
import { USAGE_QUERY_KEY } from "./use-usage";

export interface UseChangePlanReturn {
  changePlan: (args: { planSlug: string; interval: PlanInterval }) => Promise<SubscriptionResponse>;
  isChanging: boolean;
}

export function useChangePlan(): UseChangePlanReturn {
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: ({ planSlug, interval }: { planSlug: string; interval: PlanInterval }) =>
      billingService.changePlan(planSlug, interval),
    // Same staleness caveat as `useCancelSubscription`: for an org with a
    // live Stripe subscription, the new `plan_id` is written by the
    // `customer.subscription.updated` webhook, not this response (see
    // `SubscriptionService.change_plan`'s module docstring) — invalidate
    // instead of trusting the mutation's own response as ground truth, and
    // invalidate again shortly after to pick up the webhook's update.
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: SUBSCRIPTION_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: USAGE_QUERY_KEY });
      setTimeout(() => {
        void queryClient.invalidateQueries({ queryKey: SUBSCRIPTION_QUERY_KEY });
        void queryClient.invalidateQueries({ queryKey: USAGE_QUERY_KEY });
      }, 2000);
      toast.success("Plan change requested.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });

  return {
    changePlan: (args) => mutation.mutateAsync(args),
    isChanging: mutation.isPending,
  };
}
