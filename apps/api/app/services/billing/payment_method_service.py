"""
Billing -> Payment Methods. Delegates every Stripe-side call to
`PaymentProvider`, syncing the local `PaymentMethod` row alongside it — the
webhook handler (`payment_method.attached`/`.detached`) will also sync the
same row, idempotently, when Stripe's own event arrives.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import NotFoundError, SubscriptionNotFoundError, ValidationError
from app.models.enums import AuditActionEnum
from app.models.identity.models import User
from app.models.remaining_domains import PaymentMethod
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.payment_method_repository import PaymentMethodRepository
from app.repositories.subscription_repository import SubscriptionRepository
from app.services.billing.payment_provider import get_payment_provider


class PaymentMethodService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.payment_methods = PaymentMethodRepository(db)
        self.subscriptions = SubscriptionRepository(db)
        self.audit_log = AuditLogRepository(db)

    async def list_payment_methods(self, organization_id: uuid.UUID) -> list[PaymentMethod]:
        return await self.payment_methods.list_for_organization(organization_id)

    async def add_payment_method(
        self, *, organization_id: uuid.UUID, stripe_payment_method_id: str, actor: User,
    ) -> PaymentMethod:
        subscription = await self.subscriptions.get_by_organization_id(organization_id)
        if subscription is None or not subscription.stripe_customer_id:
            raise SubscriptionNotFoundError(
                "This organization has no billing customer yet — start a checkout first."
            )

        provider = get_payment_provider()
        provider_payment_method = await provider.attach_payment_method(
            customer_id=subscription.stripe_customer_id, payment_method_id=stripe_payment_method_id,
        )

        existing = await self.payment_methods.list_for_organization(organization_id)
        is_first = len(existing) == 0
        payment_method = await self.payment_methods.create(
            organization_id=organization_id,
            stripe_payment_method_id=provider_payment_method.id,
            type=provider_payment_method.type,
            brand=provider_payment_method.brand,
            last4=provider_payment_method.last4,
            exp_month=provider_payment_method.exp_month,
            exp_year=provider_payment_method.exp_year,
            is_default=is_first,
        )
        if is_first:
            await provider.set_default_payment_method(
                customer_id=subscription.stripe_customer_id,
                payment_method_id=payment_method.stripe_payment_method_id,
            )

        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.BILLING_CHANGE, resource_type="payment_method", resource_id=payment_method.id,
            changes={"event": "payment_method_added", "brand": payment_method.brand, "last4": payment_method.last4},
        )
        await self.db.commit()
        return payment_method

    async def delete_payment_method(
        self, *, organization_id: uuid.UUID, payment_method_id: uuid.UUID, actor: User,
    ) -> None:
        payment_method = await self.payment_methods.get_by_id(payment_method_id, organization_id)
        if payment_method is None:
            raise NotFoundError("Payment method not found.")

        if payment_method.is_default:
            others = await self.payment_methods.list_for_organization(organization_id)
            if len(others) > 1:
                raise ValidationError(
                    "This is the default payment method. Set a different one as default before removing it."
                )

        provider = get_payment_provider()
        await provider.detach_payment_method(payment_method_id=payment_method.stripe_payment_method_id)
        await self.payment_methods.soft_delete(payment_method)

        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.BILLING_CHANGE, resource_type="payment_method", resource_id=payment_method.id,
            changes={"event": "payment_method_removed"},
        )
        await self.db.commit()

    async def set_default_payment_method(
        self, *, organization_id: uuid.UUID, payment_method_id: uuid.UUID, actor: User,
    ) -> PaymentMethod:
        payment_method = await self.payment_methods.get_by_id(payment_method_id, organization_id)
        if payment_method is None:
            raise NotFoundError("Payment method not found.")

        subscription = await self.subscriptions.get_by_organization_id(organization_id)
        if subscription is not None and subscription.stripe_customer_id:
            provider = get_payment_provider()
            await provider.set_default_payment_method(
                customer_id=subscription.stripe_customer_id,
                payment_method_id=payment_method.stripe_payment_method_id,
            )

        payment_method = await self.payment_methods.set_default(payment_method)

        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.BILLING_CHANGE, resource_type="payment_method", resource_id=payment_method.id,
            changes={"event": "default_payment_method_changed"},
        )
        await self.db.commit()
        return payment_method
