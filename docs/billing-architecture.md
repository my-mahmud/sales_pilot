# Subscription & Billing — Architecture

Design for integrating Stripe-backed subscription billing into SalesPilot AI. This is a design document, not an implementation — it explains what to build, why, where it lives in the existing codebase, and how the pieces connect. No code is written here.

Business model recap: SalesPilot AI charges only for software access (Free / Pro $19 / Team $49 / Business $99, monthly or annual at 2-months-free). Customers bring their own AI provider keys and mailboxes — this module never touches AI usage cost or email-sending cost, only **feature and quota gating** tied to a plan.

---

## 1. What already exists (read this first)

Before adding anything, it matters that a previous pass already scaffolded part of this domain. `apps/api/app/models/remaining_domains.py` (imported into `Base.metadata` via `app/models/__init__.py`, present in the initial Alembic migration `a15274bf6fc9_initial_schema.py`) already defines:

- `Plan` — `name`, `slug`, `price_monthly`, `price_annual`, `currency`, `features: JSONB`, `stripe_price_id_monthly`, `stripe_price_id_annual`, `is_active`, `sort_order`
- `Subscription` — 1:1 with `Organization`, `plan_id` FK, `status`, `interval`, `stripe_subscription_id` (unique), `stripe_customer_id`, trial/period timestamps, `cancel_at_period_end`, `seats`, `metadata_`
- `Invoice` — mirrors a Stripe invoice locally, `stripe_invoice_id` (unique), `status`, amounts, PDF URL, period
- `Payment` — one row per payment attempt, `stripe_payment_intent_id` (unique), `status`, `failure_reason`
- `UsageRecord` — `metric_name`, `quantity`, `period_start/end`, `reported_to_stripe`

Matching enums already exist in `app/models/enums.py`: `PlanIntervalEnum`, `SubscriptionStatusEnum` (`trialing/active/past_due/cancelled/paused/incomplete`), `InvoiceStatusEnum`, `PaymentStatusEnum`. `AuditActionEnum.BILLING_CHANGE` is reserved. RBAC already reserves `billing.manage` as an **owner-only** permission — excluded even from `ADMIN`'s grant in `app/security/permissions.py`.

None of this has a repository, service, route, or worker yet. **Treat this scaffold as the starting point, not something to redesign.** The gap this document fills is: (a) the handful of tables the scaffold is missing, (b) the provider abstraction, (c) enforcement, (d) the API/UI/worker layers on top.

Two existing modules are the direct template for the provider abstraction and the webhook handler — both are referenced repeatedly below:

- `app/services/ai/llm_client.py` — single-dispatch provider factory, deferred SDK imports, one normalized exception type
- `app/services/email/sender_client.py` — an `ABC` provider interface + one concrete implementation + a factory function, explicit docstring: *"Mirrors `llm_client` exactly — same shape, same reasoning."*
- `app/api/v1/webhooks.py` + `app/services/email/webhook_signature.py` — raw-body-first signature verification, reject before parsing, single dispatch by provider name

Billing becomes the **third instance** of the provider-abstraction pattern and reuses the webhook shape as-is.

---

## 2. Database design

### 2.1 Principle: extend the scaffold, don't fork it

Everything inherits `BaseModel` (`app/models/base.py`): UUID v4 PK, `created_at`/`updated_at`/`deleted_at` (soft delete), `created_by`/`updated_by`. Table names snake_case plural, enum columns are plain `String` (not native Postgres `ENUM`) so new members are migration-free — same convention as everywhere else. Tenant isolation is `organization_id UUID FK ... ondelete="CASCADE"`, always indexed — the "single chokepoint" the model docstrings describe. Two tables below are the deliberate exception (§2.2).

### 2.2 Reconciling the requested table list against the scaffold

The prompt lists twelve tables. Here's the mapping — some already exist, some need to be added, and two should **not** be built because they'd duplicate a concept the codebase has already made a decision about.

