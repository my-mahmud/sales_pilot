"""
Billing Foundation (schema + seed data + payment-provider abstraction) tests.

Covers:
- `get_payment_provider()` dispatch: default config -> `StripePaymentProvider`,
  unconfigured/unknown provider -> `PaymentProviderError`.
- `StripePaymentProvider` methods with the `stripe` SDK fully mocked — this
  suite never hits the real Stripe API or requires live credentials.
- Every `stripe.StripeError` subtype is verified to surface as
  `PaymentProviderError`, never a raw Stripe exception type.
- The Plan/PlanFeature seed data the billing foundation migration
  (`f2a6c9d3b8e1_billing_foundation`) writes, exercised by calling the
  migration module's own seed helpers directly against the test database
  (not a reimplementation of them) — proves both the exact feature matrix
  and that re-seeding is idempotent.
- The `billing.read` permission backfill the same migration performs for
  pre-existing organizations' system roles.
"""

import importlib.util
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import stripe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import PaymentProviderError, PlanLimitExceededError, SubscriptionNotFoundError
from app.models.identity.models import Organization, Permission, Role, RolePermission
from app.models.remaining_domains import Plan, PlanFeature
from app.services.billing.payment_provider import StripePaymentProvider, get_payment_provider

# Note: no module-level `pytestmark = pytest.mark.asyncio` here (unlike other
# suites in this package) — this file mixes sync and async tests, and
# `asyncio_mode = "auto"` in pyproject.toml already auto-detects `async def`
# tests without it.


