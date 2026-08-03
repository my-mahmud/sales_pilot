"use client";

import { useQuery } from "@tanstack/react-query";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";
import type { PaymentMethodResponse } from "../types";

export const PAYMENT_METHODS_QUERY_KEY = ["billing", "payment-methods"] as const;

export interface UsePaymentMethodsReturn {
  paymentMethods: PaymentMethodResponse[];
  isLoading: boolean;
  isError: boolean;
  errorMessage: string | null;
}

export function usePaymentMethods(): UsePaymentMethodsReturn {
  const query = useQuery({
    queryKey: PAYMENT_METHODS_QUERY_KEY,
    queryFn: ({ signal }) => billingService.getPaymentMethods(signal),
  });

  return {
    paymentMethods: query.data ?? [],
    isLoading: query.isLoading,
    isError: query.isError,
    errorMessage: query.error ? normalizeApiError(query.error).message : null,
  };
}