| Requested | Decision | Why |
|---|---|---|
| `plans` | **Exists** (`Plan`) | Use as-is. |
| `subscriptions` | **Exists** (`Subscription`) | Use as-is. Already 1:1 with `Organization`. |
| `payments` | **Exists** (`Payment`) | Use as-is. |
| `invoices` | **Exists** (`Invoice`) | Use as-is. |
| `usage_logs` | **Exists**, as `usage_records` | Same concept, already better-named for what it stores. Don't add a second table. |
| `payment_methods` | **Add** (`PaymentMethod`) | Genuinely missing — nothing today stores a saved card reference. |
| `billing_events` | **Add** (`BillingEvent`) | Genuinely missing, and the single most important addition. Stripe delivers webhooks at-least-once; without a persisted, uniquely-keyed event log, a retried webhook double-applies (double-credits a payment, re-sends a "payment failed" notification, etc). This table is the idempotency ledger. |
| `plan_features` | **Add**, merged with `feature_limits` (see below) | One table, not two. |
| `feature_limits` | **Merged into `plan_features`** | See below. |
| `subscription_items` | **Deferred (not built in V1)** | See below. |
| `invoice_items` | **Deferred — stored as JSONB on `Invoice` instead** | See below. |
| `workspace_subscriptions` | **Not built — `subscriptions` already is this** | See below. |

**`workspace_subscriptions` would duplicate `subscriptions`.** This codebase has already made an explicit architectural decision, stated in code: `get_current_workspace` in `app/auth/dependencies.py` is a literal alias for `get_current_organization`, with the comment *"'workspace' and 'organization' are the same tenant boundary... Team is a sub-unit, not a billing/RBAC boundary."* `Subscription.organization_id` already **is** the workspace-subscription link. Adding a second table would create two sources of truth for the same 1:1 relationship. If product language wants to say "workspace" in the UI, that's a naming choice in the frontend/API layer, not a second table — same treatment `get_current_workspace` already gives it.

**`subscription_items` deferred.** It exists in real billing systems to represent multiple priced line items on one subscription (per-seat pricing, metered add-ons, multiple products). This pricing model is four flat tiers with a single Stripe Price per plan×interval (`Plan.stripe_price_id_monthly`/`_annual` already covers that as a single reference) — there is no per-seat or metered Stripe line item to model yet. Building `subscription_items` now means maintaining a table that's always exactly one row per subscription. Add it in V2 only if/when a plan introduces "$X per extra seat" or metered overage as a *separate* Stripe subscription item.

**`invoice_items` deferred, stored as JSONB instead.** Stripe's invoice object already includes a full itemized `lines` array, and Stripe hosts a complete invoice page (`invoice_pdf_url`, already a column on `Invoice`). A normalized `invoice_items` table only earns its cost if the app needs to *query* line items independently (per-line revenue reporting, proration analytics) — nothing in the current requirements does. This matches a pattern already established in this exact codebase: `Workflow.steps` is deliberately JSONB with the documented reasoning *"tightly coupled to the trigger definition and rarely queried individually... avoids a complex recursive table structure."* Invoice line items are tightly coupled to their invoice and are a receipt, not a queryable business entity. Add `line_items: JSONB` to `Invoice` and sync it verbatim from the Stripe webhook payload. Revisit as a normalized table only if per-item analytics becomes a real requirement.

**`plan_features` + `feature_limits` merged into one table.** Splitting boolean feature flags from numeric limits is a distinction without a difference here — every enforceable thing in the pricing grid ("Unlimited Leads", "3 Mailboxes", "5 AI Emails per day", "CRM": yes/no) is expressible as *(feature key, limit, is unlimited)*. One row model:

```
plan_features
  id, plan_id (FK plans.id, cascade), feature_key (str), limit_value (int, nullable),
  is_unlimited (bool), is_enabled (bool)
  unique(plan_id, feature_key)
```

A boolean feature ("CRM access") is `is_enabled=true, limit_value=null`. A numeric cap ("100 leads") is `limit_value=100, is_unlimited=false`. "Unlimited leads" is `is_unlimited=true`. This is queryable (`SELECT limit_value FROM plan_features WHERE plan_id = ? AND feature_key = 'leads'`), cacheable, and admin-editable without touching `Plan.features` JSONB or shipping a migration to change a limit. `Plan.features: JSONB` from the existing scaffold becomes redundant once this table exists — either drop it in the same migration that adds `plan_features`, or keep it purely as a denormalized snapshot for fast reads and treat `plan_features` as the writable source of truth. Recommendation: drop the JSONB column and query `plan_features` directly — there are only 4 plans and ~15 feature keys, so this is never a hot-path concern, and having one source of truth avoids the two-writes-must-stay-in-sync problem.

