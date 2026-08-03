import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import PlanIntervalEnum, SubscriptionStatusEnum
from app.models.remaining_domains import Subscription


class SubscriptionRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_organization_id(self, organization_id: uuid.UUID) -> Subscription | None:
        return await self.db.scalar(
            select(Subscription)
            .options(selectinload(Subscription.plan))
            .where(Subscription.organization_id == organization_id)
        )

    async def create(
        self, *, organization_id: uuid.UUID, plan_id: uuid.UUID, status: str, interval: PlanIntervalEnum,
        **fields: Any,
    ) -> Subscription:
        subscription = Subscription(
            organization_id=organization_id, plan_id=plan_id, status=status, interval=interval.value, **fields
        )
        self.db.add(subscription)
        await self.db.flush()
        return subscription

    async def update(self, subscription: Subscription, changes: dict[str, Any]) -> Subscription:
        for field, value in changes.items():
            setattr(subscription, field, value)
        await self.db.flush()
        return subscription

    async def get_by_stripe_subscription_id(self, stripe_subscription_id: str) -> Subscription | None:
        return await self.db.scalar(
            select(Subscription).where(Subscription.stripe_subscription_id == stripe_subscription_id)
        )

    async def get_by_stripe_customer_id(self, stripe_customer_id: str) -> Subscription | None:
        return await self.db.scalar(
            select(Subscription).where(Subscription.stripe_customer_id == stripe_customer_id)
        )

    async def list_past_due(self) -> list[Subscription]:
        result = await self.db.scalars(
            select(Subscription).where(Subscription.status == SubscriptionStatusEnum.PAST_DUE.value)
        )
        return list(result)

    async def upsert_from_stripe(
        self,
        *,
        organization_id: uuid.UUID,
        stripe_subscription_id: str,
        stripe_customer_id: str,
        plan_id: uuid.UUID,
        status: str,
        interval: PlanIntervalEnum,
        current_period_start: datetime | None,
        current_period_end: datetime | None,
        cancel_at_period_end: bool,
        last_event_created_at: int | None,
    ) -> Subscription:
        """Create-or-update by `organization_id` (1:1, per the model
        docstring). `OrganizationService.create_with_owner_role` already
        seeds a Free-plan `Subscription` row for every org at creation time
        (design doc §4), so the `subscription is None` branch below is a
        defensive fallback — e.g. a webhook for an org whose Free plan
        wasn't seeded (the free-plan lookup there is itself best-effort) —
        not the common path. The common path is the `else` branch: update
        the existing row in place as Stripe events arrive."""
        subscription = await self.get_by_organization_id(organization_id)
        metadata = dict((subscription.metadata_ if subscription else None) or {})
        if last_event_created_at is not None:
            metadata["last_stripe_event_created_at"] = last_event_created_at

        if subscription is None:
            subscription = Subscription(
                organization_id=organization_id, plan_id=plan_id, status=status, interval=interval.value,
                stripe_subscription_id=stripe_subscription_id, stripe_customer_id=stripe_customer_id,
                current_period_start=current_period_start, current_period_end=current_period_end,
                cancel_at_period_end=cancel_at_period_end, metadata_=metadata or None,
            )
            self.db.add(subscription)
        else:
            subscription.plan_id = plan_id
            subscription.status = status
            subscription.interval = interval.value
            subscription.stripe_subscription_id = stripe_subscription_id
            subscription.stripe_customer_id = stripe_customer_id
            subscription.current_period_start = current_period_start
            subscription.current_period_end = current_period_end
            subscription.cancel_at_period_end = cancel_at_period_end
            subscription.metadata_ = metadata or None
        await self.db.flush()
        return subscription
