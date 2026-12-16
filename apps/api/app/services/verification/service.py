"""VerificationService: the only entry point other modules use for email
verification (phase-02 section 4, rule 1).

Request side (API process): settings, provider configs, pipeline resolution,
estimates, creating runs/jobs and dispatching them. Worker side: executing a
run, processing a bulk job (resumable, cancellable), resuming stale work.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import structlog
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.exceptions.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.models.crm.models import Contact, Lead
from app.models.crm.verification import (
    EmailVerificationJob,
    EmailVerificationProviderConfig,
    EmailVerificationResult,
    EmailVerificationRun,
    EmailVerificationSettings,
)
from app.models.identity.models import User
from app.schemas.verification import (
    EstimateProviderLine,
    PipelineRequest,
    ProviderStatusResponse,
    ProviderTestResponse,
    ProviderUpdateRequest,
    SettingsUpdateRequest,
    UsageLine,
)
from app.security.crypto import encrypt_secret
from app.services.crm.normalization import normalize_email
from app.services.verification.registry import PROVIDER_INFO, ResolvedProvider, build_adapter, resolve_provider
from app.services.verification.runner import PipelineRunner, RunContextFactory, month_start
from app.services.verification.types import (
    ALL_PROVIDERS,
    EXTERNAL_PROVIDERS,
    PipelineMode,
    ProviderError,
    StepOutcome,
    StopRule,
)

logger = structlog.get_logger(__name__)

STALE_AFTER = timedelta(minutes=5)
MAX_RUN_ATTEMPTS = 5
MAX_JOB_ATTEMPTS = 10


@dataclass(frozen=True)
class Target:
    email: str
    contact_id: uuid.UUID | None
    lead_id: uuid.UUID | None


class VerificationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ─── Settings ───────────────────────────────────────────────────────────

    async def get_settings(self, organization_id: uuid.UUID) -> EmailVerificationSettings:
        row = await self.db.scalar(
            select(EmailVerificationSettings).where(EmailVerificationSettings.organization_id == organization_id)
        )
        if row is None:
            row = EmailVerificationSettings(
                organization_id=organization_id, default_steps=list(EXTERNAL_PROVIDERS),
                default_stop_rule=StopRule.STOP_ON_DEFINITIVE.value, freshness_days=90, allow_custom_pipeline=True,
            )
            self.db.add(row)
            await self.db.flush()
        return row

    async def update_settings(
        self, organization_id: uuid.UUID, payload: SettingsUpdateRequest, actor: User
    ) -> EmailVerificationSettings:
        row = await self.get_settings(organization_id)
        if payload.default_steps is not None:
            if len(set(payload.default_steps)) != len(payload.default_steps):
                raise ValidationError("Each provider can appear once.", errors={"default_steps": ["Duplicate provider."]})
            row.default_steps = list(payload.default_steps)
        if payload.default_stop_rule is not None:
            row.default_stop_rule = payload.default_stop_rule
        if payload.freshness_days is not None:
            row.freshness_days = payload.freshness_days
        if payload.allow_custom_pipeline is not None:
            row.allow_custom_pipeline = payload.allow_custom_pipeline
        row.updated_by = actor.id
        await self.db.commit()
        await self.db.refresh(row)
        return row

    # ─── Providers ──────────────────────────────────────────────────────────

    async def _configs(self, organization_id: uuid.UUID) -> dict[str, EmailVerificationProviderConfig]:
        rows = await self.db.scalars(
            select(EmailVerificationProviderConfig).where(
                EmailVerificationProviderConfig.organization_id == organization_id,
                EmailVerificationProviderConfig.deleted_at.is_(None),
            )
        )
        return {row.provider: row for row in rows}

    async def resolved_providers(self, organization_id: uuid.UUID) -> dict[str, ResolvedProvider]:
        configs = await self._configs(organization_id)
        return {name: resolve_provider(name, configs.get(name)) for name in ALL_PROVIDERS}

    async def credits_used_this_month(self, organization_id: uuid.UUID) -> dict[str, int]:
        rows = await self.db.execute(
            select(EmailVerificationResult.provider, func.coalesce(func.sum(EmailVerificationResult.credits_used), 0))
            .where(
                EmailVerificationResult.organization_id == organization_id,
                EmailVerificationResult.checked_at >= month_start(),
                EmailVerificationResult.cached_from_result_id.is_(None),
            )
            .group_by(EmailVerificationResult.provider)
        )
        return {provider: int(total) for provider, total in rows.all()}

    async def provider_statuses(self, organization_id: uuid.UUID) -> list[ProviderStatusResponse]:
        resolved = await self.resolved_providers(organization_id)
        used = await self.credits_used_this_month(organization_id)
        return [self._provider_status(resolved[name], used.get(name, 0)) for name in ALL_PROVIDERS]

    @staticmethod
    def _provider_status(p: ResolvedProvider, used: int) -> ProviderStatusResponse:
        config = p.config
        return ProviderStatusResponse(
            name=p.name, label=p.info.label, kind=p.info.kind, description=p.info.description,
            needs_api_key=p.info.needs_api_key, needs_base_url=p.info.needs_base_url,
            configured=p.configured, enabled=p.enabled, available=p.available,
            credential_source=p.credential_source,
            has_org_api_key=bool(config and config.api_key_encrypted),
            base_url=p.base_url if p.info.needs_base_url else None,
            monthly_quota=p.monthly_quota, cost_per_check=p.cost_per_check, used_this_month=used,
            quota_remaining=max(p.monthly_quota - used, 0) if p.monthly_quota is not None else None,
            last_test_at=config.last_test_at if config else None,
            last_test_ok=config.last_test_ok if config else None,
            last_test_message=config.last_test_message if config else None,
            last_credits=config.last_credits if config else None,
        )

    async def update_provider(
        self, organization_id: uuid.UUID, provider: str, payload: ProviderUpdateRequest, actor: User
    ) -> ProviderStatusResponse:
        if provider not in EXTERNAL_PROVIDERS:
            raise ValidationError("Basic checks are built in and have no settings.")
        configs = await self._configs(organization_id)
        config = configs.get(provider)
        if config is None:
            config = EmailVerificationProviderConfig(organization_id=organization_id, provider=provider, enabled=True,
                                                    created_by=actor.id)
            self.db.add(config)
        if payload.enabled is not None:
            config.enabled = payload.enabled
        if payload.api_key is not None:
            key = payload.api_key.strip()
            config.api_key_encrypted = encrypt_secret(key) if key else None
        if payload.base_url is not None:
            url = payload.base_url.strip().rstrip("/")
            if url and not url.startswith(("http://", "https://")):
                raise ValidationError("Enter the server URL with http:// or https://.",
                                      errors={"base_url": ["Invalid URL."]})
            config.base_url = url or None
        if payload.clear_monthly_quota:
            config.monthly_quota = None
        elif payload.monthly_quota is not None:
            config.monthly_quota = payload.monthly_quota
        if payload.cost_per_check is not None:
            config.cost_per_check = payload.cost_per_check
        config.updated_by = actor.id
        # Credentials changed: the last test no longer says anything.
        if payload.api_key is not None or payload.base_url is not None:
            config.last_test_ok = None
            config.last_test_message = None
            config.last_test_at = None
        await self.db.commit()
        used = (await self.credits_used_this_month(organization_id)).get(provider, 0)
        return self._provider_status(resolve_provider(provider, config), used)

    async def test_provider(self, organization_id: uuid.UUID, provider: str, actor: User) -> ProviderTestResponse:
        """Checks the credentials without spending a credit (credits/account
        endpoint; Reacher: a null-MX address that needs no SMTP)."""
        if provider not in EXTERNAL_PROVIDERS:
            raise ValidationError("Basic checks are built in; there is nothing to test.")
        configs = await self._configs(organization_id)
        resolved = resolve_provider(provider, configs.get(provider))
        if not resolved.configured:
            what = "server URL" if resolved.info.needs_base_url else "API key"
            return ProviderTestResponse(ok=False, message=f"Add the {what} first.", credits=None)

        import httpx

        credits: int | None = None
        async with httpx.AsyncClient() as client:
            try:
                credits = await build_adapter(resolved, client).credits()
                ok, message = True, "Connected." + (f" {credits:,} credits left." if credits is not None else "")
            except ProviderError as exc:
                ok, message = False, exc.message

        config = configs.get(provider)
        if config is None:
            config = EmailVerificationProviderConfig(organization_id=organization_id, provider=provider, enabled=True,
                                                    created_by=actor.id)
            self.db.add(config)
        config.last_test_at = datetime.now(timezone.utc)
        config.last_test_ok = ok
        config.last_test_message = message[:512]
        if credits is not None:
            config.last_credits = credits
        await self.db.commit()
        return ProviderTestResponse(ok=ok, message=message, credits=credits)

    # ─── Pipeline ───────────────────────────────────────────────────────────

    async def resolve_pipeline(
        self, organization_id: uuid.UUID, request: PipelineRequest, *, can_manage: bool
    ) -> dict:
        settings = await self.get_settings(organization_id)
        resolved = await self.resolved_providers(organization_id)
        mode = PipelineMode(request.mode)
        stop_rule = request.stop_rule or settings.default_stop_rule
        if request.force and not can_manage:
            raise PermissionDeniedError("Re-checking fresh results needs the verification.manage permission.")

        dropped: list[str] = []
        if mode is PipelineMode.DEFAULT:
            steps = []
            for name in settings.default_steps or []:
                (steps if resolved[name].available else dropped).append(name)
        else:
            if not settings.allow_custom_pipeline and not can_manage:
                raise PermissionDeniedError("Your organization only allows the default verification pipeline.")
            steps = list(request.steps)
            if mode is PipelineMode.SINGLE and len(steps) != 1:
                raise ValidationError("Pick exactly one provider.", errors={"steps": ["Pick one provider."]})
            if mode is PipelineMode.CUSTOM and not steps:
                raise ValidationError("Pick at least one provider.", errors={"steps": ["Pick a provider."]})
            if len(set(steps)) != len(steps):
                raise ValidationError("Each provider can appear once.", errors={"steps": ["Duplicate provider."]})
            unavailable = [PROVIDER_INFO[s].label for s in steps if not resolved[s].available]
            if unavailable:
                raise ValidationError(
                    f"Not set up or turned off: {', '.join(unavailable)}. Configure it in Settings > Email verification.",
                    errors={"steps": ["Provider not available."]},
                )
        return {"mode": mode.value, "steps": steps, "stop_rule": stop_rule, "force": request.force, "dropped": dropped}

    # ─── Targets ────────────────────────────────────────────────────────────

    async def lead_targets(self, organization_id: uuid.UUID, ids: list[uuid.UUID]) -> tuple[list[Target], int]:
        leads = list(
            await self.db.scalars(
                select(Lead).where(Lead.organization_id == organization_id, Lead.id.in_(ids), Lead.deleted_at.is_(None))
            )
        )
        order = {lead_id: i for i, lead_id in enumerate(ids)}
        leads.sort(key=lambda lead: order.get(lead.id, 0))
        return self._dedupe([(normalize_email(lead.email), lead.contact_id, lead.id) for lead in leads])

    async def contact_targets(self, organization_id: uuid.UUID, ids: list[uuid.UUID]) -> tuple[list[Target], int]:
        contacts = list(
            await self.db.scalars(
                select(Contact).where(
                    Contact.organization_id == organization_id, Contact.id.in_(ids), Contact.deleted_at.is_(None)
                )
            )
        )
        order = {contact_id: i for i, contact_id in enumerate(ids)}
        contacts.sort(key=lambda c: order.get(c.id, 0))
        return self._dedupe([(c.email_normalized, c.id, None) for c in contacts])

    @staticmethod
    def _dedupe(rows: list[tuple[str | None, uuid.UUID | None, uuid.UUID | None]]) -> tuple[list[Target], int]:
        seen: set[str] = set()
        targets: list[Target] = []
        no_email = 0
        for email, contact_id, lead_id in rows:
            if not email:
                no_email += 1
                continue
            if email in seen:
                continue
            seen.add(email)
            targets.append(Target(email, contact_id, lead_id))
        return targets, no_email

    # ─── Estimate ───────────────────────────────────────────────────────────

    async def estimate(
        self, organization_id: uuid.UUID, targets: list[Target], no_email: int, pipeline: dict
    ) -> tuple[list[EstimateProviderLine], int]:
        settings = await self.get_settings(organization_id)
        resolved = await self.resolved_providers(organization_id)
        used = await self.credits_used_this_month(organization_id)
        emails = [t.email for t in targets]
        cutoff = datetime.now(timezone.utc) - timedelta(days=settings.freshness_days)
        lines: list[EstimateProviderLine] = []
        for name in pipeline["steps"]:
            cached = 0
            if not pipeline.get("force") and emails:
                cached = await self.db.scalar(
                    select(func.count(func.distinct(EmailVerificationResult.email))).where(
                        EmailVerificationResult.organization_id == organization_id,
                        EmailVerificationResult.provider == name,
                        EmailVerificationResult.email.in_(emails),
                        EmailVerificationResult.cached_from_result_id.is_(None),
                        EmailVerificationResult.outcome.in_([StepOutcome.PASS, StepOutcome.FAIL, StepOutcome.WARN]),
                        EmailVerificationResult.checked_at >= cutoff,
                    )
                ) or 0
            p = resolved[name]
            to_check = len(emails) - cached
            worst = 0 if p.info.kind == "self_hosted" else to_check
            quota_remaining = max(p.monthly_quota - used.get(name, 0), 0) if p.monthly_quota is not None else None
            credits_left = p.config.last_credits if p.config else None
            warning = None
            if quota_remaining is not None and worst > quota_remaining:
                warning = f"Only {quota_remaining} credits left in this month's quota; the rest will be skipped."
            elif credits_left is not None and worst > credits_left:
                warning = f"Only {credits_left} credits left at {p.info.label} (last checked)."
            lines.append(EstimateProviderLine(
                provider=name, label=p.info.label, kind=p.info.kind, to_check=to_check, cached=cached,
                worst_case_credits=worst, credits_left=credits_left, quota_remaining=quota_remaining, warning=warning,
            ))
        return lines, len(emails)

    # ─── Single run (request side) ──────────────────────────────────────────

    async def request_single(
        self, organization_id: uuid.UUID, target: Target, pipeline: dict, actor: User
    ) -> EmailVerificationRun:
        # Same email + same pipeline already waiting or running: reuse it.
        pending = await self.db.scalar(
            select(EmailVerificationRun).where(
                EmailVerificationRun.organization_id == organization_id,
                EmailVerificationRun.email == target.email,
                EmailVerificationRun.job_id.is_(None),
                EmailVerificationRun.status.in_(["queued", "running"]),
            ).order_by(EmailVerificationRun.created_at.desc()).limit(1)
        )
        if pending is not None and _same_pipeline(pending.pipeline, pipeline):
            return pending

        run = EmailVerificationRun(
            organization_id=organization_id, email=target.email, contact_id=target.contact_id,
            lead_id=target.lead_id, source="single", pipeline=pipeline, status="queued", created_by=actor.id,
        )
        self.db.add(run)
        await self.db.commit()
        await self._dispatch_run(run.id)
        return await self.require_run(organization_id, run.id)

    async def _dispatch_run(self, run_id: uuid.UUID) -> None:
        if get_settings().verification_execute_eagerly:
            await self.execute_run(run_id)
            return
        from app.workers.verification_tasks import enqueue_run

        enqueue_run(run_id)

    # ─── Single run (worker side) ───────────────────────────────────────────

    async def execute_run(self, run_id: uuid.UUID) -> EmailVerificationRun | None:
        now = datetime.now(timezone.utc)
        claimed = await self.db.scalar(
            update(EmailVerificationRun)
            .where(
                EmailVerificationRun.id == run_id,
                or_(
                    EmailVerificationRun.status == "queued",
                    and_(
                        EmailVerificationRun.status == "running",
                        or_(EmailVerificationRun.heartbeat_at.is_(None), EmailVerificationRun.heartbeat_at < now - STALE_AFTER),
                    ),
                ),
            )
            .values(
                status="running", attempt_count=EmailVerificationRun.attempt_count + 1, heartbeat_at=now,
                started_at=func.coalesce(EmailVerificationRun.started_at, now),
            )
            .returning(EmailVerificationRun.id)
        )
        await self.db.commit()
        run = await self.db.get(EmailVerificationRun, run_id)
        if claimed is None or run is None:
            return run
        if run.attempt_count > MAX_RUN_ATTEMPTS:
            run.status = "failed"
            run.final_status = "error"
            run.error_message = "Stopped after several worker crashes. Run the check again."
            run.finished_at = now
            await self.db.commit()
            return run

        settings = await self.get_settings(run.organization_id)
        async with await RunContextFactory(self.db).open(run.organization_id, settings.freshness_days) as ctx:
            try:
                await PipelineRunner(self.db).execute(run, ctx)
            except Exception as exc:
                await self.db.rollback()
                run = await self.db.get(EmailVerificationRun, run_id)
                logger.exception("verification_run_failed", run_id=str(run_id))
                run.status = "failed"
                run.final_status = "error"
                run.error_message = f"Verification failed: {type(exc).__name__}"[:512]
                run.finished_at = datetime.now(timezone.utc)
                await self.db.commit()
        return run

    # ─── Bulk (request side) ────────────────────────────────────────────────

    async def queue_bulk(
        self, organization_id: uuid.UUID, target_type: str, targets: list[Target], no_email: int,
        pipeline: dict, actor: User,
    ) -> EmailVerificationJob:
        limit = get_settings().verification_bulk_max_emails
        if not targets:
            raise ValidationError("None of the selected records has an email address.")
        if len(targets) > limit:
            raise ValidationError(f"Verify at most {limit:,} emails at a time.")
        job = EmailVerificationJob(
            organization_id=organization_id, target_type=target_type, pipeline=pipeline, status="queued",
            targets=[
                {"email": t.email, "contact_id": str(t.contact_id) if t.contact_id else None,
                 "lead_id": str(t.lead_id) if t.lead_id else None}
                for t in targets
            ],
            total=len(targets), processed=0, skipped_no_email=no_email, counts={}, credits={}, created_by=actor.id,
        )
        self.db.add(job)
        await self.db.commit()
        await self.db.refresh(job)
        await self._dispatch_job(job.id)
        await self.db.refresh(job)
        return job

    async def _dispatch_job(self, job_id: uuid.UUID) -> None:
        if get_settings().verification_execute_eagerly:
            await self.process_job(job_id)
            return
        from app.workers.verification_tasks import enqueue_job

        enqueue_job(job_id)

    async def cancel_job(self, job: EmailVerificationJob) -> EmailVerificationJob:
        if job.status not in ("queued", "processing"):
            raise ConflictError("Only a queued or running job can be cancelled.")
        job.status = "cancelled"
        job.stop_reason = "cancelled"
        job.completed_at = datetime.now(timezone.utc)
        await self.db.commit()
        await self.db.refresh(job)
        return job

    # ─── Bulk (worker side) ─────────────────────────────────────────────────

    async def process_job(self, job_id: uuid.UUID) -> EmailVerificationJob | None:
        """Run or resume one bulk job. Safe to call twice: a live job is left alone."""
        now = datetime.now(timezone.utc)
        claimed = await self.db.scalar(
            update(EmailVerificationJob)
            .where(
                EmailVerificationJob.id == job_id,
                or_(
                    EmailVerificationJob.status == "queued",
                    and_(
                        EmailVerificationJob.status == "processing",
                        or_(EmailVerificationJob.heartbeat_at.is_(None), EmailVerificationJob.heartbeat_at < now - STALE_AFTER),
                    ),
                ),
            )
            .values(
                status="processing", attempt_count=EmailVerificationJob.attempt_count + 1, heartbeat_at=now,
                started_at=func.coalesce(EmailVerificationJob.started_at, now),
            )
            .returning(EmailVerificationJob.id)
        )
        await self.db.commit()
        job = await self.db.get(EmailVerificationJob, job_id)
        if claimed is None or job is None:
            return job
        if job.attempt_count > MAX_JOB_ATTEMPTS:
            job.status = "failed"
            job.error_message = "The job stopped several times. Start a new verification for the remaining emails."
            job.completed_at = now
            await self.db.commit()
            return job

        settings = await self.get_settings(job.organization_id)
        try:
            async with await RunContextFactory(self.db).open(job.organization_id, settings.freshness_days) as ctx:
                await self._process_targets(job, ctx)
        except Exception as exc:
            await self.db.rollback()
            logger.exception("verification_job_failed", job_id=str(job_id))
            job = await self.db.get(EmailVerificationJob, job_id)
            job.status = "failed"
            job.error_message = f"Verification job failed: {type(exc).__name__}"[:512]
            job.completed_at = datetime.now(timezone.utc)
            await self.db.commit()
        return job

    async def _process_targets(self, job: EmailVerificationJob, ctx) -> None:
        runner = PipelineRunner(self.db)

        async def cancelled() -> bool:
            status = await self.db.scalar(select(EmailVerificationJob.status).where(EmailVerificationJob.id == job.id))
            return status == "cancelled"

        for index in range(job.processed, len(job.targets)):
            if await cancelled():
                return
            target = job.targets[index]
            run = await self.db.scalar(
                select(EmailVerificationRun).where(
                    EmailVerificationRun.job_id == job.id, EmailVerificationRun.email == target["email"]
                )
            )
            if run is None:
                run = EmailVerificationRun(
                    organization_id=job.organization_id, email=target["email"],
                    contact_id=uuid.UUID(target["contact_id"]) if target.get("contact_id") else None,
                    lead_id=uuid.UUID(target["lead_id"]) if target.get("lead_id") else None,
                    job_id=job.id, source="bulk", pipeline=job.pipeline, status="running",
                    started_at=datetime.now(timezone.utc), attempt_count=1, created_by=job.created_by,
                )
                self.db.add(run)
                await self.db.flush()
            def record(finished_run: EmailVerificationRun, results: list, position: int = index) -> None:
                counts = dict(job.counts or {})
                key = finished_run.final_status or "error"
                counts[key] = counts.get(key, 0) + 1
                credits = dict(job.credits or {})
                for result in results:
                    if result.credits_used:
                        credits[result.provider] = credits.get(result.provider, 0) + result.credits_used
                job.counts = counts
                job.credits = credits
                job.processed = position + 1
                job.heartbeat_at = datetime.now(timezone.utc)

            if run.status == "completed":
                # Finished in an earlier attempt whose progress marker still landed with it.
                job.processed = index + 1
                await self.db.commit()
                continue
            await runner.execute(run, ctx, on_finish=record)

        if await cancelled():
            return
        job.status = "completed"
        job.completed_at = datetime.now(timezone.utc)
        if ctx.blocked:
            job.stop_reason = "provider_blocked"
            job.error_message = "; ".join(f"{PROVIDER_INFO[p].label}: {msg}" for p, (_r, msg) in ctx.blocked.items())[:512]
        await self.db.commit()

    async def resumable(self) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
        """(single run ids, job ids) left behind by a dead worker or a lost task."""
        cutoff = datetime.now(timezone.utc) - STALE_AFTER
        runs = list(await self.db.scalars(
            select(EmailVerificationRun.id).where(
                EmailVerificationRun.job_id.is_(None),
                or_(
                    and_(EmailVerificationRun.status == "running", EmailVerificationRun.heartbeat_at < cutoff),
                    and_(EmailVerificationRun.status == "queued", EmailVerificationRun.created_at < cutoff),
                ),
            )
        ))
        jobs = list(await self.db.scalars(
            select(EmailVerificationJob.id).where(
                or_(
                    and_(EmailVerificationJob.status == "processing", EmailVerificationJob.heartbeat_at < cutoff),
                    and_(EmailVerificationJob.status == "queued", EmailVerificationJob.created_at < cutoff),
                ),
            )
        ))
        return runs, jobs

    # ─── Reads ──────────────────────────────────────────────────────────────

    async def require_run(self, organization_id: uuid.UUID, run_id: uuid.UUID) -> EmailVerificationRun:
        run = await self.db.scalar(
            select(EmailVerificationRun)
            .options(selectinload(EmailVerificationRun.results))
            .where(EmailVerificationRun.id == run_id, EmailVerificationRun.organization_id == organization_id)
            .execution_options(populate_existing=True)
        )
        if run is None:
            raise NotFoundError("Verification run not found.")
        return run

    async def require_job(self, organization_id: uuid.UUID, job_id: uuid.UUID) -> EmailVerificationJob:
        job = await self.db.scalar(
            select(EmailVerificationJob)
            .where(EmailVerificationJob.id == job_id, EmailVerificationJob.organization_id == organization_id)
            .execution_options(populate_existing=True)
        )
        if job is None:
            raise NotFoundError("Verification job not found.")
        return job

    async def list_jobs(self, organization_id: uuid.UUID, limit: int = 20) -> list[EmailVerificationJob]:
        return list(await self.db.scalars(
            select(EmailVerificationJob)
            .where(EmailVerificationJob.organization_id == organization_id)
            .order_by(EmailVerificationJob.created_at.desc())
            .limit(limit)
        ))

    async def job_runs(
        self, job: EmailVerificationJob, *, final_status: list[str] | None, decided_by: str | None,
        conflict: bool | None, page: int, page_size: int,
    ) -> tuple[list[EmailVerificationRun], int]:
        query = select(EmailVerificationRun).where(EmailVerificationRun.job_id == job.id)
        if final_status:
            query = query.where(EmailVerificationRun.final_status.in_(final_status))
        if decided_by:
            query = query.where(EmailVerificationRun.decided_by == decided_by)
        if conflict is not None:
            query = query.where(EmailVerificationRun.conflict.is_(conflict))
        total = await self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = await self.db.scalars(
            query.options(selectinload(EmailVerificationRun.results))
            .order_by(EmailVerificationRun.created_at, EmailVerificationRun.id)
            .offset((page - 1) * page_size).limit(page_size)
        )
        return list(rows), total

    async def history_for_email(
        self, organization_id: uuid.UUID, email: str | None, limit: int = 10
    ) -> list[EmailVerificationRun]:
        if not email:
            return []
        return list(await self.db.scalars(
            select(EmailVerificationRun)
            .options(selectinload(EmailVerificationRun.results))
            .where(EmailVerificationRun.organization_id == organization_id, EmailVerificationRun.email == email)
            .order_by(EmailVerificationRun.created_at.desc())
            .limit(limit)
        ))

    async def usage(self, organization_id: uuid.UUID, months: int = 6) -> list[UsageLine]:
        now = datetime.now(timezone.utc)
        start = month_start(now)
        for _ in range(months - 1):
            start = month_start(start - timedelta(days=1))
        month = func.to_char(func.date_trunc("month", EmailVerificationResult.checked_at), "YYYY-MM")
        rows = (await self.db.execute(
            select(
                month.label("month"), EmailVerificationResult.provider, EmailVerificationResult.status,
                func.count().label("n"),
                func.count().filter(EmailVerificationResult.cached_from_result_id.is_not(None)).label("cached"),
                func.coalesce(func.sum(EmailVerificationResult.credits_used), 0).label("credits"),
            )
            .where(
                EmailVerificationResult.organization_id == organization_id,
                EmailVerificationResult.checked_at >= start,
                EmailVerificationResult.outcome != StepOutcome.SKIPPED.value,
            )
            .group_by("month", EmailVerificationResult.provider, EmailVerificationResult.status)
        )).all()
        resolved = await self.resolved_providers(organization_id)
        lines: dict[tuple[str, str], UsageLine] = {}
        for row in rows:
            key = (row.month, row.provider)
            line = lines.get(key) or UsageLine(
                month=row.month, provider=row.provider, label=PROVIDER_INFO[row.provider].label,
                checks=0, cached=0, credits=0, estimated_cost=None, by_status={},
            )
            line.checks += int(row.n)
            line.cached += int(row.cached)
            line.credits += int(row.credits)
            line.by_status[row.status or "error"] = line.by_status.get(row.status or "error", 0) + int(row.n)
            lines[key] = line
        for line in lines.values():
            cost = resolved[line.provider].cost_per_check
            line.estimated_cost = round(line.credits * cost, 4) if cost is not None else None
        return sorted(lines.values(), key=lambda line: (line.month, line.provider), reverse=True)


def _same_pipeline(a: dict, b: dict) -> bool:
    keys = ("steps", "stop_rule", "force")
    return all(a.get(k) == b.get(k) for k in keys)
