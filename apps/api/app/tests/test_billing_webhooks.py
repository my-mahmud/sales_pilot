"""
Billing -> Webhook Ingestion & Background Jobs tests.

Stripe delivers webhooks at-least-once — every test here assumes that
baseline. Signature verification is exercised against real HMAC signing
(Stripe's documented `t=<ts>,v1=<hmac>` scheme, hand-signed here rather than
mocked, since `stripe.Webhook.construct_event`'s own verification logic is
exactly what's under test). Handler-level tests call `BillingWebhookService`
directly with hand-built `ProviderEvent`s shaped like real Stripe webhook
payloads (checkout.session, subscription, invoice, payment_method objects),
bypassing HTTP — the route-level test only covers the signature gate.
"""

import hashlib
import hmac
import time
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import AuthenticationError
from app.models.enums import AuditActionEnum, InvoiceStatusEnum, NotificationTypeEnum, PaymentStatusEnum, SubscriptionStatusEnum
from app.models.remaining_domains import (
    AuditLog, BillingEvent, Invoice, Notification, Payment, PaymentMethod, Plan, Subscription,
)
from app.repositories.billing_event_repository import BillingEventRepository
from app.services.billing.payment_provider import ProviderEvent, ProviderSubscription
from app.services.billing.webhook_service import BillingWebhookService
from app.services.billing.webhook_signature import verify_stripe_webhook_signature
from app.tests.conftest import register_user
from app.workers.billing_tasks import _dunning_check, _process_pending_billing_events


# ─── Fixture builders — realistic Stripe object shapes ─────────────────────


