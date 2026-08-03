"use client";

import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";

export interface UseCreateBillingPortalSessionReturn {
  createBillingPortalSession: () => void;
  isCreating: boolean;
}

/** Redirects to Stripe's hosted Billing Portal — used for payment-method management (§3 of the architecture doc: keeps card data out of SalesPilot's PCI scope). */
export function useCreateBillingPortalSession(): UseCreateBillingPortalSessionReturn {
  const mutation = useMutation({
    mutationFn: () => billingService.createBillingPortalSession(`${window.location.origin}/settings/billing`),
    onSuccess: (portalUrl) => {
      window.location.href = portalUrl;
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });

  return {
    createBillingPortalSession: () => mutation.mutate(),
    isCreating: mutation.isPending,
  };
}