### 2.3 New tables in full

```
payment_methods
  id, organization_id (FK, cascade, indexed), stripe_payment_method_id (unique),
  type (str: "card"), brand (str, nullable), last4 (str(4), nullable),
  exp_month (int, nullable), exp_year (int, nullable), is_default (bool),
  BaseModel fields
  index(organization_id)

billing_events
  id, provider (str: "stripe"), provider_event_id (str, unique — Stripe's evt_... id),
  event_type (str, indexed — e.g. "invoice.payment_failed"),
  payload (JSONB — raw event body, for replay/debugging),
  status (str: pending/processed/failed, indexed),
  processed_at (datetime, nullable), error_message (text, nullable),
  BaseModel fields
  unique(provider, provider_event_id)   -- THE idempotency guarantee
  index(status, created_at)             -- worker retry sweep

plan_features
  id, plan_id (FK plans.id, cascade, indexed), feature_key (str, indexed),
  limit_value (int, nullable), is_unlimited (bool, default false),
  is_enabled (bool, default true)
  unique(plan_id, feature_key)
```

`payment_methods` and `billing_events` get `organization_id`/no-org-scope respectively — `billing_events` is intentionally **not** organization-scoped at the column level (a Stripe event ID is globally unique and the org is resolved from the event payload during processing, same as the email webhook handler resolves its subject from payload, not from a route param). `plan_features` is catalog data like `Plan` itself, so it's also **not** organization-scoped — this is the same deliberate exception `Plan` already is.

Add to `Invoice`: `line_items: JSONB` (see §2.2).

### 2.4 Feature keys (the actual enforcement vocabulary)

These are the values seeded into `plan_features.feature_key`, one row per plan per key:

| feature_key | Free | Pro | Team | Business |
|---|---|---|---|---|
| `workspaces` | 1 | 1 | 1 (not "multiple" — see §10.1) | 1 (not "unlimited" — see §10.1) |
| `users` | 1 | 1 | 10 | unlimited |
| `mailboxes` | 1 | 3 | 3 | unlimited |
| `leads` | 100 | unlimited | unlimited | unlimited |
| `campaigns` | 1 | unlimited | unlimited | unlimited |
| `ai_emails_per_day` | 5 | unlimited | unlimited | unlimited |
| `ai_research` | disabled | enabled | enabled | enabled |
| `ai_personalization` | disabled | enabled | enabled | enabled |
| `ai_followups` | disabled | enabled | enabled | enabled |
| `calendar_integration` | disabled | enabled | enabled | enabled |
| `shared_inbox` | disabled | disabled | enabled | enabled |
| `api_access` | disabled | disabled | enabled | enabled |
| `webhooks` | disabled | disabled | enabled | enabled |
| `white_label` | disabled | disabled | disabled | enabled |
| `audit_logs` | disabled | disabled | disabled | enabled |
| `sso` | disabled | disabled | disabled | enabled |
| `priority_support` | disabled | enabled | enabled | enabled |

