import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.remaining_domains import BillingEvent


class BillingEventRepository:
    """The webhook idempotency ledger. `create_idempotent` mirrors
    `EmailEventRepository.create_idempotent_by_provider_event_id`'s shape —
    every insert here must be safe under Stripe's at-least-once delivery."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_provider_event_id(self, provider: str, provider_event_id: str) -> BillingEvent | None:
        return await self.db.scalar(
            select(BillingEvent).where(
                BillingEvent.provider == provider, BillingEvent.provider_event_id == provider_event_id
            )
        )

    async def get_by_id(self, event_id: uuid.UUID) -> BillingEvent | None:
        return await self.db.get(BillingEvent, event_id)

    async def create_idempotent(
        self, *, provider: str, provider_event_id: str, event_type: str, payload: dict
    ) -> tuple[BillingEvent, bool]:
        """Returns (event, was_created). A redelivered `provider_event_id`
        is a successful no-op that returns the existing row — Stripe's
        at-least-once delivery means this WILL happen in normal operation,
        not just on error."""
        existing = await self.get_by_provider_event_id(provider, provider_event_id)
        if existing is not None:
            return existing, False
        try:
            async with self.db.begin_nested():
                event = BillingEvent(
                    provider=provider, provider_event_id=provider_event_id,
                    event_type=event_type, payload=payload, status="pending",
                )
                self.db.add(event)
                await self.db.flush()
            return event, True
        except IntegrityError:
            # Lost the race to a concurrent delivery of the same webhook.
            existing = await self.get_by_provider_event_id(provider, provider_event_id)
            if existing is None:
                raise
            return existing, False

    async def mark_processed(self, event: BillingEvent) -> BillingEvent:
        event.status = "processed"
        event.processed_at = datetime.now(timezone.utc)
        event.error_message = None
        await self.db.flush()
        return event

    async def mark_failed(self, event: BillingEvent, *, error_message: str) -> BillingEvent:
        event.status = "failed"
        event.error_message = error_message
        await self.db.flush()
        return event

    async def list_pending_older_than(self, threshold: datetime, *, limit: int = 100) -> list[BillingEvent]:
        """Backs `billing.process_pending_events` — rows still `"pending"`
        past the threshold are ones where dispatch never reached a terminal
        status (e.g. the process crashed mid-handler), not ones whose
        handler ran and raised (those are already `"failed"`, see
        `mark_failed`, and are not swept here — a poison-pill event
        shouldn't retry forever every 1-2 minutes)."""
        result = await self.db.scalars(
            select(BillingEvent)
            .where(BillingEvent.status == "pending", BillingEvent.created_at <= threshold)
            .order_by(BillingEvent.created_at)
            .limit(limit)
        )
        return list(result)
