"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { normalizeApiError } from "@/lib/api/errors";
import { billingService } from "../services/billing.service";
import { PAYMENT_METHODS_QUERY_KEY } from "./use-payment-methods";

export interface UseAddPaymentMethodReturn {
  addPaymentMethod: (stripePaymentMethodId: string) => Promise<void>;
  isAdding: boolean;
}

export function useAddPaymentMethod(): UseAddPaymentMethodReturn {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (stripePaymentMethodId: string) => billingService.addPaymentMethod(stripePaymentMethodId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: PAYMENT_METHODS_QUERY_KEY });
      toast.success("Payment method added.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });

  return {
    addPaymentMethod: (id) => mutation.mutateAsync(id).then(() => undefined),
    isAdding: mutation.isPending,
  };
}

export interface UseDeletePaymentMethodReturn {
  deletePaymentMethod: (id: string) => Promise<void>;
  isDeleting: boolean;
}

export function useDeletePaymentMethod(): UseDeletePaymentMethodReturn {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (id: string) => billingService.deletePaymentMethod(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: PAYMENT_METHODS_QUERY_KEY });
      toast.success("Payment method removed.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });

  return {
    deletePaymentMethod: (id) => mutation.mutateAsync(id),
    isDeleting: mutation.isPending,
  };
}

export interface UseSetDefaultPaymentMethodReturn {
  setDefaultPaymentMethod: (id: string) => Promise<void>;
  isSettingDefault: boolean;
}

export function useSetDefaultPaymentMethod(): UseSetDefaultPaymentMethodReturn {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (id: string) => billingService.setDefaultPaymentMethod(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: PAYMENT_METHODS_QUERY_KEY });
      toast.success("Default payment method changed.");
    },
    onError: (error) => toast.error(normalizeApiError(error).message),
  });

  return {
    setDefaultPaymentMethod: (id) => mutation.mutateAsync(id).then(() => undefined),
    isSettingDefault: mutation.isPending,
  };
}
