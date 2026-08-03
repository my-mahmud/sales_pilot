import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.remaining_domains import PaymentMethod


class PaymentMethodRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_stripe_payment_method_id(self, stripe_payment_method_id: str) -> PaymentMethod | None:
        return await self.db.scalar(
            select(PaymentMethod).where(PaymentMethod.stripe_payment_method_id == stripe_payment_method_id)
        )

    async def upsert_from_stripe(
        self, *, organization_id: uuid.UUID, stripe_payment_method_id: str, **fields: Any
    ) -> PaymentMethod:
        payment_method = await self.get_by_stripe_payment_method_id(stripe_payment_method_id)
        if payment_method is None:
            payment_method = PaymentMethod(
                organization_id=organization_id, stripe_payment_method_id=stripe_payment_method_id, **fields
            )
            self.db.add(payment_method)
        else:
            for key, value in fields.items():
                setattr(payment_method, key, value)
        await self.db.flush()
        return payment_method

    async def soft_delete(self, payment_method: PaymentMethod) -> None:
        payment_method.deleted_at = datetime.now(timezone.utc)
        await self.db.flush()
