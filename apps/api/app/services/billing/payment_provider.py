"""
Provider-agnostic payment-provider abstraction. Mirrors
`app.services.email.sender_client` exactly — same shape, same reasoning
(that module's own docstring: "Mirrors `app.services.ai.llm_client` exactly —
same shape, same reasoning"). This is the third instance of that pattern: an
`ABC` provider interface + one concrete implementation + a single-dispatch
factory function.

This is the primary place the `stripe` SDK is imported and where
Stripe-specific types are ever spoken. `SubscriptionService`/
`BillingWebhookService` (prompts 15-17) call `get_payment_provider()` and
only ever see the small provider-agnostic dataclasses below — never a
`stripe.*` type. `app.services.billing.webhook_signature` is the one other
file in this package that also imports `stripe` directly (it needs only
`stripe.Webhook.construct_event`, not a full authenticated client, so the
webhook route doesn't have to require `stripe_secret_key` just to verify a
signature) — it reuses `provider_event_from_stripe_event` below rather than
re-deriving the `ProviderEvent` mapping. Outside `app/services/billing/*`,
nothing imports `stripe` directly. Unlike `llm_client.py`'s per-branch
deferred imports, `stripe` is imported at module level here: there is only
one provider today, and keeping the import module-level (rather than
deferred like the multi-provider LLM factory) is fine as long as it stays
isolated to this package, which is what actually matters.

Every Stripe SDK exception is caught and re-raised as `PaymentProviderError`
so no route or service anywhere else ever branches on a Stripe-specific
exception type — mirrors `EmailSendError`'s role for `sender_client.py`.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import stripe

from app.core.config import get_settings
from app.exceptions.errors import PaymentProviderError


def epoch_to_datetime(epoch_seconds: int | None) -> datetime | None:
    if epoch_seconds is None:
        return None
    return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc)


@dataclass
class CheckoutSession:
    id: str
    url: str


@dataclass
class ProviderSubscription:
    id: str
    customer_id: str
    status: str
    price_id: str | None
    current_period_start: datetime | None
    current_period_end: datetime | None
    cancel_at_period_end: bool


@dataclass
class ProviderPaymentMethod:
    id: str
    type: str
    brand: str | None
    last4: str | None
    exp_month: int | None
    exp_year: int | None


@dataclass
class ProviderEvent:
    id: str
    type: str
    data: dict[str, Any]
    raw: dict[str, Any]


class PaymentProvider(ABC):
    @abstractmethod
    async def create_customer(self, *, organization_id: str, email: str, name: str) -> str: ...

    @abstractmethod
    async def create_checkout_session(
        self, *, customer_id: str, price_id: str, success_url: str, cancel_url: str,
        client_reference_id: str | None = None,
    ) -> CheckoutSession: ...

    @abstractmethod
    async def create_billing_portal_session(self, *, customer_id: str, return_url: str) -> str: ...

    @abstractmethod
    async def get_subscription(self, *, subscription_id: str) -> ProviderSubscription: ...

    @abstractmethod
    async def update_subscription(
        self, *, subscription_id: str, new_price_id: str, proration_behavior: str
    ) -> ProviderSubscription: ...

    @abstractmethod
    async def cancel_subscription(self, *, subscription_id: str, at_period_end: bool) -> ProviderSubscription: ...

    @abstractmethod
    async def resume_subscription(self, *, subscription_id: str) -> ProviderSubscription: ...

    @abstractmethod
    async def list_payment_methods(self, *, customer_id: str) -> list[ProviderPaymentMethod]: ...

    @abstractmethod
    async def attach_payment_method(
        self, *, customer_id: str, payment_method_id: str
    ) -> ProviderPaymentMethod: ...

    @abstractmethod
    async def detach_payment_method(self, *, payment_method_id: str) -> None: ...

    @abstractmethod
    async def set_default_payment_method(self, *, customer_id: str, payment_method_id: str) -> None: ...

    @abstractmethod
    def verify_webhook_signature(self, *, payload: bytes, signature_header: str) -> ProviderEvent: ...


def _provider_subscription_from_stripe(subscription: "stripe.Subscription") -> ProviderSubscription:
    items = (subscription.get("items") or {}).get("data") or []
    item = items[0] if items else {}
    price = item.get("price") or {}
    return ProviderSubscription(
        id=subscription["id"],
        customer_id=subscription["customer"],
        status=subscription["status"],
        price_id=price.get("id"),
        current_period_start=epoch_to_datetime(
            subscription.get("current_period_start") or item.get("current_period_start")
        ),
        current_period_end=epoch_to_datetime(
            subscription.get("current_period_end") or item.get("current_period_end")
        ),
        cancel_at_period_end=bool(subscription.get("cancel_at_period_end")),
    )


def _provider_payment_method_from_stripe(payment_method: "stripe.PaymentMethod") -> ProviderPaymentMethod:
    card = payment_method.get("card") or {}
    return ProviderPaymentMethod(
        id=payment_method["id"],
        type=payment_method["type"],
        brand=card.get("brand"),
        last4=card.get("last4"),
        exp_month=card.get("exp_month"),
        exp_year=card.get("exp_year"),
    )


def provider_event_from_stripe_event(event: "stripe.Event") -> ProviderEvent:
    """The one place a verified `stripe.Event` is turned into the
    provider-agnostic `ProviderEvent` shape — shared by
    `StripePaymentProvider.verify_webhook_signature` and
    `app.services.billing.webhook_signature` so the mapping exists exactly
    once regardless of which of those two call sites verified the event."""
    return ProviderEvent(id=event["id"], type=event["type"], data=event["data"]["object"], raw=event.to_dict())


class StripePaymentProvider(PaymentProvider):
    def __init__(self, *, api_key: str, webhook_secret: str | None) -> None:
        self._client = stripe.StripeClient(api_key=api_key)
        self._webhook_secret = webhook_secret

    async def create_customer(self, *, organization_id: str, email: str, name: str) -> str:
        try:
            customer = await self._client.v1.customers.create_async(
                {"email": email, "name": name, "metadata": {"organization_id": organization_id}}
            )
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to create Stripe customer: {exc}") from exc
        return customer["id"]

    async def create_checkout_session(
        self, *, customer_id: str, price_id: str, success_url: str, cancel_url: str,
        client_reference_id: str | None = None,
    ) -> CheckoutSession:
        params: dict = {
            "mode": "subscription",
            "customer": customer_id,
            "line_items": [{"price": price_id, "quantity": 1}],
            "success_url": success_url,
            "cancel_url": cancel_url,
        }
        if client_reference_id is not None:
            # Consumed verbatim by the Webhook Ingestion module's
            # `checkout.session.completed` handler to resolve which
            # organization this session belongs to — see
            # `_resolve_organization_id` in `webhook_service.py`.
            params["client_reference_id"] = client_reference_id
        try:
            session = await self._client.v1.checkout.sessions.create_async(params)
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to create Stripe checkout session: {exc}") from exc
        return CheckoutSession(id=session["id"], url=session["url"])

    async def create_billing_portal_session(self, *, customer_id: str, return_url: str) -> str:
        try:
            session = await self._client.v1.billing_portal.sessions.create_async(
                {"customer": customer_id, "return_url": return_url}
            )
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to create Stripe billing portal session: {exc}") from exc
        return session["url"]

    async def get_subscription(self, *, subscription_id: str) -> ProviderSubscription:
        """Added for the Webhook Ingestion module's `checkout.session.
        completed` handler: the checkout session event payload only carries
        the new subscription's id, not its price/period — this fetches the
        full object so the handler can resolve `Plan`/`interval` and seed
        `current_period_start/end` correctly."""
        try:
            subscription = await self._client.v1.subscriptions.retrieve_async(subscription_id)
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to retrieve Stripe subscription: {exc}") from exc
        return _provider_subscription_from_stripe(subscription)

    async def update_subscription(
        self, *, subscription_id: str, new_price_id: str, proration_behavior: str
    ) -> ProviderSubscription:
        try:
            current = await self._client.v1.subscriptions.retrieve_async(subscription_id)
            item_id = current["items"]["data"][0]["id"]
            updated = await self._client.v1.subscriptions.update_async(
                subscription_id,
                {
                    "items": [{"id": item_id, "price": new_price_id}],
                    "proration_behavior": proration_behavior,
                },
            )
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to update Stripe subscription: {exc}") from exc
        return _provider_subscription_from_stripe(updated)

    async def cancel_subscription(self, *, subscription_id: str, at_period_end: bool) -> ProviderSubscription:
        try:
            if at_period_end:
                updated = await self._client.v1.subscriptions.update_async(
                    subscription_id, {"cancel_at_period_end": True}
                )
            else:
                updated = await self._client.v1.subscriptions.cancel_async(subscription_id)
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to cancel Stripe subscription: {exc}") from exc
        return _provider_subscription_from_stripe(updated)

    async def resume_subscription(self, *, subscription_id: str) -> ProviderSubscription:
        try:
            updated = await self._client.v1.subscriptions.update_async(
                subscription_id, {"cancel_at_period_end": False}
            )
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to resume Stripe subscription: {exc}") from exc
        return _provider_subscription_from_stripe(updated)

    async def list_payment_methods(self, *, customer_id: str) -> list[ProviderPaymentMethod]:
        try:
            payment_methods = await self._client.v1.payment_methods.list_async(
                {"customer": customer_id, "type": "card"}
            )
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to list Stripe payment methods: {exc}") from exc
        return [_provider_payment_method_from_stripe(pm) for pm in payment_methods["data"]]

    async def attach_payment_method(
        self, *, customer_id: str, payment_method_id: str
    ) -> ProviderPaymentMethod:
        """Attaches a `PaymentMethod` that was already created client-side
        via Stripe Elements/`SetupIntent` — raw card data never reaches this
        backend (see docs/billing-architecture.md §9). Attaching also fires
        Stripe's own `payment_method.attached` webhook, so the local
        `PaymentMethod` row is synced twice (here, for the immediate response
        the caller needs, and via the webhook, which is idempotent by
        `stripe_payment_method_id`)."""
        try:
            payment_method = await self._client.v1.payment_methods.attach_async(
                payment_method_id, {"customer": customer_id}
            )
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to attach Stripe payment method: {exc}") from exc
        return _provider_payment_method_from_stripe(payment_method)

    async def detach_payment_method(self, *, payment_method_id: str) -> None:
        try:
            await self._client.v1.payment_methods.detach_async(payment_method_id)
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to detach Stripe payment method: {exc}") from exc

    async def set_default_payment_method(self, *, customer_id: str, payment_method_id: str) -> None:
        try:
            await self._client.v1.customers.update_async(
                customer_id, {"invoice_settings": {"default_payment_method": payment_method_id}}
            )
        except stripe.StripeError as exc:
            raise PaymentProviderError(f"Failed to set default Stripe payment method: {exc}") from exc

    def verify_webhook_signature(self, *, payload: bytes, signature_header: str) -> ProviderEvent:
        if not self._webhook_secret:
            raise PaymentProviderError("Stripe webhook secret is not configured.")
        try:
            event = stripe.Webhook.construct_event(payload, signature_header, self._webhook_secret)
        except (stripe.SignatureVerificationError, ValueError) as exc:
            raise PaymentProviderError(f"Invalid Stripe webhook signature: {exc}") from exc
        return provider_event_from_stripe_event(event)


def get_payment_provider() -> PaymentProvider:
    """The single point of payment-provider branching, mirrors
    `get_chat_model`/`get_sender_client`. Reads `Settings.payment_provider`
    (default "stripe"); adding a second provider means adding one branch
    here, nothing else in the codebase imports `stripe` directly."""
    settings = get_settings()
    if settings.payment_provider == "stripe":
        if not settings.stripe_secret_key:
            raise PaymentProviderError("No Stripe secret key is configured for this deployment.")
        return StripePaymentProvider(
            api_key=settings.stripe_secret_key, webhook_secret=settings.stripe_webhook_secret
        )
    raise PaymentProviderError(f"Unsupported payment provider: '{settings.payment_provider}'.")
