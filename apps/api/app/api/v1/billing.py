import uuid

from fastapi import APIRouter, Depends, Query, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_organization, get_current_user, require_permission
from app.core.redis import get_redis
from app.database.session import get_db
from app.models.identity.models import Organization, User
from app.schemas.billing import (
    BillingPortalRequest,
    BillingPortalResponse,
    ChangePlanRequest,
    CheckoutSessionRequest,
    CheckoutSessionResponse,
    InvoiceResponse,
    PaymentMethodAttachRequest,
    PaymentMethodResponse,
    PlanResponse,
    SubscriptionResponse,
    UsageSummaryResponse,
)
from app.schemas.billing_serializers import (
    serialize_invoice,
    serialize_payment_method,
    serialize_plan,
    serialize_subscription,
    serialize_usage_summary,
)
from app.schemas.common import ApiResponse
from app.services.billing.entitlement_service import EntitlementService
from app.services.billing.invoice_service import InvoiceService
from app.services.billing.payment_method_service import PaymentMethodService
from app.services.billing.plan_service import PlanService
from app.services.billing.subscription_service import SubscriptionService

router = APIRouter(prefix="/billing", tags=["billing"])


# ─── Plans (any authenticated user — no billing permission required) ───────


@router.get("/plans", response_model=ApiResponse[list[PlanResponse]])
async def list_plans(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PlanResponse]]:
    plans = await PlanService(db).list_plans()
    return ApiResponse(data=[serialize_plan(p) for p in plans])


# ─── Subscription ────────────────────────────────────────────────────────────


@router.get("/subscription", response_model=ApiResponse[SubscriptionResponse])
async def get_subscription(
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SubscriptionResponse]:
    subscription = await SubscriptionService(db).get_current_subscription(organization.id)
    return ApiResponse(data=serialize_subscription(subscription))


@router.get("/usage", response_model=ApiResponse[UsageSummaryResponse])
async def get_usage(
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "read")),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> ApiResponse[UsageSummaryResponse]:
    summary = await EntitlementService(db, redis).get_usage_summary(organization.id)
    return ApiResponse(data=serialize_usage_summary(summary))


@router.post("/subscription/checkout", response_model=ApiResponse[CheckoutSessionResponse])
async def create_checkout_session(
    payload: CheckoutSessionRequest,
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CheckoutSessionResponse]:
    checkout_url = await SubscriptionService(db).create_checkout_session(
        organization=organization, plan_slug=payload.plan_slug, interval=payload.interval,
        success_url=payload.success_url, cancel_url=payload.cancel_url, actor=user,
    )
    return ApiResponse(data=CheckoutSessionResponse(checkout_url=checkout_url), message="Checkout session created.")


@router.post("/subscription/change-plan", response_model=ApiResponse[SubscriptionResponse])
async def change_plan(
    payload: ChangePlanRequest,
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SubscriptionResponse]:
    subscription = await SubscriptionService(db).change_plan(
        organization_id=organization.id, new_plan_slug=payload.plan_slug, interval=payload.interval, actor=user,
    )
    return ApiResponse(data=serialize_subscription(subscription), message="Plan change requested.")


@router.post("/subscription/cancel", response_model=ApiResponse[SubscriptionResponse])
async def cancel_subscription(
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SubscriptionResponse]:
    subscription = await SubscriptionService(db).cancel_subscription(organization_id=organization.id, actor=user)
    return ApiResponse(data=serialize_subscription(subscription), message="Subscription cancellation requested.")


@router.post("/subscription/resume", response_model=ApiResponse[SubscriptionResponse])
async def resume_subscription(
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SubscriptionResponse]:
    subscription = await SubscriptionService(db).resume_subscription(organization_id=organization.id, actor=user)
    return ApiResponse(data=serialize_subscription(subscription), message="Subscription resumed.")


# ─── Payment methods ─────────────────────────────────────────────────────────


@router.get("/payment-methods", response_model=ApiResponse[list[PaymentMethodResponse]])
async def list_payment_methods(
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PaymentMethodResponse]]:
    methods = await PaymentMethodService(db).list_payment_methods(organization.id)
    return ApiResponse(data=[serialize_payment_method(m) for m in methods])


@router.post(
    "/payment-methods", response_model=ApiResponse[PaymentMethodResponse], status_code=status.HTTP_201_CREATED
)
async def add_payment_method(
    payload: PaymentMethodAttachRequest,
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PaymentMethodResponse]:
    payment_method = await PaymentMethodService(db).add_payment_method(
        organization_id=organization.id, stripe_payment_method_id=payload.stripe_payment_method_id, actor=user,
    )
    return ApiResponse(data=serialize_payment_method(payment_method), message="Payment method added.")


@router.delete("/payment-methods/{payment_method_id}", response_model=ApiResponse[None])
async def delete_payment_method(
    payment_method_id: uuid.UUID,
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    await PaymentMethodService(db).delete_payment_method(
        organization_id=organization.id, payment_method_id=payment_method_id, actor=user,
    )
    return ApiResponse(message="Payment method removed.")


@router.post("/payment-methods/{payment_method_id}/default", response_model=ApiResponse[PaymentMethodResponse])
async def set_default_payment_method(
    payment_method_id: uuid.UUID,
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PaymentMethodResponse]:
    payment_method = await PaymentMethodService(db).set_default_payment_method(
        organization_id=organization.id, payment_method_id=payment_method_id, actor=user,
    )
    return ApiResponse(data=serialize_payment_method(payment_method), message="Default payment method changed.")


# ─── Invoices ────────────────────────────────────────────────────────────────


@router.get("/invoices", response_model=ApiResponse[list[InvoiceResponse]])
async def list_invoices(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "read")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[InvoiceResponse]]:
    invoices, total = await InvoiceService(db).list_invoices(organization.id, page=page, page_size=page_size)
    return ApiResponse(
        data=[serialize_invoice(i) for i in invoices], meta={"page": page, "page_size": page_size, "total": total}
    )


# ─── Billing portal ──────────────────────────────────────────────────────────


@router.post("/portal", response_model=ApiResponse[BillingPortalResponse])
async def create_billing_portal_session(
    payload: BillingPortalRequest,
    organization: Organization = Depends(get_current_organization),
    user: User = Depends(require_permission("billing", "manage")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BillingPortalResponse]:
    portal_url = await SubscriptionService(db).create_billing_portal_session(
        organization_id=organization.id, return_url=payload.return_url,
    )
    return ApiResponse(data=BillingPortalResponse(portal_url=portal_url), message="Billing portal session created.")
