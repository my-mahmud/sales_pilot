import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.remaining_domains import Invoice


class InvoiceRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_stripe_invoice_id(self, stripe_invoice_id: str) -> Invoice | None:
        return await self.db.scalar(select(Invoice).where(Invoice.stripe_invoice_id == stripe_invoice_id))

    async def get_by_id(self, invoice_id: uuid.UUID, organization_id: uuid.UUID) -> Invoice | None:
        return await self.db.scalar(
            select(Invoice).where(
                Invoice.id == invoice_id,
                Invoice.organization_id == organization_id,
                Invoice.deleted_at.is_(None),
            )
        )

    async def list_for_organization(
        self, organization_id: uuid.UUID, *, page: int = 1, page_size: int = 25
    ) -> tuple[list[Invoice], int]:
        conditions = (Invoice.organization_id == organization_id, Invoice.deleted_at.is_(None))
        total = await self.db.scalar(select(func.count()).select_from(Invoice).where(*conditions)) or 0
        result = await self.db.scalars(
            select(Invoice)
            .where(*conditions)
            .order_by(Invoice.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result), total

    async def upsert_from_stripe(
        self, *, organization_id: uuid.UUID, subscription_id: uuid.UUID | None, stripe_invoice_id: str, **fields: Any
    ) -> Invoice:
        invoice = await self.get_by_stripe_invoice_id(stripe_invoice_id)
        if invoice is None:
            invoice = Invoice(
                organization_id=organization_id, subscription_id=subscription_id,
                stripe_invoice_id=stripe_invoice_id, **fields,
            )
            self.db.add(invoice)
        else:
            invoice.subscription_id = subscription_id
            for key, value in fields.items():
                setattr(invoice, key, value)
        await self.db.flush()
        return invoice
