export type PlanInterval = "monthly" | "annual";

export type SubscriptionStatus = "trialing" | "active" | "past_due" | "cancelled" | "paused" | "incomplete";

export type InvoiceStatus = "draft" | "open" | "paid" | "void" | "uncollectible";

export interface PlanFeatureResponse {
  feature_key: string;
  limit_value: number | null;
  is_unlimited: boolean;
  is_enabled: boolean;
}

export interface PlanResponse {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  price_monthly: number;
  price_annual: number;
  currency: string;
  is_active: boolean;
  sort_order: number;
  features: PlanFeatureResponse[];
}

export interface SubscriptionPlanSummary {
  id: string;
  name: string;
  slug: string;
}

export interface SubscriptionResponse {
  id: string;
  organization_id: string;
  plan: SubscriptionPlanSummary;
  status: SubscriptionStatus;
  interval: PlanInterval;
  stripe_customer_id: string | null;
  stripe_subscription_id: string | null;
  trial_starts_at: string | null;
  trial_ends_at: string | null;
  current_period_start: string | null;
  current_period_end: string | null;
  cancelled_at: string | null;
  cancel_at_period_end: boolean;
  seats: number;
  created_at: string;
  updated_at: string;
}

export interface CheckoutSessionResponse {
  checkout_url: string;
}

export interface BillingPortalResponse {
  portal_url: string;
}

export interface PaymentMethodResponse {
  id: string;
  type: string;
  brand: string | null;
  last4: string | null;
  exp_month: number | null;
  exp_year: number | null;
  is_default: boolean;
  created_at: string;
}

export interface InvoiceResponse {
  id: string;
  status: InvoiceStatus;
  amount_due: number;
  amount_paid: number;
  currency: string;
  invoice_pdf_url: string | null;
  period_start: string | null;
  period_end: string | null;
  due_date: string | null;
  paid_at: string | null;
  created_at: string;
}

export interface UsageFeatureResponse {
  feature_key: string;
  current: number;
  limit: number | null;
  is_unlimited: boolean;
}

export interface UsageSummaryResponse {
  organization_name: string;
  plan_name: string;
  plan_slug: string;
  subscription_status: SubscriptionStatus;
  billing_cycle: PlanInterval;
  renew_date: string | null;
  emails_sent_today: number;
  emails_remaining_today: number | null;
  features: UsageFeatureResponse[];
}

export interface PaginationMeta {
  page: number;
  page_size: number;
  total: number;
}
