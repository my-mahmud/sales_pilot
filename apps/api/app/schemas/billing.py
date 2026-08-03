"""Request/response schemas for the Billing -> Subscription, Plans, Payment
Methods & Invoices API module."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import PlanIntervalEnum

# ─── Requests ──────────────────────────────────────────────────────────────


class CheckoutSessionRequest(BaseModel):
    plan_slug: str = Field(min_length=1, max_length=50)
    interval: PlanIntervalEnum
    success_url: str = Field(min_length=1, max_length=2048)
    cancel_url: str = Field(min_length=1, max_length=2048)


class ChangePlanRequest(BaseModel):
    plan_slug: str = Field(min_length=1, max_length=50)
    interval: PlanIntervalEnum


class BillingPortalRequest(BaseModel):
    return_url: str = Field(min_length=1, max_length=2048)


class PaymentMethodAttachRequest(BaseModel):
    """A reference to a Stripe `PaymentMethod` already created client-side via
    Stripe Elements/`SetupIntent` — this is the only field this request may
    ever carry. Raw card data (a PAN, CVC, etc.) never has a field to land in
    here; see docs/billing-architecture.md §9."""

    stripe_payment_method_id: str = Field(min_length=1, max_length=255)


# ─── Responses ───────────────────────────────────────────────────────────────


class PlanFeatureResponse(BaseModel):
    feature_key: str
    limit_value: int | None
    is_unlimited: bool
    is_enabled: bool


class PlanResponse(BaseModel):
    id: str
    name: str
    slug: str
    description: str | None
    price_monthly: float
    price_annual: float
    currency: str
    is_active: bool
    sort_order: int
    features: list[PlanFeatureResponse]


class SubscriptionPlanSummary(BaseModel):
    id: str
    name: str
    slug: str


class SubscriptionResponse(BaseModel):
    id: str
    organization_id: str
    plan: SubscriptionPlanSummary
    status: str
    interval: str
    stripe_customer_id: str | None
    stripe_subscription_id: str | None
    trial_starts_at: datetime | None
    trial_ends_at: datetime | None
    current_period_start: datetime | None
    current_period_end: datetime | None
    cancelled_at: datetime | None
    cancel_at_period_end: bool
    seats: int
    created_at: datetime
    updated_at: datetime


class CheckoutSessionResponse(BaseModel):
    checkout_url: str


class BillingPortalResponse(BaseModel):
    portal_url: str


class PaymentMethodResponse(BaseModel):
    id: str
    type: str
    brand: str | None
    last4: str | None
    exp_month: int | None
    exp_year: int | None
    is_default: bool
    created_at: datetime


class InvoiceResponse(BaseModel):
    id: str
    status: str
    amount_due: float
    amount_paid: float
    currency: str
    invoice_pdf_url: str | None
    period_start: datetime | None
    period_end: datetime | None
    due_date: datetime | None
    paid_at: datetime | None
    created_at: datetime


class UsageFeatureResponse(BaseModel):
    feature_key: str
    current: int
    limit: int | None
    is_unlimited: bool


class UsageSummaryResponse(BaseModel):
    organization_name: str
    plan_name: str
    plan_slug: str
    subscription_status: str
    billing_cycle: str
    renew_date: datetime | None
    emails_sent_today: int
    emails_remaining_today: int | None
    features: list[UsageFeatureResponse]
