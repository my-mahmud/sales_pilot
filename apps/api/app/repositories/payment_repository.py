import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.remaining_domains import Payment


class PaymentRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_stripe_payment_intent_id(self, stripe_payment_intent_id: str) -> Payment | None:
        return await self.db.scalar(
            select(Payment).where(Payment.stripe_payment_intent_id == stripe_payment_intent_id)
        )

    async def upsert_from_stripe(
        self,
        *,
        organization_id: uuid.UUID,
        invoice_id: uuid.UUID | None,
        stripe_payment_intent_id: str,
        **fields: Any,
    ) -> Payment:
        payment = await self.get_by_stripe_payment_intent_id(stripe_payment_intent_id)
        if payment is None:
            payment = Payment(
                organization_id=organization_id, invoice_id=invoice_id,
                stripe_payment_intent_id=stripe_payment_intent_id, **fields,
            )
            self.db.add(payment)
        else:
            payment.invoice_id = invoice_id
            for key, value in fields.items():
                setattr(payment, key, value)
        await self.db.flush()
        return payment
