import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.remaining_domains import PlanFeature


class PlanFeatureRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(self, plan_id: uuid.UUID, feature_key: str) -> PlanFeature | None:
        return await self.db.scalar(
            select(PlanFeature).where(PlanFeature.plan_id == plan_id, PlanFeature.feature_key == feature_key)
        )
