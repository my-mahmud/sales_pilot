"""
Celery beat periodic tasks: Billing -> Webhook Ingestion & Background Jobs.

Each task is a thin sync wrapper (`asyncio.run(run_with_fresh_session(...))`,
same shape as `meeting_tasks.py`) around a module-level async function — kept
separate (rather than an inline closure) so the actual logic is directly
unit-testable against the pytest session fixture without going through
Celery/`asyncio.run` at all.

`billing.check_trial_expirations` is deliberately NOT implemented here.
`docs/billing-architecture.md` §10.3 flags trials as an open product
decision, and the pricing grid (Free/Pro/Team/Business, flat monthly/annual)
shows no trial period being offered — `SubscriptionStatusEnum.TRIALING` and
the trial-related webhook branches this task would guard simply go unused.
Building a beat task for a feature that isn't offered would be dead code with
nothing to test against; add it if/when trials are actually turned on.
"""

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import NotFoundError
from app.models.enums import NotificationTypeEnum
from app.models.identity.models import Organization
from app.repositories.billing_event_repository import BillingEventRepository
from app.repositories.notification_repository import NotificationRepository
from app.repositories.subscription_repository import SubscriptionRepository
from app.services.billing.webhook_service import BillingWebhookService, provider_event_from_billing_event
from app.services.email_service import send_dunning_reminder_email
from app.services.system_actor import resolve_org_owner
from app.workers.celery_app import celery_app
from app.workers.session_utils import run_with_fresh_session

# Rows younger than this are left alone — a webhook request that's still
# genuinely in flight shouldn't be raced by the sweep.
_PENDING_RETRY_THRESHOLD_SECONDS = 30

# A dunning reminder is sent at most once per subscription per this window,
# tracked via `Subscription.metadata_["last_dunning_reminder_at"]` rather
# than a new table — same reasoning as `meeting_tasks.py`'s
# already-reminded check, just backed by a field instead of a query.
_DUNNING_REMINDER_INTERVAL = timedelta(hours=24)


async def _process_pending_billing_events(session: AsyncSession) -> None:
    """Retry backstop for `BillingWebhookService.redispatch`: sweeps
    `BillingEvent` rows left in `status="pending"` — i.e. the idempotency row
    was durably inserted but dispatch never reached a terminal status
    (process crash mid-handler), not rows whose handler ran and raised
    (those are already `"failed"` and are not retried here)."""
    threshold = datetime.now(timezone.utc) - timedelta(seconds=_PENDING_RETRY_THRESHOLD_SECONDS)
    billing_events = BillingEventRepository(session)
    service = BillingWebhookService(session)
    for event_row in await billing_events.list_pending_older_than(threshold):
        await service.redispatch(event_row.id, provider_event_from_billing_event(event_row))


async def _dunning_check(session: AsyncSession) -> None:
    """For `Subscription` rows in `PAST_DUE`, sends an in-app `Notification`
    and a reminder email — at most once per 24h per subscription, regardless
    of how many times this beat task ticks while the subscription stays past
    due."""
    subscriptions = SubscriptionRepository(session)
    notifications = NotificationRepository(session)
    now = datetime.now(timezone.utc)

    for subscription in await subscriptions.list_past_due():
        last_sent_raw = (subscription.metadata_ or {}).get("last_dunning_reminder_at")
        if last_sent_raw:
            last_sent = datetime.fromisoformat(last_sent_raw)
            if now - last_sent < _DUNNING_REMINDER_INTERVAL:
                continue

        try:
            owner = await resolve_org_owner(session, subscription.organization_id)
        except NotFoundError:
            continue
        organization = await session.get(Organization, subscription.organization_id)
        organization_name = organization.name if organization else "your workspace"

        await notifications.create(
            organization_id=subscription.organization_id, user_id=owner.id,
            notification_type=NotificationTypeEnum.BILLING_DUNNING_REMINDER.value,
            title="Payment still failing",
            body="We still can't process your payment. Update your payment method to avoid service interruption.",
            entity_type="subscription", entity_id=subscription.id, action_url="/settings/billing",
        )
        await send_dunning_reminder_email(
            to=owner.email, first_name=owner.first_name, organization_name=organization_name
        )

        metadata = dict(subscription.metadata_ or {})
        metadata["last_dunning_reminder_at"] = now.isoformat()
        subscription.metadata_ = metadata
        await session.flush()

    await session.commit()


@celery_app.task(name="billing.rollup_usage", acks_late=True)
def rollup_billing_usage() -> None:
    """Reads the day's Redis usage counters (`EntitlementService`, prompt 17)
    and writes durable `UsageRecord` rows. `EntitlementService` doesn't exist
    yet — this is intentionally a structural no-op until it lands, per this
    module's own spec ("acceptable for it to be a no-op until prompt 17
    lands; do not block this phase on it"). Do not add `UsageRecord` writes
    here without that service's actual counter-reading logic."""
    return


@celery_app.task(name="billing.process_pending_events", acks_late=True)
def process_pending_billing_events() -> None:
    asyncio.run(run_with_fresh_session(_process_pending_billing_events))


@celery_app.task(name="billing.dunning_check", acks_late=True)
def dunning_check() -> None:
    asyncio.run(run_with_fresh_session(_dunning_check))
