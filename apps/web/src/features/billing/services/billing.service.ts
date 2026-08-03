import { apiClient } from "@/lib/api/client";
import type { ApiResponse } from "@/types/api";
import type {
  BillingPortalResponse,
  InvoiceResponse,
  PaginationMeta,
  PaymentMethodResponse,
  PlanInterval,
  PlanResponse,
  SubscriptionResponse,
  UsageSummaryResponse,
} from "../types";

export async function getPlans(signal?: AbortSignal): Promise<PlanResponse[]> {
  const { data } = await apiClient.get<ApiResponse<PlanResponse[]>>("/billing/plans", { signal });
  return data.data ?? [];
}

export async function getCurrentSubscription(signal?: AbortSignal): Promise<SubscriptionResponse> {
  const { data } = await apiClient.get<ApiResponse<SubscriptionResponse>>("/billing/subscription", { signal });
  if (!data.data) throw new Error("Subscription not found.");
  return data.data;
}

/** Success/cancel redirect back to `/settings/billing`, resolved from the current origin so this works unchanged across environments. */
export async function createCheckoutSession(planSlug: string, interval: PlanInterval): Promise<string> {
  const returnUrl = `${window.location.origin}/settings/billing`;
  const { data } = await apiClient.post<ApiResponse<{ checkout_url: string }>>("/billing/subscription/checkout", {
    plan_slug: planSlug,
    interval,
    success_url: `${returnUrl}?checkout=success`,
    cancel_url: `${returnUrl}?checkout=cancel`,
  });
  if (!data.data) throw new Error("Checkout session creation failed.");
  return data.data.checkout_url;
}

export async function changePlan(planSlug: string, interval: PlanInterval): Promise<SubscriptionResponse> {
  const { data } = await apiClient.post<ApiResponse<SubscriptionResponse>>("/billing/subscription/change-plan", {
    plan_slug: planSlug,
    interval,
  });
  if (!data.data) throw new Error("Plan change failed.");
  return data.data;
}

export async function cancelSubscription(): Promise<SubscriptionResponse> {
  const { data } = await apiClient.post<ApiResponse<SubscriptionResponse>>("/billing/subscription/cancel");
  if (!data.data) throw new Error("Subscription cancellation failed.");
  return data.data;
}

export async function resumeSubscription(): Promise<SubscriptionResponse> {
  const { data } = await apiClient.post<ApiResponse<SubscriptionResponse>>("/billing/subscription/resume");
  if (!data.data) throw new Error("Subscription resume failed.");
  return data.data;
}

export async function getPaymentMethods(signal?: AbortSignal): Promise<PaymentMethodResponse[]> {
  const { data } = await apiClient.get<ApiResponse<PaymentMethodResponse[]>>("/billing/payment-methods", { signal });
  return data.data ?? [];
}

export async function addPaymentMethod(stripePaymentMethodId: string): Promise<PaymentMethodResponse> {
  const { data } = await apiClient.post<ApiResponse<PaymentMethodResponse>>("/billing/payment-methods", {
    stripe_payment_method_id: stripePaymentMethodId,
  });
  if (!data.data) throw new Error("Payment method could not be added.");
  return data.data;
}

export async function deletePaymentMethod(id: string): Promise<void> {
  await apiClient.delete(`/billing/payment-methods/${id}`);
}

export async function setDefaultPaymentMethod(id: string): Promise<PaymentMethodResponse> {
  const { data } = await apiClient.post<ApiResponse<PaymentMethodResponse>>(`/billing/payment-methods/${id}/default`);
  if (!data.data) throw new Error("Default payment method could not be set.");
  return data.data;
}

export async function getInvoices(
  page = 1,
  pageSize = 25,
  signal?: AbortSignal,
): Promise<{ invoices: InvoiceResponse[]; meta: PaginationMeta }> {
  const { data } = await apiClient.get<ApiResponse<InvoiceResponse[]>>("/billing/invoices", {
    params: { page, page_size: pageSize },
    signal,
  });
  return {
    invoices: data.data ?? [],
    meta: (data.meta as unknown as PaginationMeta) ?? { page, page_size: pageSize, total: 0 },
  };
}

export async function createBillingPortalSession(returnUrl: string): Promise<string> {
  const { data } = await apiClient.post<ApiResponse<BillingPortalResponse>>("/billing/portal", {
    return_url: returnUrl,
  });
  if (!data.data) throw new Error("Billing portal session creation failed.");
  return data.data.portal_url;
}

export async function getUsage(signal?: AbortSignal): Promise<UsageSummaryResponse> {
  const { data } = await apiClient.get<ApiResponse<UsageSummaryResponse>>("/billing/usage", { signal });
  if (!data.data) throw new Error("Usage summary not found.");
  return data.data;
}

export const billingService = {
  getPlans,
  getCurrentSubscription,
  createCheckoutSession,
  changePlan,
  cancelSubscription,
  resumeSubscription,
  getPaymentMethods,
  addPaymentMethod,
  deletePaymentMethod,
  setDefaultPaymentMethod,
  getInvoices,
  createBillingPortalSession,
  getUsage,
};
