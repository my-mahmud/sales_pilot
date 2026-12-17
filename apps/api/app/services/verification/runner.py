"""Executes one verification run through its pipeline.

Order: Internal (step 0, always) then the run's external steps. For each step:
fresh cached result -> reuse it (0 credits); provider blocked (bad key, out of
credits, org quota used up) -> skipped; else rate-limit, call with retries,
store. After each step the stop rule decides whether the rest run.

Each step commits on its own together with the run's heartbeat, so a worker
that dies mid-run resumes at the next step and never pays for a step twice.
"""

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx
import structlog
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.crm.models import Activity, Contact, Lead
from app.models.crm.verification import (
    EmailVerificationProviderConfig,
    EmailVerificationResult,
    EmailVerificationRun,
)
from app.models.enums import ActivityTypeEnum
from app.services.verification.pipeline import StepView, email_valid_for, final_verdict, outcome_for, should_stop
from app.services.verification.rate_limit import REACHER_PER_DOMAIN_PER_MINUTE, RateLimiter
from app.services.verification.registry import PROVIDER_INFO, ResolvedProvider, build_adapter, resolve_provider
from app.services.verification.types import (
    ALL_PROVIDERS,
    INTERNAL,
    REACHER,
    ProviderAuthError,
    ProviderError,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    SkipReason,
    StepOutcome,
    VerificationProvider,
    VerificationStatus,
)

logger = structlog.get_logger(__name__)

MAX_ATTEMPTS = 3  # per step, for temporary errors
MAX_RATE_LIMIT_WAITS = 5
BACKOFF_SECONDS = (1.0, 3.0)
UNKNOWN_REUSE_WINDOW = timedelta(days=1)
_REUSABLE = (StepOutcome.PASS, StepOutcome.FAIL, StepOutcome.WARN)


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


@dataclass
class RunContext:
    """Shared by every run of one bulk job (or one single run): adapters, HTTP
    client, quota counters and providers blocked after auth/quota errors."""

    organization_id: uuid.UUID
    freshness_days: int
    http: httpx.AsyncClient
    limiter: RateLimiter
    resolved: dict[str, ResolvedProvider] = field(default_factory=dict)
    adapters: dict[str, VerificationProvider] = field(default_factory=dict)
    used_this_month: dict[str, int] = field(default_factory=dict)
    blocked: dict[str, tuple[str, str]] = field(default_factory=dict)  # provider -> (skip_reason, message)
    credits_used: dict[str, int] = field(default_factory=dict)

    def adapter(self, name: str) -> VerificationProvider:
        if name not in self.adapters:
            self.adapters[name] = build_adapter(self.resolved[name], self.http)
        return self.adapters[name]


class RunContextFactory:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def open(self, organization_id: uuid.UUID, freshness_days: int) -> "OpenContext":
        configs = {
            c.provider: c
            for c in await self.db.scalars(
                select(EmailVerificationProviderConfig).where(
                    EmailVerificationProviderConfig.organization_id == organization_id,
                    EmailVerificationProviderConfig.deleted_at.is_(None),
                )
            )
        }
        resolved = {name: resolve_provider(name, configs.get(name)) for name in ALL_PROVIDERS}
        used = dict(
            (
                await self.db.execute(
                    select(EmailVerificationResult.provider, func.coalesce(func.sum(EmailVerificationResult.credits_used), 0))
                    .where(
                        EmailVerificationResult.organization_id == organization_id,
                        EmailVerificationResult.checked_at >= month_start(),
                        EmailVerificationResult.cached_from_result_id.is_(None),
                    )
                    .group_by(EmailVerificationResult.provider)
                )
            ).all()
        )
        return OpenContext(organization_id, freshness_days, resolved, {k: int(v) for k, v in used.items()})