This table is the seed data for an Alembic data migration (same category of thing as the existing `Permission`/`RolePermission` seed described in `app/security/permissions.py`'s docstring — "Alembic seeds one Permission row per (resource, action) pair").

---

## 3. `PaymentProvider` abstraction

Location: `app/services/billing/payment_provider.py`. Shape copied deliberately from `sender_client.py` (§1) — an `ABC`, one concrete class, one factory function, one normalized exception.

```
class PaymentProvider(ABC):
    async def create_customer(*, org_id, email, name) -> str  # returns provider customer id
    async def create_checkout_session(*, customer_id, price_id, success_url, cancel_url) -> CheckoutSession
    async def create_billing_portal_session(*, customer_id, return_url) -> str  # hosted portal URL
    async def update_subscription(*, subscription_id, new_price_id, proration_behavior) -> ProviderSubscription
    async def cancel_subscription(*, subscription_id, at_period_end: bool) -> ProviderSubscription
    async def resume_subscription(*, subscription_id) -> ProviderSubscription
    async def list_payment_methods(*, customer_id) -> list[ProviderPaymentMethod]
    async def detach_payment_method(*, payment_method_id) -> None
    async def set_default_payment_method(*, customer_id, payment_method_id) -> None
    def verify_webhook_signature(*, payload: bytes, signature_header: str) -> ProviderEvent  # raises on failure

class StripePaymentProvider(PaymentProvider): ...   # only implementation for now

def get_payment_provider() -> PaymentProvider:
    """Single dispatch point — mirrors get_chat_model/get_sender_client. Provider
    SDK import deferred inside the branch. Reads Settings.payment_provider
    (default "stripe"); adding a second provider means adding one branch here,
    nothing else in the codebase imports `stripe` directly."""
```

New exception in `app/exceptions/errors.py`, same family as `LLMProviderError`/`EmailSendError`/`CalendarProviderError`:

```
class PaymentProviderError(AppError):
    status_code = 502
    error_code = "payment_provider_error"
    default_message = "The payment provider request failed."
```

**Why checkout session + billing portal instead of building card collection UI in-house:** Stripe Checkout and the Stripe Billing Portal are PCI SAQ-A — card data never touches SalesPilot's frontend or backend. This is a deliberate scope decision: it means `/settings/billing` mostly *displays* state synced from Stripe and *links out* to Stripe-hosted flows for the parts that touch card data (add/update payment method, in some flows even the upgrade/downgrade itself), with subscription mutations optionally handled directly via the Payment Intents/Subscriptions API where you want the UI to stay in-app (e.g. plan switching without leaving `/settings/billing`). Recommend: use Checkout for new subscriptions and the Billing Portal (or Stripe Elements' `PaymentElement` for an embedded card form) for payment-method management; drive upgrade/downgrade/cancel through the Stripe Subscriptions API directly from `SubscriptionService` so the in-app UX stays on `/settings/billing` for the actions the requirements explicitly ask to live there.

**Provider swap story:** because `StripePaymentProvider` is the only thing that imports the `stripe` SDK, and every route/service depends on the `PaymentProvider` interface (never on Stripe types) via `get_payment_provider()`, adding e.g. Paddle later means one new class + one new branch in the factory. No route, service, or model changes.

### Config additions (`app/core/config.py`)

Following the existing section-header convention exactly:

```python
# ─── Billing (Stripe) ───────────────────────────────────────────────────────
payment_provider: str = "stripe"
stripe_secret_key: str | None = None
stripe_publishable_key: str | None = None
stripe_webhook_secret: str | None = None
billing_portal_return_url: str = "http://localhost:3000/settings/billing"
```

`stripe_webhook_secret` follows the same "unset means the route rejects everything" posture as `inbound_email_basic_auth_password` — never accept unauthenticated billing webhooks even in dev.

---

## 4. Subscription lifecycle

Every org gets a `Subscription` row at organization-creation time (status `TRIALING` or straight to `ACTIVE` on the Free plan — Free has no trial, no card, no Stripe customer yet; Stripe customer/subscription objects are created lazily on first upgrade). State transitions are driven by Stripe webhooks, not by the app guessing:

```mermaid
stateDiagram-v2
    [*] --> ACTIVE: org created (Free plan, no Stripe object)
    ACTIVE --> TRIALING: upgrade with trial (if trials are offered)
    TRIALING --> ACTIVE: checkout.session.completed / trial converts
    ACTIVE --> PAST_DUE: invoice.payment_failed
    PAST_DUE --> ACTIVE: invoice.payment_succeeded (retry succeeds)
    PAST_DUE --> CANCELLED: customer.subscription.deleted (Stripe exhausts retries)
    ACTIVE --> CANCELLED: cancel_at_period_end reaches period end
    CANCELLED --> ACTIVE: resubscribe (new checkout session)
    ACTIVE --> ACTIVE: upgrade/downgrade (customer.subscription.updated, plan_id changes)
```

`cancel_at_period_end=true` (the "Cancel Subscription" button) does **not** flip status immediately — it schedules cancellation and the org keeps paid access until `current_period_end`, exactly matching Stripe's own semantics and the "Renew Subscription" requirement (renew = flip `cancel_at_period_end` back to `false` before the period ends, no new checkout needed). Downgrading to Free is modeled as "cancel the Stripe subscription" (or let it lapse) plus flipping the local `Subscription.plan_id` to the seeded Free `Plan` row — Free has no Stripe subscription object at all, so downgrade-to-free and true cancellation converge to the same local state.

