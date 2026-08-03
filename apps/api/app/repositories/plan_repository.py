import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import PlanIntervalEnum
from app.models.remaining_domains import Plan


class PlanRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, plan_id: uuid.UUID) -> Plan | None:
        return await self.db.get(Plan, plan_id)

    async def get_by_slug(self, slug: str) -> Plan | None:
        return await self.db.scalar(select(Plan).where(Plan.slug == slug))

    async def list_active(self) -> list[Plan]:
        result = await self.db.scalars(
            select(Plan)
            .options(selectinload(Plan.plan_features))
            .where(Plan.is_active.is_(True))
            .order_by(Plan.sort_order)
        )
        return list(result.unique())

    async def get_by_stripe_price_id(self, price_id: str) -> tuple[Plan, PlanIntervalEnum] | None:
        """Matches against both the monthly and annual Stripe Price id
        columns — whichever one the caller's price id hits also tells us the
        interval, since `Subscription.interval` isn't itself present on a
        Stripe Price object."""
        monthly = await self.db.scalar(select(Plan).where(Plan.stripe_price_id_monthly == price_id))
        if monthly is not None:
            return monthly, PlanIntervalEnum.MONTHLY
        annual = await self.db.scalar(select(Plan).where(Plan.stripe_price_id_annual == price_id))
        if annual is not None:
            return annual, PlanIntervalEnum.ANNUAL
        return None
