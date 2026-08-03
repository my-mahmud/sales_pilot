"""Billing -> Plans. Trivial read-only wrapper — pricing/comparison table data."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.remaining_domains import Plan
from app.repositories.plan_repository import PlanRepository


class PlanService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.plans = PlanRepository(db)

    async def list_plans(self) -> list[Plan]:
        return await self.plans.list_active()
