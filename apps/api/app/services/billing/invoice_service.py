"""Billing -> Invoices. Thin pass-through to the repository — invoices are
already synced locally by prompt 15's webhooks, so no Stripe calls here."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.remaining_domains import Invoice
from app.repositories.invoice_repository import InvoiceRepository


class InvoiceService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.invoices = InvoiceRepository(db)

    async def list_invoices(
        self, organization_id: uuid.UUID, *, page: int = 1, page_size: int = 25
    ) -> tuple[list[Invoice], int]:
        return await self.invoices.list_for_organization(organization_id, page=page, page_size=page_size)
