"""
Stripe webhook signature verification. Mirrors
`app.services.email.webhook_signature`'s structure and role: the route
verifies the signature on the raw request body before touching the database,
and never trusts payload content otherwise. Unlike the email module's
hand-rolled "generic" HMAC scheme (no ESP-specific SDK to lean on there),
Stripe ships a correct, tested verifier in its own SDK
(`stripe.Webhook.construct_event`) — this wraps that rather than
reimplementing HMAC verification for a scheme the SDK already gets right.

Deliberately a standalone function here rather than routed through
`get_payment_provider().verify_webhook_signature` (also available, and used
identically by any future in-process caller that already holds a
`PaymentProvider`): `get_payment_provider()` requires `stripe_secret_key` to
be configured (it constructs an authenticated API client), but verifying a
webhook signature only ever needs `stripe_webhook_secret` — a webhook
receiver shouldn't fail to start just because the API secret isn't set. This
and `app.services.billing.payment_provider` are the only two files that
import the `stripe` SDK; both stay inside `app/services/billing/*`, and this
module reuses `provider_event_from_stripe_event` from the other rather than
re-deriving the `ProviderEvent` mapping.

Verification failures raise `AuthenticationError` (not `PaymentProviderError`)
so the webhook route's error handling matches `receive_email_webhook`'s own
contract exactly — a 401, not a 502.
"""

import stripe

from app.core.config import get_settings
from app.exceptions.errors import AuthenticationError
from app.services.billing.payment_provider import ProviderEvent, provider_event_from_stripe_event


def verify_stripe_webhook_signature(*, payload: bytes, signature_header: str) -> ProviderEvent:
    """Unset `stripe_webhook_secret` means every delivery is rejected
    outright — same posture as `inbound_email_basic_auth_password` (see
    `app/core/config.py`): never accept an unauthenticated billing webhook,
    not even in dev."""
    settings = get_settings()
    if not settings.stripe_webhook_secret:
        raise AuthenticationError("Stripe webhook signing secret is not configured.")
    try:
        event = stripe.Webhook.construct_event(payload, signature_header, settings.stripe_webhook_secret)
    except (stripe.SignatureVerificationError, ValueError) as exc:
        raise AuthenticationError("Invalid Stripe webhook signature.") from exc
    return provider_event_from_stripe_event(event)