class OpenContext:
    """`async with` wrapper owning the HTTP client and Redis connection."""

    def __init__(self, organization_id, freshness_days, resolved, used) -> None:
        self._args = (organization_id, freshness_days, resolved, used)
        self._http: httpx.AsyncClient | None = None
        self._redis: Redis | None = None

    async def __aenter__(self) -> RunContext:
        organization_id, freshness_days, resolved, used = self._args
        self._http = httpx.AsyncClient(headers={"User-Agent": "salespilot-email-verification/1.0"})
        try:
            self._redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
        except Exception:  # noqa: BLE001 — limiter is best-effort
            self._redis = None
        return RunContext(
            organization_id=organization_id, freshness_days=freshness_days, http=self._http,
            limiter=RateLimiter(self._redis), resolved=resolved, used_this_month=used,
        )

    async def __aexit__(self, *exc) -> None:
        if self._http is not None:
            await self._http.aclose()
        if self._redis is not None:
            await self._redis.aclose()


class PipelineRunner:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def execute(
        self, run: EmailVerificationRun, ctx: RunContext, *, should_cancel=None, on_finish=None
    ) -> EmailVerificationRun:
        """Run (or resume) every remaining step, then finish the run.
        `on_finish(run, results)` runs inside the completing transaction (bulk
        jobs update their counters there, so a crash can't count a run twice)."""
        steps: list[str] = [INTERNAL, *run.pipeline.get("steps", [])]
        stop_rule = run.pipeline.get("stop_rule", "stop_on_definitive")
        force = bool(run.pipeline.get("force"))

        existing = list(
            await self.db.scalars(
                select(EmailVerificationResult)
                .where(EmailVerificationResult.run_id == run.id)
                .order_by(EmailVerificationResult.step_index)
            )
        )
        done = {r.step_index: r for r in existing}
        stop_reason: str | None = None
        for result in existing:  # replay the stop decision for steps finished before a resume
            if result.provider == INTERNAL and result.status == VerificationStatus.INVALID:
                stop_reason = SkipReason.INTERNAL_INVALID
            elif result.outcome != StepOutcome.SKIPPED and should_stop(stop_rule, result.outcome):
                stop_reason = stop_reason or SkipReason.STOPPED_EARLY

        for index, provider in enumerate(steps):
            if index in done:
                continue
            if stop_reason is None and should_cancel is not None and await should_cancel():
                stop_reason = SkipReason.CANCELLED
            if stop_reason is not None:
                result = self._skipped(run, index, provider, stop_reason)
            else:
                result = await self._run_step(run, ctx, index, provider, force=force)
                if provider == INTERNAL and result.status == VerificationStatus.INVALID:
                    stop_reason = SkipReason.INTERNAL_INVALID
                elif result.outcome != StepOutcome.SKIPPED and should_stop(stop_rule, result.outcome):
                    stop_reason = SkipReason.STOPPED_EARLY
            self.db.add(result)
            run.heartbeat_at = datetime.now(timezone.utc)
            run.credits_total = (run.credits_total or 0) + (result.credits_used or 0)
            await self.db.commit()
            done[index] = result

        ordered = [done[i] for i in range(len(steps))]
        verdict = final_verdict([StepView(r.provider, r.outcome, r.status) for r in ordered])
        run.final_status = verdict.status.value
        run.decided_by = verdict.decided_by
        run.conflict = verdict.conflict
        run.status = "completed"
        run.finished_at = datetime.now(timezone.utc)
        await self._apply_verdict(run)
        if on_finish is not None:
            on_finish(run, ordered)
        await self.db.commit()
        # CRM Phase 3: ICP criteria can read email quality.
        from app.services.icp.triggers import email_status_changed

        try:
            await email_status_changed(self.db, run.organization_id, run.email)
        except Exception:  # scoring must never fail a verification run
            import logging

            logging.getLogger(__name__).exception("ICP rescore after verification failed")
            await self.db.rollback()
        return run

    # ─── Steps ──────────────────────────────────────────────────────────────

    def _skipped(self, run, index, provider, reason, message=None) -> EmailVerificationResult:
        return EmailVerificationResult(
            run_id=run.id, organization_id=run.organization_id, email=run.email, step_index=index,
            provider=provider, outcome=StepOutcome.SKIPPED.value, skip_reason=str(reason),
            error_message=message, credits_used=0,
        )

    async def _run_step(self, run, ctx: RunContext, index: int, provider: str, *, force: bool):
        resolved = ctx.resolved.get(provider)
        if provider != INTERNAL:
            if resolved is None or not resolved.available:
                return self._skipped(run, index, provider, SkipReason.PROVIDER_UNAVAILABLE,
                                     f"{PROVIDER_INFO[provider].label} is not configured or is turned off.")
            if provider in ctx.blocked:
                reason, message = ctx.blocked[provider]
                return self._skipped(run, index, provider, reason, message)
            if not force:
                cached = await self._fresh_result(run, ctx, provider)
                if cached is not None:
                    return self._from_cache(run, index, cached)
            quota = resolved.monthly_quota
            if quota is not None and ctx.used_this_month.get(provider, 0) >= quota:
                message = f"Monthly quota of {quota} credits for {resolved.info.label} is used up."
                ctx.blocked[provider] = (SkipReason.QUOTA_REACHED.value, message)
                return self._skipped(run, index, provider, SkipReason.QUOTA_REACHED, message)

        return await self._call(run, ctx, index, provider)

    async def _call(self, run, ctx: RunContext, index: int, provider: str) -> EmailVerificationResult:
        adapter = ctx.adapter(provider)
        info = PROVIDER_INFO[provider]
        attempts = 0
        rate_waits = 0
        started = time.monotonic()
        while True:
            if provider != INTERNAL:
                await ctx.limiter.acquire(f"{provider}:{ctx.organization_id}", info.requests_per_second, 1)
                if provider == REACHER:
                    domain = run.email.rsplit("@", 1)[-1]
                    await ctx.limiter.acquire(f"domain:{domain}", REACHER_PER_DOMAIN_PER_MINUTE, 60)
            try:
                check = await adapter.verify(run.email)
                break
            except ProviderRateLimited as exc:
                rate_waits += 1
                if rate_waits > MAX_RATE_LIMIT_WAITS:
                    return self._error(run, index, provider, exc, started)
                await asyncio.sleep(exc.retry_after)
            except ProviderQuotaExceeded as exc:
                ctx.blocked[provider] = (SkipReason.QUOTA_REACHED.value, exc.message)
                result = self._skipped(run, index, provider, SkipReason.QUOTA_REACHED, exc.message)
                result.raw = exc.raw or None
                return result
            except ProviderAuthError as exc:
                ctx.blocked[provider] = (SkipReason.PROVIDER_UNAVAILABLE.value, exc.message)
                return self._error(run, index, provider, exc, started)
            except ProviderError as exc:
                attempts += 1
                if not exc.retryable or attempts >= MAX_ATTEMPTS:
                    return self._error(run, index, provider, exc, started)
                await asyncio.sleep(BACKOFF_SECONDS[min(attempts - 1, len(BACKOFF_SECONDS) - 1)])
            except Exception as exc:  # noqa: BLE001 — an adapter bug must not kill the whole run
                logger.exception("verification_adapter_crashed", provider=provider)
                return self._error(run, index, provider, ProviderError(f"Unexpected error: {type(exc).__name__}"), started)

        ctx.used_this_month[provider] = ctx.used_this_month.get(provider, 0) + check.credits_used
        ctx.credits_used[provider] = ctx.credits_used.get(provider, 0) + check.credits_used
        return EmailVerificationResult(
            run_id=run.id, organization_id=run.organization_id, email=run.email, step_index=index,
            provider=provider, outcome=outcome_for(check.status).value, status=check.status.value,
            provider_status=(check.provider_status or None) and str(check.provider_status)[:100],
            sub_status=(check.sub_status or None) and str(check.sub_status)[:100],
            flags=check.flags or None, raw=check.raw or None,
            latency_ms=int((time.monotonic() - started) * 1000), credits_used=check.credits_used,
            checked_at=datetime.now(timezone.utc),
        )

    def _error(self, run, index, provider, exc: ProviderError, started: float) -> EmailVerificationResult:
        return EmailVerificationResult(
            run_id=run.id, organization_id=run.organization_id, email=run.email, step_index=index,
            provider=provider, outcome=StepOutcome.ERROR.value, status=VerificationStatus.ERROR.value,
            error_message=exc.message[:512], raw=exc.raw or None,
            latency_ms=int((time.monotonic() - started) * 1000), credits_used=0,
            checked_at=datetime.now(timezone.utc),
        )

    async def _fresh_result(self, run, ctx: RunContext, provider: str) -> EmailVerificationResult | None:
        now = datetime.now(timezone.utc)
        latest = await self.db.scalar(
            select(EmailVerificationResult)
            .where(
                EmailVerificationResult.organization_id == run.organization_id,
                EmailVerificationResult.provider == provider,
                EmailVerificationResult.email == run.email,
                EmailVerificationResult.cached_from_result_id.is_(None),
                EmailVerificationResult.outcome.in_([*_REUSABLE, StepOutcome.INCONCLUSIVE]),
                EmailVerificationResult.checked_at >= now - timedelta(days=ctx.freshness_days),
            )
            .order_by(EmailVerificationResult.checked_at.desc())
            .limit(1)
        )
        if latest is None:
            return None
        if latest.outcome == StepOutcome.INCONCLUSIVE and latest.checked_at < now - UNKNOWN_REUSE_WINDOW:
            return None  # an "unknown" is worth asking again after a day
        return latest

    def _from_cache(self, run, index: int, cached: EmailVerificationResult) -> EmailVerificationResult:
        return EmailVerificationResult(
            run_id=run.id, organization_id=run.organization_id, email=run.email, step_index=index,
            provider=cached.provider, outcome=cached.outcome, status=cached.status,
            provider_status=cached.provider_status, sub_status=cached.sub_status, flags=cached.flags,
            credits_used=0, cached_from_result_id=cached.id, checked_at=cached.checked_at, latency_ms=0,
        )

    # ─── Verdict propagation ────────────────────────────────────────────────

    async def _apply_verdict(self, run: EmailVerificationRun) -> None:
        """The verdict belongs to the address: every contact and lead in the
        org with this email gets it. Same transaction as the run's completion."""
        values = {
            "email_verification_status": run.final_status,
            "email_verified_at": run.finished_at,
            "email_verified_by": run.decided_by,
        }
        await self.db.execute(
            update(Contact)
            .where(
                Contact.organization_id == run.organization_id,
                Contact.email_normalized == run.email,
                Contact.deleted_at.is_(None),
            )
            .values(**values, email_valid=email_valid_for(run.final_status))
            .execution_options(synchronize_session="fetch")
        )
        await self.db.execute(
            update(Lead)
            .where(
                Lead.organization_id == run.organization_id,
                func.lower(func.trim(Lead.email)) == run.email,
                Lead.deleted_at.is_(None),
            )
            .values(**values)
            .execution_options(synchronize_session="fetch")
        )
        if run.lead_id is not None or run.contact_id is not None:
            label = PROVIDER_INFO[run.decided_by].label if run.decided_by in PROVIDER_INFO else None
            summary = f"Email verified: {run.final_status.replace('_', ' ')}" + (f" (by {label})" if label else "")
            self.db.add(
                Activity(
                    organization_id=run.organization_id, lead_id=run.lead_id, contact_id=run.contact_id,
                    actor_id=run.created_by, activity_type=ActivityTypeEnum.EMAIL_VERIFICATION_COMPLETED,
                    summary=summary[:512], entity_type="email_verification_run", entity_id=run.id,
                    metadata_={"final_status": run.final_status, "decided_by": run.decided_by,
                               "conflict": run.conflict, "credits": run.credits_total},
                )
            )
