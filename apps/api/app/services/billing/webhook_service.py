"""
Billing -> Webhook Ingestion. Stripe delivers webhooks at-least-once — the
same event can and will arrive more than once in normal operation, not just
during failures. `BillingWebhookService.ingest_event` is the single entry
point (called by the route) and `redispatch` is the single dispatch tail
(shared with `billing.process_pending_events`'s retry sweep) — one handler
per event type, listed once in `_EVENT_HANDLERS` below.

Step 1 (inserting the idempotency-keyed `BillingEvent` row) always commits on
its own, separately from step 2 (running the event-type handler). This is
deliberate: once step 1 succeeds the event is durably recorded and Stripe can
be told 200, even if step 2 fails and needs the retry sweep to pick it up
later — never let a downstream handler bug cause Stripe to endlessly
redeliver an event it already recorded (see `webhooks.py`'s route).
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import NotFoundError, ValidationError
from app.models.enums import (
    AuditActionEnum, InvoiceStatusEnum, NotificationTypeEnum, PaymentStatusEnum, SubscriptionStatusEnum,
)
from app.models.remaining_domains import BillingEvent, Subscription
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.billing_event_repository import BillingEventRepository
from app.repositories.invoice_repository import InvoiceRepository
from app.repositories.notification_repository import NotificationRepository
from app.repositories.payment_method_repository import PaymentMethodRepository
from app.repositories.payment_repository import PaymentRepository
from app.repositories.plan_repository import PlanRepository
from app.repositories.subscription_repository import SubscriptionRepository
from app.services.billing.payment_provider import ProviderEvent, epoch_to_datetime, get_payment_provider
from app.services.system_actor import resolve_org_owner

logger = structlog.get_logger(__name__)

# Stripe amounts are integer minor units (cents for USD) — the local
# `amount_due`/`amount_paid` columns are dollars (Float), matching every
# other money field on Invoice/Payment.
_MINOR_UNITS_PER_MAJOR_UNIT = 100

_STRIPE_TO_LOCAL_SUBSCRIPTION_STATUS: dict[str, str] = {
    "trialing": SubscriptionStatusEnum.TRIALING.value,
    "active": SubscriptionStatusEnum.ACTIVE.value,
    "past_due": SubscriptionStatusEnum.PAST_DUE.value,
    "canceled": SubscriptionStatusEnum.CANCELLED.value,
    # "unpaid" (Stripe exhausted retries but hasn't cancelled yet) has no
    # exact local equivalent — PAST_DUE is the closer semantic match than ACTIVE.
    "unpaid": SubscriptionStatusEnum.PAST_DUE.value,
    "paused": SubscriptionStatusEnum.PAUSED.value,
    "incomplete": SubscriptionStatusEnum.INCOMPLETE.value,
    # Never became active (e.g. first payment failed within the incomplete
    # window) — CANCELLED is the closer local terminal state than INCOMPLETE.
    "incomplete_expired": SubscriptionStatusEnum.CANCELLED.value,
}

_STRIPE_TO_LOCAL_INVOICE_STATUS: dict[str, str] = {
    "draft": InvoiceStatusEnum.DRAFT.value,
    "open": InvoiceStatusEnum.OPEN.value,
    "paid": InvoiceStatusEnum.PAID.value,
    "void": InvoiceStatusEnum.VOID.value,
    "uncollectible": InvoiceStatusEnum.UNCOLLECTIBLE.value,
}


def _map_subscription_status(stripe_status: str | None) -> str:
    return _STRIPE_TO_LOCAL_SUBSCRIPTION_STATUS.get(stripe_status or "", SubscriptionStatusEnum.INCOMPLETE.value)


def _map_invoice_status(stripe_status: str | None) -> str:
    return _STRIPE_TO_LOCAL_INVOICE_STATUS.get(stripe_status or "", InvoiceStatusEnum.OPEN.value)


def _cents_to_amount(cents: int | None) -> float:
    return round((cents or 0) / _MINOR_UNITS_PER_MAJOR_UNIT, 2)


def _extract_price_id(subscription_data: dict) -> str | None:
    items = (subscription_data.get("items") or {}).get("data") or []
    if not items:
        return None
    return (items[0].get("price") or {}).get("id")


def _resolve_organization_id(session_data: dict) -> uuid.UUID | None:
    """`client_reference_id` is the primary lookup key — set to the
    organization's UUID when prompt 16's checkout flow creates the Checkout
    Session — with `metadata.organization_id` as a fallback."""
    raw = session_data.get("client_reference_id") or (session_data.get("metadata") or {}).get("organization_id")
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except (ValueError, AttributeError, TypeError):
        return None


def _subscription_snapshot(subscription: Subscription | None) -> dict | None:
    if subscription is None:
        return None
    return {
        "status": subscription.status,
        "plan_id": str(subscription.plan_id),
        "cancel_at_period_end": subscription.cancel_at_period_end,
    }


def _is_stale_event(subscription: Subscription, event_created_at: int | None) -> bool:
    """Out-of-order delivery guard: Stripe does not guarantee event
    ordering. A stale event (older than, or the same as, the most recently
    applied one for this subscription) must not regress state a newer event
    already applied. Deliberately simple — a full event-ordering system is
    out of scope, this just refuses to move state backwards in time."""
    if event_created_at is None:
        return False
    last_applied = (subscription.metadata_ or {}).get("last_stripe_event_created_at")
    return last_applied is not None and event_created_at <= last_applied


def _stamp_last_event(subscription: Subscription, event_created_at: int | None) -> None:
    if event_created_at is None:
        return
    metadata = dict(subscription.metadata_ or {})
    metadata["last_stripe_event_created_at"] = event_created_at
    subscription.metadata_ = metadata


def provider_event_from_billing_event(event_row: BillingEvent) -> ProviderEvent:
    """Reconstructs the `ProviderEvent` shape `redispatch` needs from a
    durably-stored `BillingEvent.payload` — used by `billing.
    process_pending_events` to retry a row Stripe won't redeliver on demand."""
    payload = event_row.payload or {}
    data_object = (payload.get("data") or {}).get("object", {})
    return ProviderEvent(id=event_row.provider_event_id, type=event_row.event_type, data=data_object, raw=payload)