Upgrade/downgrade between paid plans calls `update_subscription(..., proration_behavior="create_prorations")` on the provider — Stripe computes the proration invoice; the app just reacts to the resulting webhook.

---

## 5. Enforcement

### 5.1 Where enforcement lives — no blanket middleware, dependency composition like everything else

FastAPI in this codebase doesn't use Express-style blanket middleware for authorization — every protected route composes `Depends(...)` factories (`require_permission`, `require_role`, see `app/auth/dependencies.py`). Plan enforcement follows the identical shape: a new `require_plan_limit(feature_key, amount=1)` and `require_plan_feature(feature_key)` dependency factory, used exactly like `require_permission`:

```
@router.post("/organizations", ...)
async def create_organization(..., user=Depends(require_plan_limit("workspaces"))): ...

@router.post("/campaigns/{id}/research", ...)
async def trigger_research(..., user=Depends(require_plan_feature("ai_research"))): ...
```

Backing service: `app/services/billing/entitlement_service.py` (`EntitlementService`), same layering as everything else (route → service → repository):

- `get_limit(org_id, feature_key) -> int | None` — reads `plan_features` for the org's current plan. Plans/features change rarely and there are ~60 rows total, so this is either a plain query with no special caching, or a short-TTL (e.g. 60s) Redis cache keyed `plan_features:{plan_id}` if it turns out to sit on a hot path. Start without caching; add it only if profiling says so.
- `check_limit(org_id, feature_key, amount=1)` — resolves current usage (see §5.2) and raises a new `PlanLimitExceededError` (`AppError`, `status_code=402`, `error_code="plan_limit_exceeded"`, carries `meta={"feature_key", "limit", "current", "upgrade_url"}` so the frontend can render a specific "Upgrade to Pro" prompt instead of a generic error toast) when `current + amount > limit` and not unlimited.
- `check_feature(org_id, feature_key)` — boolean gate, raises the same exception with `limit=0` for disabled features (e.g. Free org calling AI research).

### 5.2 Where "current usage" comes from — two speeds, matching the codebase's existing split

The codebase already has a precedent for splitting hot-path counters (Redis, self-expiring) from durable records (Postgres) — `app/security/rate_limit.py`'s login rate limiter, with the identical `INCR` + `EXPIRE`-on-first-write pattern. Billing enforcement reuses exactly that split, not a new pattern:

- **Counted resources** (workspaces, users, mailboxes, campaigns — anything with a small, slow-changing count and an existing table to count): `EntitlementService.check_limit` does a `SELECT COUNT(*)` through the relevant existing repository (`OrganizationRepository`, `TeamMemberRepository`-equivalent, `Integration` count for mailboxes, `CampaignRepository`). No new counter infrastructure — these tables already exist and the counts are cheap (`COUNT(*) ... WHERE organization_id = ? AND deleted_at IS NULL`).
- **Leads** (up to 100 for Free — needs a live count against imports/creates): same, `COUNT(*)` via `LeadRepository`, already indexed on `organization_id`.
- **`ai_emails_per_day`**: this is the one genuinely hot-path, high-frequency counter (checked on every AI email generation/send, potentially many times a minute). This uses Redis, mirroring `rate_limit.py` precisely: key `billing:usage:{org_id}:ai_emails:{YYYY-MM-DD}`, `INCR` + `EXPIRE 86400` on first increment, checked before dispatch in the email-generation service, incremented after a successful send. **Not** written to Postgres per-send — that would be a write on every single email, which is exactly the kind of hot-path DB load `rate_limit.py`'s own docstring says Redis exists to avoid.

`usage_records` (Postgres) is the **durable, periodic rollup**, not the real-time counter — written once per period by a Celery beat task (§6), not on every request. It answers "how much did this org use this billing period" for the Usage Dashboard's historical view and for any future Stripe metered-billing reporting (`reported_to_stripe` already exists on the model for exactly this), while Redis answers "is this org over the limit *right now*."

### 5.3 The `billing.manage` / `billing.read` permission gap

