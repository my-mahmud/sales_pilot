"""
Billing -> Subscription, Plans, Payment Methods & Invoices API tests.

The `PaymentProvider` (Stripe SDK) is always mocked here — these tests only
verify that this module's services/routes call the provider with the right
arguments and correctly separate "requested" (this module, synchronous) from
"confirmed" (prompt 15's webhook handler) state. End-to-end Stripe-mode
verification happens manually via the Stripe CLI per the module's own
FINAL DELIVERABLE section, not in this suite.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity.models import Role
from app.models.remaining_domains import Plan, PaymentMethod, Subscription
from app.services.billing.payment_provider import CheckoutSession, ProviderPaymentMethod, ProviderSubscription
from app.tests.conftest import register_user, unique_email

pytestmark = pytest.mark.asyncio


# ─── Fixture builders ────────────────────────────────────────────────────────


async def _seed_plan(
    db: AsyncSession, *, slug: str, price_monthly: float = 0, price_annual: float = 0,
    price_id_monthly: str | None = None, price_id_annual: str | None = None, sort_order: int = 0,
) -> Plan:
    plan = Plan(
        name=slug.title(), slug=slug, price_monthly=price_monthly, price_annual=price_annual, currency="USD",
        stripe_price_id_monthly=price_id_monthly, stripe_price_id_annual=price_id_annual,
        is_active=True, sort_order=sort_order,
    )
    db.add(plan)
    await db.commit()
    return plan


async def _get_subscription(db: AsyncSession, organization_id: uuid.UUID) -> Subscription:
    subscription = await db.scalar(select(Subscription).where(Subscription.organization_id == organization_id))
    assert subscription is not None
    return subscription


async def _make_paid(db: AsyncSession, organization_id: uuid.UUID, **overrides) -> Subscription:
    subscription = await _get_subscription(db, organization_id)
    subscription.stripe_customer_id = overrides.get("stripe_customer_id", "cus_existing")
    subscription.stripe_subscription_id = overrides.get("stripe_subscription_id", "sub_existing")
    await db.commit()
    return subscription


async def _invite_and_accept(client: AsyncClient, db: AsyncSession, *, organization_id: str, role_name: str) -> AsyncClient:
    role = await db.scalar(select(Role).where(Role.organization_id == organization_id, Role.name == role_name))
    assert role is not None
    invite_email = unique_email(role_name)
    invite_response = await client.post(
        "/api/v1/organizations/invitations", json={"email": invite_email, "role_id": str(role.id)}
    )
    assert invite_response.status_code == 201, invite_response.text
    invite_token = invite_response.json()["meta"]["debug_invitation_token"]

    member_client = AsyncClient(transport=client._transport, base_url="http://test")
    accept_response = await member_client.post(
        "/api/v1/organizations/invitations/accept",
        json={
            "token": invite_token, "first_name": "New", "last_name": role_name.title(),
            "password": "Str0ng!Passw0rd",
        },
    )
    assert accept_response.status_code == 201, accept_response.text
    return member_client


# ─── Organization creation seeds a Free subscription ────────────────────────


async def test_registering_org_seeds_free_plan_subscription(client: AsyncClient, db: AsyncSession) -> None:
    free_plan = await _seed_plan(db, slug="free")
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])

    subscription = await _get_subscription(db, organization_id)
    assert subscription.plan_id == free_plan.id
    assert subscription.stripe_customer_id is None
    assert subscription.stripe_subscription_id is None


# ─── GET /billing/plans ──────────────────────────────────────────────────────


async def test_list_plans_returns_active_plans_with_features(client: AsyncClient, db: AsyncSession) -> None:
    await _seed_plan(db, slug="free", sort_order=0)
    await _seed_plan(db, slug="pro", price_monthly=19, price_annual=190, sort_order=1)
    await register_user(client)

    response = await client.get("/api/v1/billing/plans")

    assert response.status_code == 200, response.text
    slugs = [p["slug"] for p in response.json()["data"]]
    assert slugs == ["free", "pro"]


# ─── Checkout session ────────────────────────────────────────────────────────


async def test_checkout_creates_customer_once_and_reuses_it(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await _seed_plan(db, slug="free")
    await _seed_plan(
        db, slug="pro", price_monthly=19, price_annual=190,
        price_id_monthly="price_pro_monthly", price_id_annual="price_pro_annual",
    )
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])

    fake_provider = MagicMock()
    fake_provider.create_customer = AsyncMock(return_value="cus_123")
    fake_provider.create_checkout_session = AsyncMock(
        return_value=CheckoutSession(id="cs_1", url="https://checkout.stripe.com/cs_1")
    )
    monkeypatch.setattr("app.services.billing.subscription_service.get_payment_provider", lambda: fake_provider)

    payload = {
        "plan_slug": "pro", "interval": "monthly",
        "success_url": "https://app.test/success", "cancel_url": "https://app.test/cancel",
    }
    first = await client.post("/api/v1/billing/subscription/checkout", json=payload)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["checkout_url"] == "https://checkout.stripe.com/cs_1"

    second = await client.post("/api/v1/billing/subscription/checkout", json=payload)
    assert second.status_code == 200, second.text

    fake_provider.create_customer.assert_awaited_once()  # never a second Stripe customer for the same org
    assert fake_provider.create_checkout_session.await_count == 2
    _, kwargs = fake_provider.create_checkout_session.await_args_list[0]
    assert kwargs["client_reference_id"] == str(organization_id)
    assert kwargs["customer_id"] == "cus_123"
    assert kwargs["price_id"] == "price_pro_monthly"

    subscription = await _get_subscription(db, organization_id)
    assert subscription.stripe_customer_id == "cus_123"


# ─── Change plan ─────────────────────────────────────────────────────────────


async def test_change_plan_resolves_price_by_interval_and_enables_proration(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await _seed_plan(db, slug="free")
    await _seed_plan(
        db, slug="pro", price_monthly=19, price_annual=190,
        price_id_monthly="price_pro_monthly", price_id_annual="price_pro_annual",
    )
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    await _make_paid(db, organization_id)

    fake_provider = MagicMock()
    fake_provider.update_subscription = AsyncMock(return_value=ProviderSubscription(
        id="sub_existing", customer_id="cus_existing", status="active", price_id="price_pro_annual",
        current_period_start=None, current_period_end=None, cancel_at_period_end=False,
    ))
    monkeypatch.setattr("app.services.billing.subscription_service.get_payment_provider", lambda: fake_provider)

    response = await client.post(
        "/api/v1/billing/subscription/change-plan", json={"plan_slug": "pro", "interval": "annual"}
    )

    assert response.status_code == 200, response.text
    fake_provider.update_subscription.assert_awaited_once_with(
        subscription_id="sub_existing", new_price_id="price_pro_annual", proration_behavior="create_prorations",
    )


async def test_change_plan_with_no_stripe_subscription_is_local_only(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await _seed_plan(db, slug="free")
    await _seed_plan(db, slug="pro", price_monthly=19, price_annual=190, price_id_monthly="price_pro_monthly")
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])

    fake_provider = MagicMock()
    fake_provider.update_subscription = AsyncMock()
    monkeypatch.setattr("app.services.billing.subscription_service.get_payment_provider", lambda: fake_provider)

    response = await client.post(
        "/api/v1/billing/subscription/change-plan", json={"plan_slug": "pro", "interval": "monthly"}
    )

    assert response.status_code == 200, response.text
    fake_provider.update_subscription.assert_not_awaited()
    assert response.json()["data"]["plan"]["slug"] == "pro"


# ─── Cancel / resume ─────────────────────────────────────────────────────────


async def test_cancel_subscription_schedules_cancellation_not_immediate(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await _seed_plan(db, slug="free")
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    await _make_paid(db, organization_id)

    fake_provider = MagicMock()
    fake_provider.cancel_subscription = AsyncMock(return_value=ProviderSubscription(
        id="sub_existing", customer_id="cus_existing", status="active", price_id="price_pro_monthly",
        current_period_start=None, current_period_end=None, cancel_at_period_end=True,
    ))
    monkeypatch.setattr("app.services.billing.subscription_service.get_payment_provider", lambda: fake_provider)

    response = await client.post("/api/v1/billing/subscription/cancel")

    assert response.status_code == 200, response.text
    fake_provider.cancel_subscription.assert_awaited_once_with(subscription_id="sub_existing", at_period_end=True)


async def test_cancel_with_no_stripe_subscription_is_local_downgrade_to_free(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    free_plan = await _seed_plan(db, slug="free")
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])

    fake_provider = MagicMock()
    fake_provider.cancel_subscription = AsyncMock()
    monkeypatch.setattr("app.services.billing.subscription_service.get_payment_provider", lambda: fake_provider)

    response = await client.post("/api/v1/billing/subscription/cancel")

    assert response.status_code == 200, response.text
    fake_provider.cancel_subscription.assert_not_awaited()
    subscription = await _get_subscription(db, organization_id)
    assert subscription.plan_id == free_plan.id


async def test_resume_subscription_clears_cancel_flag_via_provider(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await _seed_plan(db, slug="free")
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    await _make_paid(db, organization_id)

    fake_provider = MagicMock()
    fake_provider.resume_subscription = AsyncMock(return_value=ProviderSubscription(
        id="sub_existing", customer_id="cus_existing", status="active", price_id="price_pro_monthly",
        current_period_start=None, current_period_end=None, cancel_at_period_end=False,
    ))
    monkeypatch.setattr("app.services.billing.subscription_service.get_payment_provider", lambda: fake_provider)

    response = await client.post("/api/v1/billing/subscription/resume")

    assert response.status_code == 200, response.text
    fake_provider.resume_subscription.assert_awaited_once_with(subscription_id="sub_existing")


# ─── Payment methods ─────────────────────────────────────────────────────────


def _fake_provider_for_payment_methods(*, ids_and_cards: list[tuple[str, str, str]]) -> MagicMock:
    provider = MagicMock()
    provider.attach_payment_method = AsyncMock(side_effect=[
        ProviderPaymentMethod(id=pm_id, type="card", brand=brand, last4=last4, exp_month=1, exp_year=2030)
        for pm_id, brand, last4 in ids_and_cards
    ])
    provider.set_default_payment_method = AsyncMock()
    provider.detach_payment_method = AsyncMock()
    return provider


async def test_add_payment_method_first_one_becomes_default(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await _seed_plan(db, slug="free")
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    await _make_paid(db, organization_id)

    fake_provider = _fake_provider_for_payment_methods(ids_and_cards=[("pm_1", "visa", "4242")])
    monkeypatch.setattr("app.services.billing.payment_method_service.get_payment_provider", lambda: fake_provider)

    response = await client.post("/api/v1/billing/payment-methods", json={"stripe_payment_method_id": "pm_1"})

    assert response.status_code == 201, response.text
    assert response.json()["data"]["is_default"] is True
    fake_provider.set_default_payment_method.assert_awaited_once()


async def test_set_default_payment_method_unsets_prior_default(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await _seed_plan(db, slug="free")
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    await _make_paid(db, organization_id)

    fake_provider = _fake_provider_for_payment_methods(
        ids_and_cards=[("pm_1", "visa", "4242"), ("pm_2", "mastercard", "4444")]
    )
    monkeypatch.setattr("app.services.billing.payment_method_service.get_payment_provider", lambda: fake_provider)

    first = await client.post("/api/v1/billing/payment-methods", json={"stripe_payment_method_id": "pm_1"})
    assert first.status_code == 201, first.text
    second = await client.post("/api/v1/billing/payment-methods", json={"stripe_payment_method_id": "pm_2"})
    assert second.status_code == 201, second.text
    pm2_id = second.json()["data"]["id"]

    response = await client.post(f"/api/v1/billing/payment-methods/{pm2_id}/default")
    assert response.status_code == 200, response.text

    rows = (
        await db.execute(select(PaymentMethod).where(PaymentMethod.organization_id == organization_id))
    ).scalars().all()
    defaults = [row for row in rows if row.is_default]
    assert len(defaults) == 1  # never two default rows for the same organization
    assert str(defaults[0].id) == pm2_id


async def test_delete_default_payment_method_with_others_present_is_rejected(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await _seed_plan(db, slug="free")
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    await _make_paid(db, organization_id)

    fake_provider = _fake_provider_for_payment_methods(
        ids_and_cards=[("pm_1", "visa", "4242"), ("pm_2", "mastercard", "4444")]
    )
    monkeypatch.setattr("app.services.billing.payment_method_service.get_payment_provider", lambda: fake_provider)

    first = await client.post("/api/v1/billing/payment-methods", json={"stripe_payment_method_id": "pm_1"})
    pm1_id = first.json()["data"]["id"]
    await client.post("/api/v1/billing/payment-methods", json={"stripe_payment_method_id": "pm_2"})

    response = await client.delete(f"/api/v1/billing/payment-methods/{pm1_id}")

    assert response.status_code == 400, response.text
    fake_provider.detach_payment_method.assert_not_awaited()
    still_there = await db.scalar(select(PaymentMethod).where(PaymentMethod.id == uuid.UUID(pm1_id)))
    assert still_there is not None
    assert still_there.deleted_at is None


async def test_delete_only_payment_method_succeeds(client: AsyncClient, db: AsyncSession, monkeypatch) -> None:
    await _seed_plan(db, slug="free")
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    await _make_paid(db, organization_id)

    fake_provider = _fake_provider_for_payment_methods(ids_and_cards=[("pm_1", "visa", "4242")])
    monkeypatch.setattr("app.services.billing.payment_method_service.get_payment_provider", lambda: fake_provider)

    created = await client.post("/api/v1/billing/payment-methods", json={"stripe_payment_method_id": "pm_1"})
    pm1_id = created.json()["data"]["id"]

    response = await client.delete(f"/api/v1/billing/payment-methods/{pm1_id}")

    assert response.status_code == 200, response.text
    fake_provider.detach_payment_method.assert_awaited_once_with(payment_method_id="pm_1")


# ─── Multi-tenancy ───────────────────────────────────────────────────────────


async def test_payment_method_actions_are_org_scoped(client: AsyncClient, db: AsyncSession, monkeypatch) -> None:
    await _seed_plan(db, slug="free")

    registration_a = await register_user(client)
    organization_a_id = uuid.UUID(registration_a["data"]["organization_id"])
    await _make_paid(db, organization_a_id, stripe_customer_id="cus_a")

    fake_provider = _fake_provider_for_payment_methods(ids_and_cards=[("pm_a", "visa", "4242")])
    monkeypatch.setattr("app.services.billing.payment_method_service.get_payment_provider", lambda: fake_provider)

    created = await client.post("/api/v1/billing/payment-methods", json={"stripe_payment_method_id": "pm_a"})
    pm_a_id = created.json()["data"]["id"]

    client_b = AsyncClient(transport=client._transport, base_url="http://test")
    await register_user(client_b)

    response = await client_b.delete(f"/api/v1/billing/payment-methods/{pm_a_id}")
    assert response.status_code == 404

    response = await client_b.get("/api/v1/billing/payment-methods")
    assert response.status_code == 200
    assert response.json()["data"] == []  # org B never sees org A's payment methods


# ─── RBAC ────────────────────────────────────────────────────────────────────


async def test_manager_can_read_but_not_mutate_billing(client: AsyncClient, db: AsyncSession) -> None:
    await _seed_plan(db, slug="free")
    registration = await register_user(client)
    organization_id = registration["data"]["organization_id"]

    manager_client = await _invite_and_accept(
        client, db, organization_id=organization_id, role_name="manager"
    )

    read_response = await manager_client.get("/api/v1/billing/subscription")
    assert read_response.status_code == 200, read_response.text

    invoices_response = await manager_client.get("/api/v1/billing/invoices")
    assert invoices_response.status_code == 200, invoices_response.text

    mutate_response = await manager_client.post("/api/v1/billing/subscription/cancel")
    assert mutate_response.status_code == 403

    payment_method_response = await manager_client.post(
        "/api/v1/billing/payment-methods", json={"stripe_payment_method_id": "pm_x"}
    )
    assert payment_method_response.status_code == 403