def _load_migration_module():
    path = (
        Path(__file__).resolve().parents[2] / "alembic" / "versions" / "f2a6c9d3b8e1_billing_foundation.py"
    )
    spec = importlib.util.spec_from_file_location("billing_foundation_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ─── get_payment_provider() dispatch ────────────────────────────────────────


async def test_get_payment_provider_returns_stripe_for_default_config(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "payment_provider", "stripe")
    monkeypatch.setattr(get_settings(), "stripe_secret_key", "sk_test_123")

    provider = get_payment_provider()

    assert isinstance(provider, StripePaymentProvider)


async def test_get_payment_provider_raises_for_unknown_provider(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "payment_provider", "paddle")

    with pytest.raises(PaymentProviderError):
        get_payment_provider()


async def test_get_payment_provider_raises_when_stripe_key_unconfigured(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "payment_provider", "stripe")
    monkeypatch.setattr(get_settings(), "stripe_secret_key", None)

    with pytest.raises(PaymentProviderError):
        get_payment_provider()


# ─── StripePaymentProvider — happy paths (stripe SDK mocked) ───────────────


def _provider(webhook_secret: str | None = "whsec_test") -> StripePaymentProvider:
    return StripePaymentProvider(api_key="sk_test_123", webhook_secret=webhook_secret)


def _mock_client(provider: StripePaymentProvider) -> MagicMock:
    client = MagicMock()
    provider._client = client
    return client


def _fake_subscription(*, id="sub_1", status="active", cancel_at_period_end=False, price_id="price_1") -> stripe.Subscription:
    # A real Stripe object, as the SDK returns: the provider relies on `.to_dict()`.
    return stripe.Subscription.construct_from({
        "id": id,
        "customer": "cus_1",
        "status": status,
        "cancel_at_period_end": cancel_at_period_end,
        "items": {
            "data": [
                {
                    "price": {"id": price_id},
                    "current_period_start": 1700000000,
                    "current_period_end": 1702592000,
                }
            ]
        },
    }, "sk_test_123")


async def test_create_customer_returns_stripe_customer_id() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.customers.create_async = AsyncMock(return_value={"id": "cus_123"})

    customer_id = await provider.create_customer(organization_id="org-1", email="a@b.com", name="Acme")

    assert customer_id == "cus_123"
    client.v1.customers.create_async.assert_awaited_once()


async def test_create_checkout_session_returns_id_and_url() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.checkout.sessions.create_async = AsyncMock(
        return_value={"id": "cs_123", "url": "https://checkout.stripe.com/cs_123"}
    )

    session = await provider.create_checkout_session(
        customer_id="cus_123", price_id="price_123",
        success_url="https://app.test/success", cancel_url="https://app.test/cancel",
    )

    assert session.id == "cs_123"
    assert session.url == "https://checkout.stripe.com/cs_123"


async def test_create_billing_portal_session_returns_url() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.billing_portal.sessions.create_async = AsyncMock(
        return_value={"url": "https://billing.stripe.com/p/1"}
    )

    url = await provider.create_billing_portal_session(customer_id="cus_123", return_url="https://app.test/settings")

    assert url == "https://billing.stripe.com/p/1"


async def test_update_subscription_swaps_price_on_the_existing_item() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.subscriptions.retrieve_async = AsyncMock(
        return_value={"items": {"data": [{"id": "si_1", "price": {"id": "price_old"}}]}}
    )
    client.v1.subscriptions.update_async = AsyncMock(return_value=_fake_subscription(price_id="price_new"))

    result = await provider.update_subscription(
        subscription_id="sub_1", new_price_id="price_new", proration_behavior="create_prorations"
    )

    assert result.price_id == "price_new"
    args, _ = client.v1.subscriptions.update_async.call_args
    assert args[0] == "sub_1"
    assert args[1]["items"] == [{"id": "si_1", "price": "price_new"}]
    assert args[1]["proration_behavior"] == "create_prorations"


async def test_cancel_subscription_at_period_end_sets_flag_without_deleting() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.subscriptions.update_async = AsyncMock(return_value=_fake_subscription(cancel_at_period_end=True))

    result = await provider.cancel_subscription(subscription_id="sub_1", at_period_end=True)

    assert result.cancel_at_period_end is True
    client.v1.subscriptions.update_async.assert_awaited_once_with("sub_1", {"cancel_at_period_end": True})
    client.v1.subscriptions.cancel_async.assert_not_called()


async def test_cancel_subscription_immediate_calls_cancel() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.subscriptions.cancel_async = AsyncMock(return_value=_fake_subscription(status="canceled"))

    result = await provider.cancel_subscription(subscription_id="sub_1", at_period_end=False)

    assert result.status == "canceled"
    client.v1.subscriptions.cancel_async.assert_awaited_once_with("sub_1")


async def test_resume_subscription_clears_cancel_flag() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.subscriptions.update_async = AsyncMock(return_value=_fake_subscription(cancel_at_period_end=False))

    result = await provider.resume_subscription(subscription_id="sub_1")

    assert result.cancel_at_period_end is False
    client.v1.subscriptions.update_async.assert_awaited_once_with("sub_1", {"cancel_at_period_end": False})


async def test_list_payment_methods_maps_card_fields() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.payment_methods.list_async = AsyncMock(
        return_value={
            "data": [
                stripe.PaymentMethod.construct_from({
                    "id": "pm_1", "type": "card",
                    "card": {"brand": "visa", "last4": "4242", "exp_month": 4, "exp_year": 2030},
                }, "sk_test_123"),
            ]
        }
    )

    methods = await provider.list_payment_methods(customer_id="cus_123")

    assert len(methods) == 1
    assert methods[0].id == "pm_1"
    assert methods[0].brand == "visa"
    assert methods[0].last4 == "4242"
    assert methods[0].exp_month == 4
    assert methods[0].exp_year == 2030


async def test_detach_payment_method_calls_provider() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.payment_methods.detach_async = AsyncMock(return_value={"id": "pm_1"})

    await provider.detach_payment_method(payment_method_id="pm_1")

    client.v1.payment_methods.detach_async.assert_awaited_once_with("pm_1")


async def test_set_default_payment_method_updates_invoice_settings() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.customers.update_async = AsyncMock(return_value={"id": "cus_1"})

    await provider.set_default_payment_method(customer_id="cus_1", payment_method_id="pm_1")

    client.v1.customers.update_async.assert_awaited_once_with(
        "cus_1", {"invoice_settings": {"default_payment_method": "pm_1"}}
    )


def test_verify_webhook_signature_success(monkeypatch) -> None:
    provider = _provider()
    fake_event = stripe.Event.construct_from(
        {"id": "evt_1", "type": "invoice.paid", "data": {"object": {"id": "in_1"}}}, "sk_test_123"
    )
    monkeypatch.setattr(stripe.Webhook, "construct_event", lambda *a, **k: fake_event)

    event = provider.verify_webhook_signature(payload=b"{}", signature_header="t=1,v1=abc")

    assert event.id == "evt_1"
    assert event.type == "invoice.paid"
    assert event.data == {"id": "in_1"}


def test_verify_webhook_signature_missing_secret_raises() -> None:
    provider = _provider(webhook_secret=None)

    with pytest.raises(PaymentProviderError):
        provider.verify_webhook_signature(payload=b"{}", signature_header="t=1,v1=abc")


def test_verify_webhook_signature_invalid_signature_raises(monkeypatch) -> None:
    provider = _provider()

    def _raise(*_args, **_kwargs):
        raise stripe.SignatureVerificationError("bad signature", "t=1,v1=abc")

    monkeypatch.setattr(stripe.Webhook, "construct_event", _raise)

    with pytest.raises(PaymentProviderError):
        provider.verify_webhook_signature(payload=b"{}", signature_header="t=1,v1=abc")


# ─── Every stripe.StripeError subtype surfaces as PaymentProviderError ─────


async def test_create_customer_wraps_stripe_error() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.customers.create_async = AsyncMock(side_effect=stripe.APIConnectionError("network down"))

    with pytest.raises(PaymentProviderError):
        await provider.create_customer(organization_id="org-1", email="a@b.com", name="Acme")


async def test_create_checkout_session_wraps_stripe_error() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.checkout.sessions.create_async = AsyncMock(
        side_effect=stripe.InvalidRequestError("no such price", "price_id")
    )

    with pytest.raises(PaymentProviderError):
        await provider.create_checkout_session(
            customer_id="cus_1", price_id="bad_price",
            success_url="https://app.test/success", cancel_url="https://app.test/cancel",
        )


async def test_create_billing_portal_session_wraps_stripe_error() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.billing_portal.sessions.create_async = AsyncMock(
        side_effect=stripe.AuthenticationError("bad api key")
    )

    with pytest.raises(PaymentProviderError):
        await provider.create_billing_portal_session(customer_id="cus_1", return_url="https://app.test/settings")


async def test_update_subscription_wraps_stripe_error() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.subscriptions.retrieve_async = AsyncMock(
        side_effect=stripe.InvalidRequestError("no such subscription", "subscription_id")
    )

    with pytest.raises(PaymentProviderError):
        await provider.update_subscription(
            subscription_id="bad_sub", new_price_id="price_1", proration_behavior="create_prorations"
        )


async def test_cancel_subscription_wraps_stripe_error() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.subscriptions.cancel_async = AsyncMock(side_effect=stripe.RateLimitError("slow down"))

    with pytest.raises(PaymentProviderError):
        await provider.cancel_subscription(subscription_id="sub_1", at_period_end=False)


async def test_resume_subscription_wraps_stripe_error() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.subscriptions.update_async = AsyncMock(side_effect=stripe.APIError("stripe is down"))

    with pytest.raises(PaymentProviderError):
        await provider.resume_subscription(subscription_id="sub_1")


async def test_list_payment_methods_wraps_stripe_error() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.payment_methods.list_async = AsyncMock(side_effect=stripe.APIConnectionError("network down"))

    with pytest.raises(PaymentProviderError):
        await provider.list_payment_methods(customer_id="cus_1")


async def test_detach_payment_method_wraps_stripe_error() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.payment_methods.detach_async = AsyncMock(
        side_effect=stripe.InvalidRequestError("no such payment method", "payment_method")
    )

    with pytest.raises(PaymentProviderError):
        await provider.detach_payment_method(payment_method_id="bad_pm")


async def test_set_default_payment_method_wraps_stripe_error() -> None:
    provider = _provider()
    client = _mock_client(provider)
    client.v1.customers.update_async = AsyncMock(
        side_effect=stripe.InvalidRequestError("no such customer", "customer")
    )

    with pytest.raises(PaymentProviderError):
        await provider.set_default_payment_method(customer_id="bad_cus", payment_method_id="pm_1")


# ─── New billing exceptions ─────────────────────────────────────────────────


def test_plan_limit_exceeded_error_carries_meta_for_frontend() -> None:
    error = PlanLimitExceededError(feature_key="leads", limit=100, current=100)

    assert error.status_code == 402
    assert error.error_code == "plan_limit_exceeded"
    assert error.meta == {"feature_key": "leads", "limit": 100, "current": 100}


def test_subscription_not_found_error_is_a_not_found_error() -> None:
    error = SubscriptionNotFoundError()

    assert error.status_code == 404
    assert error.error_code == "subscription_not_found"


# ─── Migration seed data: plans + plan_features ────────────────────────────


async def test_seed_plans_and_features_match_spec_and_are_idempotent(db: AsyncSession) -> None:
    migration = _load_migration_module()
    conn = await db.connection()

    plan_ids = await conn.run_sync(migration._seed_plans)
    await conn.run_sync(migration._seed_plan_features, plan_ids)
    await db.commit()

    plans = (await db.execute(select(Plan))).scalars().all()
    assert len(plans) == 4
    by_slug = {p.slug: p for p in plans}
    assert by_slug["free"].price_monthly == 0
    assert by_slug["free"].price_annual == 0
    assert by_slug["pro"].price_monthly == 19
    assert by_slug["pro"].price_annual == 190
    assert by_slug["team"].price_annual == 490
    assert by_slug["business"].price_annual == 990
    assert all(p.currency == "USD" and p.is_active for p in plans)

    features = (await db.execute(select(PlanFeature))).scalars().all()
    assert len(features) == 4 * len(migration._PLAN_FEATURES)

    def _feature(slug: str, key: str) -> PlanFeature:
        plan_id = by_slug[slug].id
        return next(f for f in features if f.plan_id == plan_id and f.feature_key == key)

    # Spot-check representative rows from the STEP 2 feature matrix.
    assert _feature("free", "leads").limit_value == 100
    assert _feature("free", "leads").is_unlimited is False
    assert _feature("pro", "leads").is_unlimited is True
    assert _feature("team", "users").limit_value == 10
    assert _feature("business", "users").is_unlimited is True
    assert _feature("free", "ai_research").is_enabled is False
    assert _feature("pro", "ai_research").is_enabled is True
    assert _feature("pro", "shared_inbox").is_enabled is False
    assert _feature("team", "shared_inbox").is_enabled is True
    assert _feature("team", "sso").is_enabled is False
    assert _feature("business", "sso").is_enabled is True
    assert _feature("free", "ai_emails_per_day").limit_value == 5
    assert _feature("team", "ai_emails_per_day").is_unlimited is True
    # workspaces is 1 for every plan — documented open decision (§10.1 of
    # docs/billing-architecture.md), not a bug: single-org-per-user means no
    # code path can exceed 1 workspace regardless of plan today.
    for slug in ("free", "pro", "team", "business"):
        feature = _feature(slug, "workspaces")
        assert feature.limit_value == 1
        assert feature.is_unlimited is False

    # Idempotent: re-running the seed must not duplicate rows or error.
    conn2 = await db.connection()
    plan_ids_again = await conn2.run_sync(migration._seed_plans)
    await conn2.run_sync(migration._seed_plan_features, plan_ids_again)
    await db.commit()

    assert plan_ids_again == plan_ids
    plans_again = (await db.execute(select(Plan))).scalars().all()
    features_again = (await db.execute(select(PlanFeature))).scalars().all()
    assert len(plans_again) == 4
    assert len(features_again) == 4 * len(migration._PLAN_FEATURES)


# ─── Migration backfill: billing.read permission ───────────────────────────


async def test_grant_billing_read_backfills_owner_admin_manager_only(db: AsyncSession) -> None:
    migration = _load_migration_module()

    org = Organization(name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}")
    db.add(org)
    await db.flush()

    role_names = ["owner", "admin", "manager", "sales", "member", "viewer"]
    roles = {name: Role(organization_id=org.id, name=name, is_system=True) for name in role_names}
    db.add_all(roles.values())

    # A pre-existing billing.manage grant for owner — must survive untouched
    # and unduplicated; this backfill only ever grants billing.read.
    manage_permission = Permission(resource="billing", action="manage")
    db.add(manage_permission)
    await db.flush()
    db.add(RolePermission(role_id=roles["owner"].id, permission_id=manage_permission.id))
    await db.commit()

    conn = await db.connection()
    await conn.run_sync(migration._grant_billing_read)
    await db.commit()

    granted = await _roles_granted(db, org.id, resource="billing", action="read")
    assert granted == {"owner", "admin", "manager"}

    manage_rows = (
        await db.execute(select(RolePermission).where(RolePermission.permission_id == manage_permission.id))
    ).all()
    assert len(manage_rows) == 1  # unchanged, not duplicated

    # Idempotent: running the backfill again must not duplicate or error.
    conn2 = await db.connection()
    await conn2.run_sync(migration._grant_billing_read)
    await db.commit()

    granted_again = await _roles_granted(db, org.id, resource="billing", action="read")
    assert granted_again == {"owner", "admin", "manager"}


async def _roles_granted(db: AsyncSession, organization_id: uuid.UUID, *, resource: str, action: str) -> set[str]:
    result = await db.execute(
        select(Role.name)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            Permission.resource == resource,
            Permission.action == action,
            Role.organization_id == organization_id,
        )
    )
    return {row[0] for row in result.all()}