class BillingWebhookService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.billing_events = BillingEventRepository(db)
        self.subscriptions = SubscriptionRepository(db)
        self.invoices = InvoiceRepository(db)
        self.payments = PaymentRepository(db)
        self.payment_methods = PaymentMethodRepository(db)
        self.plans = PlanRepository(db)
        self.audit_log = AuditLogRepository(db)
        self.notifications = NotificationRepository(db)
        self._handlers: dict[str, Callable[[ProviderEvent], Awaitable[None]]] = {
            "checkout.session.completed": self._handle_checkout_completed,
            "customer.subscription.updated": self._handle_subscription_updated,
            "customer.subscription.deleted": self._handle_subscription_deleted,
            "invoice.paid": self._handle_invoice_paid,
            "invoice.payment_failed": self._handle_invoice_payment_failed,
            "payment_method.attached": self._handle_payment_method_attached,
            "payment_method.detached": self._handle_payment_method_detached,
        }

    # ─── Entry points ───────────────────────────────────────────────────────

    async def ingest_event(self, *, provider: str, verified_event: ProviderEvent) -> None:
        """Called by the webhook route with an already-signature-verified
        event. `provider_event_id` comes from the verified event, never from
        unverified payload."""
        event_row, was_created = await self.billing_events.create_idempotent(
            provider=provider, provider_event_id=verified_event.id,
            event_type=verified_event.type, payload=verified_event.raw,
        )
        if not was_created:
            # Redelivery — expected, routine Stripe behavior, not an error.
            logger.info(
                "billing_webhook_duplicate_delivery",
                provider=provider, provider_event_id=verified_event.id, event_type=verified_event.type,
            )
            return
        await self.db.commit()

        await self.redispatch(event_row.id, verified_event)

    async def redispatch(self, event_id: uuid.UUID, verified_event: ProviderEvent) -> None:
        """The shared dispatch tail for both `ingest_event` (synchronous
        webhook-request path) and `billing.process_pending_events` (retry
        sweep for rows a crash left in `"pending"`). Always leaves the
        `BillingEvent` row in a terminal status (`"processed"`/`"failed"`) —
        never re-raises to the caller, so a handler bug can't cause Stripe to
        see anything but 200 for an event it already durably recorded."""
        handler = self._handlers.get(verified_event.type)
        try:
            if handler is not None:
                await handler(verified_event)
            event_row = await self.billing_events.get_by_id(event_id)
            if event_row is not None:
                await self.billing_events.mark_processed(event_row)
                await self.db.commit()
        except Exception as exc:  # noqa: BLE001 — must terminate the row, never crash the webhook route
            await self.db.rollback()
            event_row = await self.billing_events.get_by_id(event_id)
            if event_row is not None:
                await self.billing_events.mark_failed(event_row, error_message=str(exc)[:2000])
                await self.db.commit()
            logger.error(
                "billing_webhook_handler_failed",
                event_id=str(event_id), event_type=verified_event.type, error=str(exc),
            )

    # ─── Shared helpers ─────────────────────────────────────────────────────

    async def _record_billing_change(
        self, *, organization_id: uuid.UUID, resource_type: str, resource_id: uuid.UUID, changes: dict
    ) -> None:
        await self.audit_log.record(
            organization_id=organization_id, actor_id=None, actor_email=None,
            action=AuditActionEnum.BILLING_CHANGE, resource_type=resource_type, resource_id=resource_id,
            changes=changes,
        )
        await self.db.commit()

    async def _notify_owner(
        self, organization_id: uuid.UUID, *, notification_type: str, title: str, body: str,
        entity_id: uuid.UUID,
    ) -> None:
        try:
            owner = await resolve_org_owner(self.db, organization_id)
        except NotFoundError:
            return
        await self.notifications.create(
            organization_id=organization_id, user_id=owner.id,
            notification_type=notification_type, title=title, body=body,
            entity_type="subscription", entity_id=entity_id, action_url="/settings/billing",
        )
        await self.db.commit()

    async def _require_subscription_for_invoice(self, invoice_data: dict) -> Subscription | None:
        stripe_subscription_id = invoice_data.get("subscription")
        if not stripe_subscription_id:
            return None  # one-off invoice — out of scope for this flat-tier pricing model
        return await self.subscriptions.get_by_stripe_subscription_id(stripe_subscription_id)

    # ─── Event handlers ─────────────────────────────────────────────────────

    async def _handle_checkout_completed(self, event: ProviderEvent) -> None:
        session_data = event.data
        stripe_subscription_id = session_data.get("subscription")
        stripe_customer_id = session_data.get("customer")
        if not stripe_subscription_id or not stripe_customer_id:
            return  # not a subscription-mode checkout — nothing to activate

        organization_id = _resolve_organization_id(session_data)
        if organization_id is None:
            raise ValidationError(
                "checkout.session.completed is missing an organization reference "
                "(client_reference_id/metadata.organization_id)."
            )

        provider = get_payment_provider()
        provider_subscription = await provider.get_subscription(subscription_id=stripe_subscription_id)
        resolved_plan = (
            await self.plans.get_by_stripe_price_id(provider_subscription.price_id)
            if provider_subscription.price_id else None
        )
        if resolved_plan is None:
            raise ValidationError(f"No local Plan matches Stripe price '{provider_subscription.price_id}'.")
        plan, interval = resolved_plan

        before = _subscription_snapshot(await self.subscriptions.get_by_organization_id(organization_id))
        subscription = await self.subscriptions.upsert_from_stripe(
            organization_id=organization_id,
            stripe_subscription_id=provider_subscription.id,
            stripe_customer_id=stripe_customer_id,
            plan_id=plan.id,
            status=_map_subscription_status(provider_subscription.status),
            interval=interval,
            current_period_start=provider_subscription.current_period_start,
            current_period_end=provider_subscription.current_period_end,
            cancel_at_period_end=provider_subscription.cancel_at_period_end,
            last_event_created_at=event.raw.get("created"),
        )
        await self.db.commit()

        await self._record_billing_change(
            organization_id=organization_id, resource_type="subscription", resource_id=subscription.id,
            changes={"before": before, "after": _subscription_snapshot(subscription)},
        )

    async def _handle_subscription_updated(self, event: ProviderEvent) -> None:
        subscription_data = event.data
        existing = await self.subscriptions.get_by_stripe_subscription_id(subscription_data.get("id"))
        if existing is None:
            return  # nothing local yet to reconcile — checkout.session.completed creates the row first

        event_created_at = event.raw.get("created")
        if _is_stale_event(existing, event_created_at):
            logger.info(
                "billing_webhook_stale_subscription_update_skipped",
                subscription_id=str(existing.id), event_created_at=event_created_at,
            )
            return

        resolved_plan = None
        price_id = _extract_price_id(subscription_data)
        if price_id:
            resolved_plan = await self.plans.get_by_stripe_price_id(price_id)

        before = _subscription_snapshot(existing)
        existing.status = _map_subscription_status(subscription_data.get("status"))
        existing.cancel_at_period_end = bool(subscription_data.get("cancel_at_period_end"))
        item = ((subscription_data.get("items") or {}).get("data") or [{}])[0]
        existing.current_period_start = epoch_to_datetime(
            subscription_data.get("current_period_start") or item.get("current_period_start")
        )
        existing.current_period_end = epoch_to_datetime(
            subscription_data.get("current_period_end") or item.get("current_period_end")
        )
        if resolved_plan is not None:
            plan, interval = resolved_plan
            existing.plan_id = plan.id
            existing.interval = interval.value
        _stamp_last_event(existing, event_created_at)
        await self.db.flush()
        await self.db.commit()

        await self._record_billing_change(
            organization_id=existing.organization_id, resource_type="subscription", resource_id=existing.id,
            changes={"before": before, "after": _subscription_snapshot(existing)},
        )

    async def _handle_subscription_deleted(self, event: ProviderEvent) -> None:
        subscription_data = event.data
        existing = await self.subscriptions.get_by_stripe_subscription_id(subscription_data.get("id"))
        if existing is None:
            return

        event_created_at = event.raw.get("created")
        if _is_stale_event(existing, event_created_at):
            return

        before = _subscription_snapshot(existing)
        existing.status = SubscriptionStatusEnum.CANCELLED.value
        existing.cancelled_at = datetime.now(timezone.utc)
        # A deleted Stripe subscription has no plan anymore — flip the local
        # `plan_id` to the seeded Free plan too (design doc §4: "downgrade to
        # Free is modeled as cancel the Stripe subscription... plus flipping
        # Subscription.plan_id to the seeded Free Plan row"). `EntitlementService`
        # enforces limits purely off `plan_id`, never `status`, so skipping this
        # would leave a churned org with unlimited paid-tier access forever.
        free_plan = await self.plans.get_by_slug("free")
        if free_plan is not None:
            existing.plan_id = free_plan.id
        _stamp_last_event(existing, event_created_at)
        await self.db.flush()
        await self.db.commit()

        await self._record_billing_change(
            organization_id=existing.organization_id, resource_type="subscription", resource_id=existing.id,
            changes={"before": before, "after": _subscription_snapshot(existing)},
        )
        await self._notify_owner(
            existing.organization_id,
            notification_type=NotificationTypeEnum.BILLING_SUBSCRIPTION_CANCELLED.value,
            title="Subscription cancelled", body="Your subscription has been cancelled.",
            entity_id=existing.id,
        )

    async def _handle_invoice_paid(self, event: ProviderEvent) -> None:
        invoice_data = event.data
        subscription = await self._require_subscription_for_invoice(invoice_data)
        if subscription is None:
            return

        invoice = await self.invoices.upsert_from_stripe(
            organization_id=subscription.organization_id,
            subscription_id=subscription.id,
            stripe_invoice_id=invoice_data["id"],
            status=InvoiceStatusEnum.PAID.value,
            amount_due=_cents_to_amount(invoice_data.get("amount_due")),
            amount_paid=_cents_to_amount(invoice_data.get("amount_paid")),
            currency=(invoice_data.get("currency") or "usd").upper(),
            invoice_pdf_url=invoice_data.get("invoice_pdf") or invoice_data.get("hosted_invoice_url"),
            period_start=epoch_to_datetime(invoice_data.get("period_start")),
            period_end=epoch_to_datetime(invoice_data.get("period_end")),
            paid_at=datetime.now(timezone.utc),
            line_items=(invoice_data.get("lines") or {}).get("data"),
        )

        payment_intent_id = invoice_data.get("payment_intent")
        if payment_intent_id:
            await self.payments.upsert_from_stripe(
                organization_id=subscription.organization_id, invoice_id=invoice.id,
                stripe_payment_intent_id=payment_intent_id,
                amount=_cents_to_amount(invoice_data.get("amount_paid")),
                currency=(invoice_data.get("currency") or "usd").upper(),
                status=PaymentStatusEnum.SUCCEEDED.value, paid_at=datetime.now(timezone.utc),
            )

        # A successful payment resolves a prior PAST_DUE state.
        if subscription.status == SubscriptionStatusEnum.PAST_DUE.value:
            subscription.status = SubscriptionStatusEnum.ACTIVE.value
            await self.db.flush()

        await self.db.commit()
        await self._record_billing_change(
            organization_id=subscription.organization_id, resource_type="invoice", resource_id=invoice.id,
            changes={"event": "invoice_paid", "amount_paid": invoice.amount_paid},
        )

    async def _handle_invoice_payment_failed(self, event: ProviderEvent) -> None:
        invoice_data = event.data
        subscription = await self._require_subscription_for_invoice(invoice_data)
        if subscription is None:
            return

        invoice = await self.invoices.upsert_from_stripe(
            organization_id=subscription.organization_id,
            subscription_id=subscription.id,
            stripe_invoice_id=invoice_data["id"],
            status=_map_invoice_status(invoice_data.get("status")),
            amount_due=_cents_to_amount(invoice_data.get("amount_due")),
            amount_paid=_cents_to_amount(invoice_data.get("amount_paid")),
            currency=(invoice_data.get("currency") or "usd").upper(),
            invoice_pdf_url=invoice_data.get("invoice_pdf") or invoice_data.get("hosted_invoice_url"),
            period_start=epoch_to_datetime(invoice_data.get("period_start")),
            period_end=epoch_to_datetime(invoice_data.get("period_end")),
            line_items=(invoice_data.get("lines") or {}).get("data"),
        )

        failure_reason = (invoice_data.get("last_finalization_error") or {}).get("message")
        payment_intent_id = invoice_data.get("payment_intent")
        if payment_intent_id:
            await self.payments.upsert_from_stripe(
                organization_id=subscription.organization_id, invoice_id=invoice.id,
                stripe_payment_intent_id=payment_intent_id,
                amount=_cents_to_amount(invoice_data.get("amount_due")),
                currency=(invoice_data.get("currency") or "usd").upper(),
                status=PaymentStatusEnum.FAILED.value, failure_reason=failure_reason,
            )

        # Only the transition INTO past_due is notification-worthy — a
        # subsequent retry failure on an already-past_due subscription must
        # not fire a second notification (Stripe retries several times per
        # invoice before giving up).
        was_already_past_due = subscription.status == SubscriptionStatusEnum.PAST_DUE.value
        subscription.status = SubscriptionStatusEnum.PAST_DUE.value
        await self.db.flush()
        await self.db.commit()

        await self._record_billing_change(
            organization_id=subscription.organization_id, resource_type="invoice", resource_id=invoice.id,
            changes={"event": "invoice_payment_failed", "failure_reason": failure_reason},
        )

        if not was_already_past_due:
            await self._notify_owner(
                subscription.organization_id,
                notification_type=NotificationTypeEnum.BILLING_PAYMENT_FAILED.value,
                title="Payment failed", body="Your payment failed — please update your payment method.",
                entity_id=subscription.id,
            )

    async def _handle_payment_method_attached(self, event: ProviderEvent) -> None:
        pm_data = event.data
        stripe_customer_id = pm_data.get("customer")
        subscription = (
            await self.subscriptions.get_by_stripe_customer_id(stripe_customer_id) if stripe_customer_id else None
        )
        if subscription is None:
            return  # no local org resolves to this Stripe customer (yet)

        card = pm_data.get("card") or {}
        payment_method = await self.payment_methods.upsert_from_stripe(
            organization_id=subscription.organization_id,
            stripe_payment_method_id=pm_data["id"],
            type=pm_data.get("type", "card"),
            brand=card.get("brand"), last4=card.get("last4"),
            exp_month=card.get("exp_month"), exp_year=card.get("exp_year"),
        )
        await self.db.commit()

        await self._record_billing_change(
            organization_id=subscription.organization_id, resource_type="payment_method",
            resource_id=payment_method.id,
            changes={"event": "payment_method_attached", "brand": card.get("brand"), "last4": card.get("last4")},
        )

    async def _handle_payment_method_detached(self, event: ProviderEvent) -> None:
        pm_data = event.data
        payment_method = await self.payment_methods.get_by_stripe_payment_method_id(pm_data["id"])
        if payment_method is None:
            return
        organization_id = payment_method.organization_id
        payment_method_id = payment_method.id
        await self.payment_methods.soft_delete(payment_method)
        await self.db.commit()

        await self._record_billing_change(
            organization_id=organization_id, resource_type="payment_method", resource_id=payment_method_id,
            changes={"event": "payment_method_detached"},
        )
