"use client";

import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";
import type { PlanInterval } from "../types";

export interface UseCreateCheckoutSessionReturn {
  createCheckoutSession: (args: { planSlug: string; interval: PlanInterval }) => void;
  isCreating: boolean;
}

/** Stripe Checkout is a hosted redirect, not an in-app render — success navigates the whole page to the returned URL. */
export function useCreateCheckoutSession(): UseCreateCheckoutSessionReturn {
  const mutation = useMutation({
    mutationFn: ({ planSlug, interval }: { planSlug: string; interval: PlanInterval }) =>
      billingService.createCheckoutSession(planSlug, interval),
    onSuccess: (checkoutUrl) => {
      window.location.href = checkoutUrl;
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });

  return {
    createCheckoutSession: (args) => mutation.mutate(args),
    isCreating: mutation.isPending,
  };
}