`RESOURCE_ACTIONS["billing"] = ("manage",)` today, and `billing.manage` is deliberately excluded from `ADMIN`'s default grant — owner-only, per the existing seed data. That's correct for *mutating* actions (upgrade, downgrade, cancel, change payment method). But the Usage Dashboard (current plan, leads used, emails remaining today) is something a non-owner team member should reasonably be able to view. Recommend extending `RESOURCE_ACTIONS["billing"]` to `("read", "manage")` — the same read/manage split `"ai"` already uses in that same dict — and granting `billing.read` more broadly (e.g. to `ADMIN`/`MANAGER`) while keeping `billing.manage` owner-only. This is a one-line addition to `app/security/permissions.py`'s existing table, not a new mechanism.

---

## 6. Background jobs (Celery)

New queue `billing`, added to `task_routes` in `app/workers/celery_app.py` exactly like the nine existing queues, each already isolated by concern with a documented reason (see the module's own docstring). New file `app/workers/billing_tasks.py`:

| Task | Trigger | Purpose |
|---|---|---|
| `billing.rollup_usage` | beat, hourly or daily (match `metrics.aggregate_email_metrics`'s hourly cadence) | Reads the day's Redis `ai_emails` counters (and lead/campaign counts) and writes `usage_records` rows — the durable trail behind the Usage Dashboard's "this period" figures. |
| `billing.process_pending_events` | beat, every 1–2 min, as a safety net | Sweeps `billing_events` rows with `status="pending"` older than a few seconds and retries processing — covers the case where the webhook handler enqueued the row but the inline processing step failed transiently. Primary processing still happens synchronously inside the webhook request (§7) for low latency; this is the retry backstop, same "acks_late"/retry posture already configured on the Celery app. |
| `billing.dunning_check` | beat, daily | For subscriptions in `PAST_DUE`, sends an in-app `Notification` (and email, via the existing `EmailService`) reminder before Stripe's own retry schedule exhausts and cancels. |
| `billing.check_trial_expirations` | beat, daily | Only needed if trials are offered on paid plans; flips local state if a webhook was somehow missed. Belt-and-suspenders — Stripe webhooks are the source of truth, this just guards against a dropped delivery. |

---

## 7. API & webhook layer

### 7.1 Routes — `app/api/v1/billing.py`, registered in `app/api/v1/router.py` like every other module

| Route | Method | Permission |
|---|---|---|
| `/billing/plans` | GET | none (public pricing data) |
| `/billing/subscription` | GET | `billing.read` |
| `/billing/subscription/checkout` | POST | `billing.manage` — creates a Stripe Checkout Session for a plan/interval, returns the redirect URL |
| `/billing/subscription/change-plan` | POST | `billing.manage` — upgrade/downgrade via `update_subscription` |
| `/billing/subscription/cancel` | POST | `billing.manage` — sets `cancel_at_period_end=true` |
| `/billing/subscription/resume` | POST | `billing.manage` — clears `cancel_at_period_end` |
| `/billing/payment-methods` | GET/POST/DELETE | `billing.manage` |
| `/billing/payment-methods/{id}/default` | POST | `billing.manage` |
| `/billing/invoices` | GET | `billing.read` |
| `/billing/portal` | POST | `billing.manage` — returns a Stripe Billing Portal URL |
| `/billing/usage` | GET | `billing.read` — backs the Usage Dashboard |

Layering matches every existing module exactly: thin route → `SubscriptionService`/`BillingService` (business rules, calls `PaymentProvider`, commits, writes `AuditLog`) → `SubscriptionRepository`/`InvoiceRepository`/`PaymentMethodRepository` (pure SQLAlchemy, org-scoped, soft-delete-aware) → Pydantic schemas in `app/schemas/billing.py` + `billing_serializers.py`. Every response wrapped in the existing `ApiResponse[T]` envelope; every failure a subclass of `AppError` (new: `PlanLimitExceededError`, `PaymentProviderError`, `SubscriptionNotFoundError`) so `register_exception_handlers` needs no billing-specific branch.

### 7.2 Webhook — one new route in the existing `app/api/v1/webhooks.py`

```
POST /webhooks/billing/stripe
```

Same shape as `receive_email_webhook`, verbatim: read raw body first, verify signature before anything else (`provider.verify_webhook_signature`, using `stripe_webhook_secret` — Stripe's own HMAC scheme via the `stripe` SDK's `construct_event`), 401 on failure before any parsing or DB touch.

Processing (`BillingWebhookService.ingest_event`, `app/services/billing/webhook_service.py`):

1. Insert a `billing_events` row keyed on `(provider, provider_event_id)` — if the unique constraint conflicts, the event was already received; return 200 immediately without reprocessing (Stripe's at-least-once delivery means this **will** happen in normal operation, not just on error).
2. Dispatch on `event_type` to a handler: `checkout.session.completed`, `customer.subscription.updated`, `customer.subscription.deleted`, `invoice.paid`, `invoice.payment_failed`, `payment_method.attached`, `payment_method.detached` — each updates the corresponding local row(s) (`Subscription`, `Invoice`, `Payment`, `PaymentMethod`) from the event payload.
3. Write an `AuditLog` row with `action=BILLING_CHANGE` (already reserved in `AuditActionEnum`) and a `Notification` row for user-visible events (payment failed, subscription cancelled) — same as any other service writes these today (no generic event bus exists in this codebase; each module inserts rows directly, per the existing `NotificationService` pattern).
4. Mark the `billing_events` row `processed`.

Always return `200` to Stripe once the event is durably recorded (step 1), even if step 2's business logic later needs a retry — that's what `billing.process_pending_events` is for. Never let a downstream bug cause Stripe to endlessly retry a webhook it already delivered successfully.

---

## 8. Frontend

### 8.1 New feature module — `apps/web/src/features/billing/`

Mirrors `features/organizations/` exactly:

```
features/billing/
  services/billing.service.ts     plain async fns wrapping apiClient, + exported `billingService` object
  hooks/use-subscription.ts       React Query — GET /billing/subscription
  hooks/use-plans.ts              React Query — GET /billing/plans (long staleTime, rarely changes)
  hooks/use-usage.ts              React Query — GET /billing/usage
  hooks/use-invoices.ts           React Query — GET /billing/invoices
  hooks/use-payment-methods.ts    React Query — GET/POST/DELETE /billing/payment-methods
  hooks/use-change-plan.ts        useMutation — POST /billing/subscription/change-plan
  hooks/use-cancel-subscription.ts / use-resume-subscription.ts
  components/current-plan-card.tsx
  components/plan-comparison-table.tsx     (monthly/yearly toggle, matches pricing grid)
  components/usage-dashboard.tsx           progress bars per §2.4 feature_key, using existing chart primitives (recharts, already in use)
  components/invoice-history-table.tsx     existing data-table component from components/data-table/
  components/payment-methods-list.tsx
  components/cancel-subscription-dialog.tsx
  schemas/index.ts                Zod schemas for change-plan / payment-method forms
  types/index.ts
```

### 8.2 Page — `apps/web/src/app/(app)/settings/billing/page.tsx`

A sibling of the four existing `settings/*` pages (`page.tsx`, `security/page.tsx`, `organization/page.tsx`, `calendar/page.tsx`), using the same `PageLayout`/`PageHeader`/Card-based structure `SettingsLayout` already provides — no new layout primitive needed. Add one entry to the nav array in `apps/web/src/components/layouts/app-shell.tsx` (the `{ label: "Settings", items: [...] }` group at line ~91–99): `{ href: "/settings/billing", label: "Billing", icon: CreditCard }`.

Sections on the page, per the requirements: Current Plan (from `useSubscription`), Upgrade/Downgrade (`PlanComparisonTable` + `useChangePlan`), Cancel/Renew (`CancelSubscriptionDialog` / a resume button, conditional on `cancel_at_period_end`), Payment Methods (`PaymentMethodsList`, "Manage in Stripe" link to the Billing Portal for adding a card), Invoices/Billing History (`InvoiceHistoryTable`), Usage (`UsageDashboard`).

### 8.3 State

Server state (subscription, plans, usage, invoices) is React Query, exactly like every other feature module — no new state library. `useSubscription()` is the one place plan/limit info gets read; **do not** duplicate plan data into Zustand's `auth-store` the way `organization` is cached there — subscription state changes on webhook delivery, not on login, so it should stay query-cache-driven (short `staleTime`, or invalidated explicitly after `useChangePlan`/`useCancelSubscription` mutations succeed) rather than session-cached.

### 8.4 Client-side gating is UX only

Any "Upgrade to unlock" banner, disabled button, or hidden nav item driven by `useSubscription()`/plan data is convenience, never the source of truth — every enforcement point in §5 is server-side. This matches the codebase's own stated posture for RBAC ("never trust frontend claims" — `app/auth/dependencies.py`'s module docstring); billing enforcement gets the identical treatment.

---

## 9. Security & data handling

- No card data ever reaches SalesPilot's servers (Checkout/Elements/Billing Portal only) — same PCI posture Stripe recommends for SAQ A.
- `stripe_webhook_secret`, `stripe_secret_key` are secrets — never logged, following the existing explicit standard ("Never log credentials, JWTs, or raw refresh tokens"). Stripe API keys are read from `Settings`, never hardcoded, same as every other provider key.
- `stripe_customer_id`/`stripe_subscription_id`/`stripe_payment_method_id` are safe to store in plaintext (they're not secrets, they're references) — no need for the Fernet encryption `Integration.access_token_encrypted` uses, since there's no OAuth token here to protect.
- Every billing-mutating route requires `billing.manage` (owner-only by default seed) — a Team/Business plan admin cannot silently change payment methods unless the org explicitly re-grants that permission, consistent with how `organizations.manage`/`organizations.delete` are already owner-gated.
- `AuditLog` (`action=BILLING_CHANGE`) captures every plan change, cancellation, and payment-method change with actor + before/after diff — this satisfies the Business-plan "Audit Logs" feature almost for free, since the table and enum member already exist platform-wide.

---

## 10. Open decisions (need a product/architecture call before implementation starts)

1. **RESOLVED (scoped out of V1), not silently implemented.** "Multiple Workspaces" (Team plan) conflicts with the current single-org-per-user model. Today `User.organization_id` is one org per user — multi-org membership is explicitly deferred to V2 in the existing code (`OrganizationInvitation` docstring in `app/models/identity/models.py` describes an additive `OrganizationMembership` table for this). The pricing grid's "Multiple Workspaces" (Team) / "Unlimited Mailboxes... workspaces" (Business) language assumed a user could belong to or own several organizations and plan tier caps how many — that data-model dependency was never built. As actually shipped: `plan_features.workspaces` is seeded as `limit_value=1` for **all four plans** (§2.4), `EntitlementService` never calls `check_limit(..., "workspaces")` for any route (explicit in its module docstring — "Enforcing a limit with no way to ever exceed it is dead code"), and no route depends on `require_plan_limit("workspaces")`. The pricing-grid copy on `/settings/billing` (`plan-comparison-table.tsx`) renders this straight from the seeded data, so it correctly shows "Workspaces (1)" for every plan rather than the originally-drafted "Multiple"/"Unlimited" claims — the UI never asserts a capability that doesn't exist. Revisit if/when the deferred `OrganizationMembership` model lands.
2. **Per-seat vs flat pricing for Team/Business.** The grid shows flat monthly prices with a *cap* on team members (10 for Team, unlimited for Business), not per-seat billing — confirmed no `subscription_items`/metered seat billing is needed for V1 (§2.2). Flag if that's wrong; per-seat billing changes the Stripe integration meaningfully (quantity-based subscription items, `seats` column on `Subscription` would become load-bearing instead of informational).
3. **Trials.** The pricing grid shows no trial period. If none is offered, `SubscriptionStatusEnum.TRIALING` and the trial-related webhook branches in §4 simply go unused — confirm before building the beat task in §6 that references it.

---

## 11. Build order

1. Migration: `payment_methods`, `billing_events`, `plan_features`; drop/deprecate `Plan.features` JSONB in favor of `plan_features`; add `Invoice.line_items` JSONB. Seed `plans` + `plan_features` data (§2.4).
2. `PaymentProvider` abstraction + `StripePaymentProvider` (§3), config additions.
3. Repositories + `SubscriptionService`/`EntitlementService` + routes (§5, §7.1), read-only first (GET plans/subscription/usage) so the frontend has something to build against.
4. Webhook route + `BillingWebhookService` + `billing_events` idempotency (§7.2) — this has to land before Checkout goes live, or the first real subscription creation has nothing to react to it.
5. Checkout/change-plan/cancel/resume mutations + Billing Portal link.
6. Enforcement dependencies (`require_plan_limit`/`require_plan_feature`) wired into the actual mutating routes they gate (org creation, invite member, connect mailbox, create campaign, AI email send/generate).
7. Celery `billing` queue + beat tasks (§6).
8. Frontend `/settings/billing` (§8) — can start in parallel with step 3 against a mocked API contract.