def _sign(payload: bytes, secret: str) -> str:
    """Stripe's documented signing scheme: `t=<timestamp>,v1=<hmac>`,
    HMAC-SHA256 over `"{timestamp}.{payload}"`."""
    timestamp = int(time.time())
    signed_payload = f"{timestamp}.{payload.decode()}".encode()
    signature = hmac.new(secret.encode(), signed_payload, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={signature}"


def _stripe_event_envelope(event_type: str, obj: dict, *, event_id: str | None = None, created: int | None = None) -> dict:
    return {
        "id": event_id or f"evt_{uuid.uuid4().hex[:16]}",
        "object": "event",
        "type": event_type,
        "created": created if created is not None else int(time.time()),
        "data": {"object": obj},
    }


def _provider_event(event_type: str, obj: dict, *, event_id: str | None = None, created: int | None = None) -> ProviderEvent:
    raw = _stripe_event_envelope(event_type, obj, event_id=event_id, created=created)
    return ProviderEvent(id=raw["id"], type=raw["type"], data=obj, raw=raw)


def _checkout_session_object(
    *, organization_id: uuid.UUID, stripe_subscription_id: str = "sub_test_1", stripe_customer_id: str = "cus_test_1"
) -> dict:
    return {
        "id": "cs_test_1", "object": "checkout.session", "mode": "subscription",
        "customer": stripe_customer_id, "subscription": stripe_subscription_id,
        "client_reference_id": str(organization_id), "metadata": {}, "status": "complete",
    }


def _subscription_object(
    *, stripe_subscription_id: str = "sub_test_1", stripe_customer_id: str = "cus_test_1", status: str = "active",
    price_id: str = "price_pro_monthly", cancel_at_period_end: bool = False,
    period_start: int = 1_700_000_000, period_end: int = 1_702_592_000,
) -> dict:
    return {
        "id": stripe_subscription_id, "object": "subscription", "customer": stripe_customer_id,
        "status": status, "cancel_at_period_end": cancel_at_period_end,
        "current_period_start": period_start, "current_period_end": period_end,
        "items": {
            "object": "list",
            "data": [{
                "id": "si_test_1", "price": {"id": price_id, "object": "price"},
                "current_period_start": period_start, "current_period_end": period_end,
            }],
        },
    }


def _invoice_object(
    *, stripe_invoice_id: str = "in_test_1", stripe_subscription_id: str = "sub_test_1",
    stripe_customer_id: str = "cus_test_1", status: str = "paid",
    amount_due: int = 1900, amount_paid: int = 1900, payment_intent_id: str = "pi_test_1",
) -> dict:
    return {
        "id": stripe_invoice_id, "object": "invoice", "customer": stripe_customer_id,
        "subscription": stripe_subscription_id, "status": status,
        "amount_due": amount_due, "amount_paid": amount_paid, "currency": "usd",
        "payment_intent": payment_intent_id,
        "invoice_pdf": "https://pay.stripe.com/invoice/xxx/pdf",
        "hosted_invoice_url": "https://invoice.stripe.com/i/xxx",
        "period_start": 1_700_000_000, "period_end": 1_702_592_000,
        "lines": {"object": "list", "data": [{"id": "il_test_1", "amount": amount_due, "description": "1 x Pro"}]},
        "last_finalization_error": None if status == "paid" else {"message": "Your card was declined."},
    }


def _payment_method_object(*, stripe_payment_method_id: str = "pm_test_1", stripe_customer_id: str = "cus_test_1") -> dict:
    return {
        "id": stripe_payment_method_id, "object": "payment_method", "type": "card",
        "customer": stripe_customer_id,
        "card": {"brand": "visa", "last4": "4242", "exp_month": 4, "exp_year": 2030},
    }


async def _make_plan(db: AsyncSession, *, price_id: str = "price_pro_monthly") -> Plan:
    plan = Plan(
        name=f"Pro-{uuid.uuid4().hex[:8]}", slug=f"pro-{uuid.uuid4().hex[:8]}",
        price_monthly=19, price_annual=190, currency="USD",
        stripe_price_id_monthly=price_id, is_active=True, sort_order=1,
    )
    db.add(plan)
    await db.flush()
    return plan


async def _make_subscription(
    db: AsyncSession, *, organization_id: uuid.UUID, plan_id: uuid.UUID, status: str,
    stripe_subscription_id: str = "sub_test_1", stripe_customer_id: str = "cus_test_1",
) -> Subscription:
    subscription = Subscription(
        organization_id=organization_id, plan_id=plan_id, status=status, interval="monthly",
        stripe_subscription_id=stripe_subscription_id, stripe_customer_id=stripe_customer_id,
    )
    db.add(subscription)
    await db.commit()
    return subscription


# ─── Signature verification ─────────────────────────────────────────────────


def test_verify_signature_accepts_valid_signature(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "stripe_webhook_secret", "whsec_test_123")
    payload = b'{"id":"evt_1","object":"event","type":"invoice.paid","created":1700000000,"data":{"object":{}}}'
    header = _sign(payload, "whsec_test_123")

    event = verify_stripe_webhook_signature(payload=payload, signature_header=header)

    assert event.id == "evt_1"
    assert event.type == "invoice.paid"


def test_verify_signature_rejects_missing_secret(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "stripe_webhook_secret", None)
    payload = b'{"id":"evt_1","type":"invoice.paid","data":{"object":{}}}'

    with pytest.raises(AuthenticationError):
        verify_stripe_webhook_signature(payload=payload, signature_header="t=1,v1=whatever")


def test_verify_signature_rejects_wrong_secret(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "stripe_webhook_secret", "whsec_correct")
    payload = b'{"id":"evt_1","type":"invoice.paid","data":{"object":{}}}'
    header = _sign(payload, "whsec_wrong")

    with pytest.raises(AuthenticationError):
        verify_stripe_webhook_signature(payload=payload, signature_header=header)


def test_verify_signature_rejects_malformed_header(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "stripe_webhook_secret", "whsec_test_123")
    payload = b'{"id":"evt_1","type":"invoice.paid","data":{"object":{}}}'

    with pytest.raises(AuthenticationError):
        verify_stripe_webhook_signature(payload=payload, signature_header="not-a-real-signature-header")


async def test_route_rejects_bad_signature_before_any_db_write(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    monkeypatch.setattr(get_settings(), "stripe_webhook_secret", "whsec_test_123")

    response = await client.post(
        "/api/v1/webhooks/billing/stripe",
        content=b'{"id":"evt_1","type":"invoice.paid","data":{"object":{}}}',
        headers={"stripe-signature": "t=1,v1=deadbeef", "content-type": "application/json"},
    )

    assert response.status_code == 401
    count = await db.scalar(select(func.count()).select_from(BillingEvent))
    assert count == 0


# ─── Idempotency ─────────────────────────────────────────────────────────────


async def test_ingest_event_is_idempotent_on_redelivery(db: AsyncSession) -> None:
    service = BillingWebhookService(db)
    event = _provider_event("payment_method.detached", {"id": "pm_nonexistent"}, event_id="evt_dup_1")

    await service.ingest_event(provider="stripe", verified_event=event)
    await service.ingest_event(provider="stripe", verified_event=event)

    rows = (
        await db.execute(select(BillingEvent).where(BillingEvent.provider_event_id == "evt_dup_1"))
    ).scalars().all()
    assert len(rows) == 1


# ─── Event handlers ──────────────────────────────────────────────────────────


async def test_checkout_completed_creates_local_subscription(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    plan = await _make_plan(db)
    await db.commit()

    fake_provider = MagicMock()
    fake_provider.get_subscription = AsyncMock(return_value=ProviderSubscription(
        id="sub_test_1", customer_id="cus_test_1", status="active", price_id="price_pro_monthly",
        current_period_start=datetime(2024, 1, 1, tzinfo=timezone.utc),
        current_period_end=datetime(2024, 2, 1, tzinfo=timezone.utc),
        cancel_at_period_end=False,
    ))
    monkeypatch.setattr("app.services.billing.webhook_service.get_payment_provider", lambda: fake_provider)

    service = BillingWebhookService(db)
    event = _provider_event("checkout.session.completed", _checkout_session_object(organization_id=organization_id))
    await service.ingest_event(provider="stripe", verified_event=event)

    subscription = await db.scalar(select(Subscription).where(Subscription.organization_id == organization_id))
    assert subscription is not None
    assert subscription.stripe_subscription_id == "sub_test_1"
    assert subscription.stripe_customer_id == "cus_test_1"
    assert subscription.plan_id == plan.id
    assert subscription.status == SubscriptionStatusEnum.ACTIVE.value

    audit_rows = (await db.execute(select(AuditLog).where(AuditLog.resource_id == subscription.id))).scalars().all()
    assert len(audit_rows) == 1
    assert audit_rows[0].action == AuditActionEnum.BILLING_CHANGE
    assert audit_rows[0].actor_id is None


async def test_subscription_updated_syncs_status_and_cancel_flag(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    plan = await _make_plan(db)
    subscription = await _make_subscription(
        db, organization_id=organization_id, plan_id=plan.id, status=SubscriptionStatusEnum.ACTIVE.value
    )

    service = BillingWebhookService(db)
    event = _provider_event(
        "customer.subscription.updated",
        _subscription_object(status="past_due", cancel_at_period_end=True),
        created=1_700_000_100,
    )
    await service.ingest_event(provider="stripe", verified_event=event)

    await db.refresh(subscription)
    assert subscription.status == SubscriptionStatusEnum.PAST_DUE.value
    assert subscription.cancel_at_period_end is True


async def test_subscription_updated_discards_stale_event(client: AsyncClient, db: AsyncSession) -> None:
    """Out-of-order delivery guard: a late-arriving, older event must not
    regress a status a newer event already applied."""
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    plan = await _make_plan(db)
    subscription = await _make_subscription(
        db, organization_id=organization_id, plan_id=plan.id, status=SubscriptionStatusEnum.ACTIVE.value
    )

    service = BillingWebhookService(db)
    newer = _provider_event(
        "customer.subscription.updated", _subscription_object(status="active"), created=2_000_000_000
    )
    await service.ingest_event(provider="stripe", verified_event=newer)

    stale = _provider_event(
        "customer.subscription.updated", _subscription_object(status="past_due"), created=1_000_000_000
    )
    await service.ingest_event(provider="stripe", verified_event=stale)

    await db.refresh(subscription)
    assert subscription.status == SubscriptionStatusEnum.ACTIVE.value  # the stale event never applied


async def test_subscription_deleted_cancels_and_notifies(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    plan = await _make_plan(db)
    subscription = await _make_subscription(
        db, organization_id=organization_id, plan_id=plan.id, status=SubscriptionStatusEnum.ACTIVE.value
    )

    service = BillingWebhookService(db)
    event = _provider_event("customer.subscription.deleted", _subscription_object(status="canceled"))
    await service.ingest_event(provider="stripe", verified_event=event)

    await db.refresh(subscription)
    assert subscription.status == SubscriptionStatusEnum.CANCELLED.value
    assert subscription.cancelled_at is not None

    notification = await db.scalar(
        select(Notification).where(
            Notification.entity_id == subscription.id,
            Notification.notification_type == NotificationTypeEnum.BILLING_SUBSCRIPTION_CANCELLED.value,
        )
    )
    assert notification is not None


async def test_invoice_paid_upserts_invoice_and_payment_and_clears_past_due(
    client: AsyncClient, db: AsyncSession
) -> None:
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    plan = await _make_plan(db)
    subscription = await _make_subscription(
        db, organization_id=organization_id, plan_id=plan.id, status=SubscriptionStatusEnum.PAST_DUE.value
    )

    service = BillingWebhookService(db)
    event = _provider_event("invoice.paid", _invoice_object(status="paid"))
    await service.ingest_event(provider="stripe", verified_event=event)

    invoice = await db.scalar(select(Invoice).where(Invoice.stripe_invoice_id == "in_test_1"))
    assert invoice is not None
    assert invoice.status == InvoiceStatusEnum.PAID.value
    assert invoice.amount_paid == 19.0
    assert invoice.line_items is not None

    payment = await db.scalar(select(Payment).where(Payment.stripe_payment_intent_id == "pi_test_1"))
    assert payment is not None
    assert payment.status == PaymentStatusEnum.SUCCEEDED.value
    assert payment.amount == 19.0

    await db.refresh(subscription)
    assert subscription.status == SubscriptionStatusEnum.ACTIVE.value  # past_due resolved


async def test_invoice_payment_failed_sets_past_due_and_notifies_exactly_once(
    client: AsyncClient, db: AsyncSession
) -> None:
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    plan = await _make_plan(db)
    subscription = await _make_subscription(
        db, organization_id=organization_id, plan_id=plan.id, status=SubscriptionStatusEnum.ACTIVE.value
    )

    service = BillingWebhookService(db)
    first_attempt = _provider_event(
        "invoice.payment_failed",
        _invoice_object(status="open", stripe_invoice_id="in_a", payment_intent_id="pi_a"),
        event_id="evt_fail_1",
    )
    await service.ingest_event(provider="stripe", verified_event=first_attempt)

    await db.refresh(subscription)
    assert subscription.status == SubscriptionStatusEnum.PAST_DUE.value

    payment = await db.scalar(select(Payment).where(Payment.stripe_payment_intent_id == "pi_a"))
    assert payment.status == PaymentStatusEnum.FAILED.value
    assert payment.failure_reason == "Your card was declined."

    # Stripe retries the charge — a second, distinct event for the same
    # subscription while it's still past_due must not fire a second notification.
    retry_attempt = _provider_event(
        "invoice.payment_failed",
        _invoice_object(status="open", stripe_invoice_id="in_b", payment_intent_id="pi_b"),
        event_id="evt_fail_2",
    )
    await service.ingest_event(provider="stripe", verified_event=retry_attempt)

    notifications = (
        await db.execute(
            select(Notification).where(
                Notification.entity_id == subscription.id,
                Notification.notification_type == NotificationTypeEnum.BILLING_PAYMENT_FAILED.value,
            )
        )
    ).scalars().all()
    assert len(notifications) == 1


async def test_payment_method_attached_then_detached(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    plan = await _make_plan(db)
    await _make_subscription(db, organization_id=organization_id, plan_id=plan.id, status=SubscriptionStatusEnum.ACTIVE.value)

    service = BillingWebhookService(db)
    attach_event = _provider_event("payment_method.attached", _payment_method_object())
    await service.ingest_event(provider="stripe", verified_event=attach_event)

    payment_method = await db.scalar(
        select(PaymentMethod).where(PaymentMethod.stripe_payment_method_id == "pm_test_1")
    )
    assert payment_method is not None
    assert payment_method.brand == "visa"
    assert payment_method.last4 == "4242"
    assert payment_method.organization_id == organization_id

    detach_event = _provider_event("payment_method.detached", _payment_method_object())
    await service.ingest_event(provider="stripe", verified_event=detach_event)

    await db.refresh(payment_method)
    assert payment_method.deleted_at is not None


# ─── Retry backstop: billing.process_pending_events ────────────────────────


async def test_process_pending_events_retries_stuck_pending_row(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    plan = await _make_plan(db)
    await _make_subscription(
        db, organization_id=organization_id, plan_id=plan.id, status=SubscriptionStatusEnum.ACTIVE.value
    )

    # Simulate a webhook whose BillingEvent row was durably inserted but the
    # process crashed before dispatch reached a terminal status — the row is
    # left "pending", which is exactly what the sweep targets.
    repo = BillingEventRepository(db)
    invoice_payload = _invoice_object(status="paid", stripe_invoice_id="in_pending_test")
    raw = _stripe_event_envelope("invoice.paid", invoice_payload, created=1_700_000_000)
    event_row, was_created = await repo.create_idempotent(
        provider="stripe", provider_event_id=raw["id"], event_type=raw["type"], payload=raw,
    )
    assert was_created
    await db.commit()
    event_row.created_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db.commit()

    await _process_pending_billing_events(db)

    await db.refresh(event_row)
    assert event_row.status == "processed"
    invoice = await db.scalar(select(Invoice).where(Invoice.stripe_invoice_id == "in_pending_test"))
    assert invoice is not None
    assert invoice.status == InvoiceStatusEnum.PAID.value


async def test_process_pending_events_ignores_rows_within_threshold(client: AsyncClient, db: AsyncSession) -> None:
    """A row inserted moments ago (webhook request possibly still in
    flight) must not be raced by the sweep."""
    repo = BillingEventRepository(db)
    raw = _stripe_event_envelope("invoice.paid", _invoice_object(), created=1_700_000_000)
    event_row, _ = await repo.create_idempotent(
        provider="stripe", provider_event_id=raw["id"], event_type=raw["type"], payload=raw,
    )
    await db.commit()

    await _process_pending_billing_events(db)

    await db.refresh(event_row)
    assert event_row.status == "pending"  # too young to sweep yet


# ─── billing.dunning_check ──────────────────────────────────────────────────


async def test_dunning_check_does_not_duplicate_within_24h(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    plan = await _make_plan(db)
    subscription = await _make_subscription(
        db, organization_id=organization_id, plan_id=plan.id, status=SubscriptionStatusEnum.PAST_DUE.value
    )

    await _dunning_check(db)
    first = (
        await db.execute(
            select(Notification).where(
                Notification.entity_id == subscription.id,
                Notification.notification_type == NotificationTypeEnum.BILLING_DUNNING_REMINDER.value,
            )
        )
    ).scalars().all()
    assert len(first) == 1

    await _dunning_check(db)
    second = (
        await db.execute(
            select(Notification).where(
                Notification.entity_id == subscription.id,
                Notification.notification_type == NotificationTypeEnum.BILLING_DUNNING_REMINDER.value,
            )
        )
    ).scalars().all()
    assert len(second) == 1  # not duplicated on a second tick within 24h


async def test_dunning_check_sends_again_after_24h(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    plan = await _make_plan(db)
    subscription = await _make_subscription(
        db, organization_id=organization_id, plan_id=plan.id, status=SubscriptionStatusEnum.PAST_DUE.value
    )

    stale_reminder_time = datetime.now(timezone.utc) - timedelta(hours=25)
    subscription.metadata_ = {"last_dunning_reminder_at": stale_reminder_time.isoformat()}
    await db.commit()

    await _dunning_check(db)

    notifications = (
        await db.execute(
            select(Notification).where(
                Notification.entity_id == subscription.id,
                Notification.notification_type == NotificationTypeEnum.BILLING_DUNNING_REMINDER.value,
            )
        )
    ).scalars().all()
    assert len(notifications) == 1
