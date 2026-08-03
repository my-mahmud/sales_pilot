"""
Billing -> Subscription API. The user-facing counterpart to prompt 15's
`BillingWebhookService`: this service only ever *requests* a change from
Stripe (checkout, plan change, cancel, resume) and logs the user's intent —
the durable local `Subscription` state is written exclusively by the webhook
handler reacting to Stripe's own confirmed event, never by this service
directly (the one deliberate exception is the local-only Free-plan path,
which has no Stripe object to wait on in the first place — see
`cancel_subscription`/`change_plan` below).
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import SubscriptionNotFoundError, ValidationError
from app.models.enums import AuditActionEnum, PlanIntervalEnum, SubscriptionStatusEnum
from app.models.identity.models import Organization, User
from app.models.remaining_domains import Plan, Subscription
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.plan_repository import PlanRepository
from app.repositories.subscription_repository import SubscriptionRepository
from app.services.billing.payment_provider import get_payment_provider


class SubscriptionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.subscriptions = SubscriptionRepository(db)
        self.plans = PlanRepository(db)
        self.audit_log = AuditLogRepository(db)

    # ─── Reads ──────────────────────────────────────────────────────────────

    async def get_current_subscription(self, organization_id: uuid.UUID) -> Subscription:
        subscription = await self.subscriptions.get_by_organization_id(organization_id)
        if subscription is None:
            raise SubscriptionNotFoundError()
        return subscription

    # ─── Helpers ────────────────────────────────────────────────────────────

    async def _require_plan(self, plan_slug: str) -> Plan:
        plan = await self.plans.get_by_slug(plan_slug)
        if plan is None or not plan.is_active:
            raise ValidationError(f"Plan '{plan_slug}' does not exist or is no longer offered.")
        return plan

    @staticmethod
    def _resolve_price_id(plan: Plan, interval: PlanIntervalEnum) -> str:
        price_id = plan.stripe_price_id_monthly if interval == PlanIntervalEnum.MONTHLY else plan.stripe_price_id_annual
        if not price_id:
            raise ValidationError(
                f"Plan '{plan.slug}' has no Stripe price configured for the '{interval.value}' interval."
            )
        return price_id

    async def _record_billing_change(
        self, *, organization_id: uuid.UUID, actor: User, resource_id: uuid.UUID, changes: dict
    ) -> None:
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.BILLING_CHANGE, resource_type="subscription", resource_id=resource_id,
            changes=changes,
        )

    # ─── Mutations ──────────────────────────────────────────────────────────

    async def create_checkout_session(
        self, *, organization: Organization, plan_slug: str, interval: PlanIntervalEnum,
        success_url: str, cancel_url: str, actor: User,
    ) -> str:
        plan = await self._require_plan(plan_slug)
        price_id = self._resolve_price_id(plan, interval)
        provider = get_payment_provider()

        subscription = await self.subscriptions.get_by_organization_id(organization.id)
        if subscription is None or not subscription.stripe_customer_id:
            customer_id = await provider.create_customer(
                organization_id=str(organization.id),
                email=organization.email or actor.email,
                name=organization.name,
            )
            if subscription is None:
                # Belt-and-suspenders: every organization gets a Free-plan
                # Subscription row at creation time (see
                # `OrganizationService.create_with_owner_role`) — this branch
                # only matters for organizations that predate that seeding.
                free_plan = await self.plans.get_by_slug("free")
                subscription = await self.subscriptions.create(
                    organization_id=organization.id, plan_id=(free_plan or plan).id,
                    status=SubscriptionStatusEnum.INCOMPLETE.value, interval=interval,
                    stripe_customer_id=customer_id,
                )
            else:
                subscription = await self.subscriptions.update(subscription, {"stripe_customer_id": customer_id})
            await self.db.commit()

        session = await provider.create_checkout_session(
            customer_id=subscription.stripe_customer_id, price_id=price_id,
            success_url=success_url, cancel_url=cancel_url,
            client_reference_id=str(organization.id),
        )

        await self._record_billing_change(
            organization_id=organization.id, actor=actor, resource_id=subscription.id,
            changes={"event": "checkout_session_created", "plan_slug": plan_slug, "interval": interval.value},
        )
        await self.db.commit()
        return session.url

    async def change_plan(
        self, *, organization_id: uuid.UUID, new_plan_slug: str, interval: PlanIntervalEnum, actor: User,
    ) -> Subscription:
        subscription = await self.get_current_subscription(organization_id)
        plan = await self._require_plan(new_plan_slug)

        if not subscription.stripe_subscription_id:
            # No live Stripe subscription to update (e.g. still on Free) —
            # a plain local plan switch, nothing for Stripe to react to.
            subscription = await self.subscriptions.update(
                subscription, {"plan_id": plan.id, "interval": interval.value}
            )
            await self._record_billing_change(
                organization_id=organization_id, actor=actor, resource_id=subscription.id,
                changes={"event": "plan_change_local_only", "plan_slug": new_plan_slug, "interval": interval.value},
            )
            await self.db.commit()
            # `updated_at`'s `onupdate` expires after the flush above — refresh
            # before reassigning the (already-loaded, no-IO) `.plan` relationship
            # so the response doesn't try to lazy-load an expired attribute
            # outside an awaited ORM call.
            await self.db.refresh(subscription)
            subscription.plan = plan
            return subscription

        if new_plan_slug == "free":
            # Free has no `stripe_price_id_*` (`_resolve_price_id` would raise)
            # — downgrading a paid org to Free is "cancel the Stripe
            # subscription" plus a local plan_id flip, same as
            # `cancel_subscription`'s local-only branch and
            # `BillingWebhookService._handle_subscription_deleted` (design
            # doc §4). Immediate, not at-period-end: the user explicitly
            # chose Free, not "cancel later."
            provider = get_payment_provider()
            await provider.cancel_subscription(subscription_id=subscription.stripe_subscription_id, at_period_end=False)
            subscription = await self.subscriptions.update(
                subscription, {"plan_id": plan.id, "interval": interval.value}
            )
            await self._record_billing_change(
                organization_id=organization_id, actor=actor, resource_id=subscription.id,
                changes={"event": "plan_change_downgrade_to_free", "plan_slug": new_plan_slug},
            )
            await self.db.commit()
            await self.db.refresh(subscription)
            subscription.plan = plan
            return subscription

        price_id = self._resolve_price_id(plan, interval)
        provider = get_payment_provider()
        await provider.update_subscription(
            subscription_id=subscription.stripe_subscription_id, new_price_id=price_id,
            proration_behavior="create_prorations",
        )

        await self._record_billing_change(
            organization_id=organization_id, actor=actor, resource_id=subscription.id,
            changes={"event": "plan_change_requested", "plan_slug": new_plan_slug, "interval": interval.value},
        )
        await self.db.commit()
        return subscription

    async def cancel_subscription(self, *, organization_id: uuid.UUID, actor: User) -> Subscription:
        subscription = await self.get_current_subscription(organization_id)

        if not subscription.stripe_subscription_id:
            # Nothing on Stripe to cancel — this org is already on a plan
            # with no Stripe subscription object; converge locally to Free.
            free_plan = await self._require_plan("free")
            subscription = await self.subscriptions.update(subscription, {"plan_id": free_plan.id})
            await self._record_billing_change(
                organization_id=organization_id, actor=actor, resource_id=subscription.id,
                changes={"event": "subscription_cancel_requested", "detail": "local_downgrade_to_free"},
            )
            await self.db.commit()
            # See the equivalent comment in `change_plan`'s local-only branch.
            await self.db.refresh(subscription)
            subscription.plan = free_plan
            return subscription

        provider = get_payment_provider()
        await provider.cancel_subscription(subscription_id=subscription.stripe_subscription_id, at_period_end=True)

        await self._record_billing_change(
            organization_id=organization_id, actor=actor, resource_id=subscription.id,
            changes={"event": "subscription_cancel_requested", "detail": "at_period_end"},
        )
        await self.db.commit()
        return subscription

    async def resume_subscription(self, *, organization_id: uuid.UUID, actor: User) -> Subscription:
        subscription = await self.get_current_subscription(organization_id)
        if not subscription.stripe_subscription_id:
            raise ValidationError("This organization has no Stripe subscription to resume.")

        provider = get_payment_provider()
        await provider.resume_subscription(subscription_id=subscription.stripe_subscription_id)

        await self._record_billing_change(
            organization_id=organization_id, actor=actor, resource_id=subscription.id,
            changes={"event": "subscription_resume_requested"},
        )
        await self.db.commit()
        return subscription

    async def create_billing_portal_session(self, *, organization_id: uuid.UUID, return_url: str) -> str:
        subscription = await self.subscriptions.get_by_organization_id(organization_id)
        if subscription is None or not subscription.stripe_customer_id:
            raise SubscriptionNotFoundError("This organization has no billing history yet.")

        provider = get_payment_provider()
        return await provider.create_billing_portal_session(
            customer_id=subscription.stripe_customer_id, return_url=return_url
        )
