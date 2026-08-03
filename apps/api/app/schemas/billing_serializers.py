"""ORM -> response-schema mapping for the Billing -> Subscription, Plans,
Payment Methods & Invoices API module."""

from app.models.remaining_domains import Invoice, PaymentMethod, Plan, PlanFeature, Subscription
from app.schemas.billing import (
    InvoiceResponse,
    PaymentMethodResponse,
    PlanFeatureResponse,
    PlanResponse,
    SubscriptionPlanSummary,
    SubscriptionResponse,
    UsageFeatureResponse,
    UsageSummaryResponse,
)
from app.services.billing.entitlement_service import UsageSummary


def serialize_plan_feature(feature: PlanFeature) -> PlanFeatureResponse:
    return PlanFeatureResponse(
        feature_key=feature.feature_key,
        limit_value=feature.limit_value,
        is_unlimited=feature.is_unlimited,
        is_enabled=feature.is_enabled,
    )


def serialize_plan(plan: Plan) -> PlanResponse:
    return PlanResponse(
        id=str(plan.id),
        name=plan.name,
        slug=plan.slug,
        description=plan.description,
        price_monthly=plan.price_monthly,
        price_annual=plan.price_annual,
        currency=plan.currency,
        is_active=plan.is_active,
        sort_order=plan.sort_order,
        features=[serialize_plan_feature(f) for f in plan.plan_features],
    )


def serialize_subscription(subscription: Subscription) -> SubscriptionResponse:
    return SubscriptionResponse(
        id=str(subscription.id),
        organization_id=str(subscription.organization_id),
        plan=SubscriptionPlanSummary(
            id=str(subscription.plan.id), name=subscription.plan.name, slug=subscription.plan.slug
        ),
        status=subscription.status,
        interval=subscription.interval,
        stripe_customer_id=subscription.stripe_customer_id,
        stripe_subscription_id=subscription.stripe_subscription_id,
        trial_starts_at=subscription.trial_starts_at,
        trial_ends_at=subscription.trial_ends_at,
        current_period_start=subscription.current_period_start,
        current_period_end=subscription.current_period_end,
        cancelled_at=subscription.cancelled_at,
        cancel_at_period_end=subscription.cancel_at_period_end,
        seats=subscription.seats,
        created_at=subscription.created_at,
        updated_at=subscription.updated_at,
    )


def serialize_payment_method(payment_method: PaymentMethod) -> PaymentMethodResponse:
    return PaymentMethodResponse(
        id=str(payment_method.id),
        type=payment_method.type,
        brand=payment_method.brand,
        last4=payment_method.last4,
        exp_month=payment_method.exp_month,
        exp_year=payment_method.exp_year,
        is_default=payment_method.is_default,
        created_at=payment_method.created_at,
    )


def serialize_usage_summary(summary: UsageSummary) -> UsageSummaryResponse:
    return UsageSummaryResponse(
        organization_name=summary.organization_name,
        plan_name=summary.plan_name,
        plan_slug=summary.plan_slug,
        subscription_status=summary.subscription_status,
        billing_cycle=summary.interval,
        renew_date=summary.current_period_end,
        emails_sent_today=summary.emails_sent_today,
        emails_remaining_today=summary.emails_remaining_today,
        features=[
            UsageFeatureResponse(
                feature_key=f.feature_key, current=f.current, limit=f.limit, is_unlimited=f.is_unlimited
            )
            for f in summary.features
        ],
    )


def serialize_invoice(invoice: Invoice) -> InvoiceResponse:
    return InvoiceResponse(
        id=str(invoice.id),
        status=invoice.status,
        amount_due=invoice.amount_due,
        amount_paid=invoice.amount_paid,
        currency=invoice.currency,
        invoice_pdf_url=invoice.invoice_pdf_url,
        period_start=invoice.period_start,
        period_end=invoice.period_end,
        due_date=invoice.due_date,
        paid_at=invoice.paid_at,
        created_at=invoice.created_at,
    )
