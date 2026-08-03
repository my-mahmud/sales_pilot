import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.remaining_domains import PaymentMethod


class PaymentMethodRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_stripe_payment_method_id(self, stripe_payment_method_id: str) -> PaymentMethod | None:
        return await self.db.scalar(
            select(PaymentMethod).where(PaymentMethod.stripe_payment_method_id == stripe_payment_method_id)
        )

    async def get_by_id(self, payment_method_id: uuid.UUID, organization_id: uuid.UUID) -> PaymentMethod | None:
        return await self.db.scalar(
            select(PaymentMethod).where(
                PaymentMethod.id == payment_method_id,
                PaymentMethod.organization_id == organization_id,
                PaymentMethod.deleted_at.is_(None),
            )
        )

    async def list_for_organization(self, organization_id: uuid.UUID) -> list[PaymentMethod]:
        result = await self.db.scalars(
            select(PaymentMethod)
            .where(PaymentMethod.organization_id == organization_id, PaymentMethod.deleted_at.is_(None))
            .order_by(PaymentMethod.is_default.desc(), PaymentMethod.created_at.desc())
        )
        return list(result)

    async def get_default(self, organization_id: uuid.UUID) -> PaymentMethod | None:
        return await self.db.scalar(
            select(PaymentMethod).where(
                PaymentMethod.organization_id == organization_id,
                PaymentMethod.is_default.is_(True),
                PaymentMethod.deleted_at.is_(None),
            )
        )

    async def create(self, *, organization_id: uuid.UUID, stripe_payment_method_id: str, **fields: Any) -> PaymentMethod:
        payment_method = PaymentMethod(
            organization_id=organization_id, stripe_payment_method_id=stripe_payment_method_id, **fields
        )
        self.db.add(payment_method)
        await self.db.flush()
        return payment_method

    async def set_default(self, payment_method: PaymentMethod) -> PaymentMethod:
        """Unsets any prior default for the organization and marks
        `payment_method` as the new one, in the same flush — never two rows
        with `is_default=True` for the same organization."""
        await self.db.execute(
            update(PaymentMethod)
            .where(
                PaymentMethod.organization_id == payment_method.organization_id,
                PaymentMethod.id != payment_method.id,
            )
            .values(is_default=False)
        )
        payment_method.is_default = True
        await self.db.flush()
        return payment_method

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
