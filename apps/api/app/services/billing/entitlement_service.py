"""
Billing -> Plan Enforcement.

`EntitlementService` is the single place that resolves "is this organization
allowed to do X" against its current `Subscription` -> `Plan` ->
`PlanFeature` row. No route or other service queries `plan_features`
directly or re-implements a count/Redis check inline — everything funnels
through here, exactly the same "one place, no duplication" posture
`RBACService` gives permission checks.

`workspaces` is a **deliberate non-implementation**: no code path in this
application can create a second organization for an already-registered user
today — registration creates exactly one organization, and multi-org
membership is explicitly deferred (see `docs/billing-architecture.md`
§10.1, and `OrganizationInvitation`'s docstring in
`app/models/identity/models.py`). Enforcing a limit with no way to ever
exceed it is dead code: `get_limit`/`check_limit` do not special-case
`"workspaces"`, and nothing in this codebase calls
`check_limit(..., "workspaces")`. Do not add such a call without first
building the `OrganizationMembership` model this depends on, and do not
repurpose `Team` as a stand-in "workspace" to work around this — that would
conflate two different concepts the codebase has already decided are
distinct (see `get_current_workspace`'s docstring in
`app/auth/dependencies.py`).

Fail-open vs fail-closed, by design:
- `get_limit` (numeric caps): a missing `PlanFeature` row is treated as
  unlimited. In a correctly migrated system every (plan, feature_key) pair
  is seeded (see `test_seed_plans_and_features_match_spec_and_are_idempotent`),
  so this only matters for a data-integrity gap — and temporarily not
  enforcing a cap is a smaller failure than blocking a paying customer's
  legitimate usage because of a seed bug.
- `check_feature` (boolean gates): a missing row is treated as disabled.
  Silently granting a paid-only feature to a Free org because of the same
  kind of gap is the worse failure mode for a boolean feature flag.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis_pool
from app.exceptions.errors import PlanLimitExceededError, SubscriptionNotFoundError
from app.models.enums import IntegrationTypeEnum
from app.models.remaining_domains import Subscription
from app.repositories.campaign_repository import CampaignRepository
from app.repositories.integration_repository import IntegrationRepository
from app.repositories.lead_repository import LeadRepository
from app.repositories.organization_repository import OrganizationRepository
from app.repositories.plan_feature_repository import PlanFeatureRepository
from app.repositories.subscription_repository import SubscriptionRepository
from app.services.billing.usage_counters import (
    decrement_ai_emails_sent_today,
    get_ai_emails_sent_today,
    increment_ai_emails_sent_today,
)

# Mailbox-vs-everything-else: the only integration types that represent an
# outreach-sending mailbox connection, as opposed to calendar/CRM/automation/
# AI-provider integrations also modeled on the same `Integration` table (see
# `IntegrationTypeEnum`). Only `smtp` is actually creatable today (see
# `EmailSenderSettingsService`); `gmail`/`outlook_email` are reserved for a
# future OAuth mailbox connect flow that reuses the same `mailboxes` limit.
_MAILBOX_INTEGRATION_TYPES = (
    IntegrationTypeEnum.SMTP.value, IntegrationTypeEnum.GMAIL.value, IntegrationTypeEnum.OUTLOOK_EMAIL.value,
)

# feature_key -> whether it's a numeric/countable limit this service knows how
# to resolve current usage for. Boolean-only feature keys (ai_research,
# ai_personalization, ai_followups, calendar_integration, shared_inbox,
# api_access, webhooks, white_label, audit_logs, sso, priority_support) are
# gated purely through `check_feature` and never appear here.
_COUNTED_FEATURE_KEYS: tuple[str, ...] = ("users", "mailboxes", "campaigns", "leads", "ai_emails_per_day")


@dataclass
class FeatureUsage:
    feature_key: str
    current: int
    limit: int | None
    is_unlimited: bool


@dataclass
class UsageSummary:
    organization_name: str
    plan_name: str
    plan_slug: str
    subscription_status: str
    interval: str
    current_period_end: datetime | None
    emails_sent_today: int
    emails_remaining_today: int | None
    features: list[FeatureUsage] = field(default_factory=list)


class EntitlementService:
    def __init__(self, db: AsyncSession, redis: Redis | None = None) -> None:
        self.db = db
        self._redis = redis
        self.subscriptions = SubscriptionRepository(db)
        self.plan_features = PlanFeatureRepository(db)
        self.organizations = OrganizationRepository(db)
        self.integrations = IntegrationRepository(db)
        self.campaigns = CampaignRepository(db)
        self.leads = LeadRepository(db)

    @property
    def redis(self) -> Redis:
        """Lazily resolved so callers that already have a request-scoped
        client (the `GET /billing/usage` route, `require_plan_limit`/
        `require_plan_feature`) can inject it, while callers deep inside a
        service that isn't itself Redis-DI'd (`EmailSendingService`) can
        still use this service without threading a `Redis` client through
        an unrelated constructor — same shared connection pool either way
        (`app.core.redis.get_redis_pool`)."""
        if self._redis is None:
            self._redis = Redis(connection_pool=get_redis_pool())
        return self._redis

    # ─── Subscription/plan resolution ──────────────────────────────────────

    async def _current_subscription(self, organization_id: uuid.UUID) -> Subscription:
        subscription = await self.subscriptions.get_by_organization_id(organization_id)
        if subscription is None:
            raise SubscriptionNotFoundError()
        return subscription

    # ─── Limits / features ──────────────────────────────────────────────────

    async def get_limit(self, organization_id: uuid.UUID, feature_key: str) -> int | None:
        """None = unlimited. An organization with no `Subscription` row at
        all is treated the same as a missing `PlanFeature` row — unlimited,
        not an error. Every organization gets one at creation time (see
        `OrganizationService.create_with_owner_role`), so in a fully
        bootstrapped system this only matters for a data gap — and, same
        reasoning as the module docstring's fail-open/fail-closed split,
        `require_plan_limit`/`require_plan_feature` must never turn into a
        single point of failure that blocks every other route (invites,
        leads, campaigns, ...) just because billing data isn't present for
        this org. Contrast `SubscriptionService.get_current_subscription`,
        which legitimately 404s — that route's whole purpose is displaying
        subscription state, so "none exists" is itself the answer."""
        subscription = await self.subscriptions.get_by_organization_id(organization_id)
        if subscription is None:
            return None
        feature = await self.plan_features.get(subscription.plan_id, feature_key)
        if feature is None or feature.is_unlimited:
            return None
        return feature.limit_value

    async def check_limit(self, organization_id: uuid.UUID, feature_key: str, amount: int = 1) -> None:
        limit = await self.get_limit(organization_id, feature_key)
        if limit is None:
            return
        current = await self._current_usage(organization_id, feature_key)
        if current + amount > limit:
            raise PlanLimitExceededError(feature_key=feature_key, limit=limit, current=current)

    async def check_feature(self, organization_id: uuid.UUID, feature_key: str) -> None:
        """See `get_limit`'s docstring for why a missing `Subscription` row
        (as opposed to a missing `PlanFeature` row on an existing
        subscription, which fails closed) is treated as "nothing to gate
        against" rather than disabled."""
        subscription = await self.subscriptions.get_by_organization_id(organization_id)
        if subscription is None:
            return
        feature = await self.plan_features.get(subscription.plan_id, feature_key)
        is_enabled = feature.is_enabled if feature is not None else False
        if not is_enabled:
            raise PlanLimitExceededError(feature_key=feature_key, limit=0, current=1)

    async def _current_usage(self, organization_id: uuid.UUID, feature_key: str) -> int:
        if feature_key == "users":
            return await self.organizations.count_members(organization_id)
        if feature_key == "mailboxes":
            return await self.integrations.count_org_level_by_types(organization_id, _MAILBOX_INTEGRATION_TYPES)
        if feature_key == "campaigns":
            return await self.campaigns.count_for_organization(organization_id)
        if feature_key == "leads":
            return await self.leads.count_for_organization(organization_id)
        if feature_key == "ai_emails_per_day":
            return await get_ai_emails_sent_today(self.redis, organization_id)
        raise ValueError(f"No usage-counting strategy is defined for feature_key '{feature_key}'.")

    # ─── ai_emails_per_day: atomic reserve/release (send-time enforcement) ──

    async def reserve_ai_email_send(self, organization_id: uuid.UUID) -> None:
        """The race-safe enforcement boundary for actually SENDING an
        AI-generated email (see `EmailSendingService._attempt_send`).
        Atomic INCR-first: the counter is incremented before the limit is
        checked, so two concurrent requests can never both read the same
        "one slot left" state and both proceed — whichever loses the race
        sees a count that already exceeds the limit and is rejected,
        immediately releasing (decrementing) the slot it provisionally
        took. Unlike `check_limit`, this both checks AND provisionally
        consumes one unit of quota in one atomic operation. Callers MUST
        call `release_ai_email_reservation` if the send this reserved for
        doesn't end up succeeding — the increment is a reservation, not a
        confirmation, until the send actually completes."""
        limit = await self.get_limit(organization_id, "ai_emails_per_day")
        if limit is None:
            await increment_ai_emails_sent_today(self.redis, organization_id)  # unlimited: track only
            return
        current = await increment_ai_emails_sent_today(self.redis, organization_id)
        if current > limit:
            await decrement_ai_emails_sent_today(self.redis, organization_id)
            raise PlanLimitExceededError(feature_key="ai_emails_per_day", limit=limit, current=current - 1)

    async def release_ai_email_reservation(self, organization_id: uuid.UUID) -> None:
        await decrement_ai_emails_sent_today(self.redis, organization_id)

    # ─── Usage Dashboard ────────────────────────────────────────────────────

    async def get_usage_summary(self, organization_id: uuid.UUID) -> UsageSummary:
        subscription = await self._current_subscription(organization_id)
        organization = await self.organizations.get_by_id(organization_id)

        features: list[FeatureUsage] = []
        emails_sent_today = 0
        ai_emails_limit: int | None = None
        for feature_key in _COUNTED_FEATURE_KEYS:
            limit = await self.get_limit(organization_id, feature_key)
            current = await self._current_usage(organization_id, feature_key)
            features.append(FeatureUsage(feature_key=feature_key, current=current, limit=limit, is_unlimited=limit is None))
            if feature_key == "ai_emails_per_day":
                emails_sent_today = current
                ai_emails_limit = limit

        emails_remaining_today = None if ai_emails_limit is None else max(ai_emails_limit - emails_sent_today, 0)

        return UsageSummary(
            organization_name=organization.name if organization else "",
            plan_name=subscription.plan.name,
            plan_slug=subscription.plan.slug,
            subscription_status=subscription.status,
            interval=subscription.interval,
            current_period_end=subscription.current_period_end,
            emails_sent_today=emails_sent_today,
            emails_remaining_today=emails_remaining_today,
            features=features,
        )
